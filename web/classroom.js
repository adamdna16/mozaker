/* الفصل الذكي — واجهة السبورة المباشرة وlive audio service */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  // State
  let catalog = [];
  let roomCode = null;
  let roomToken = null;
  let roomGrade = null;
  let roomSubject = null;
  let roomTerm = null;
  let roomLesson = "";
  let studentName = "";
  let ws = null;
  let lastAnswer = "";

  // Drawing engine state (vector-clean undo/redo via PNG dataURL snapshots)
  const canvas = $("board");
  const boardSurface = $("boardSurface");
  const ctx = canvas.getContext("2d");
  let activeTool = "pen";
  let penColor = "#1d3557";
  let penWidth = 3;
  let drawing = false;
  let lastPoint = null;
  let undoStack = [];
  let redoStack = [];
  let drawPillTimer = null;

  // live audio service audio state
  let liveSocket = null;
  let liveStream = null;
  let liveContext = null;
  let liveProcessor = null;
  let liveGain = null;
  let liveActive = false;
  let micMuted = false;
  let livePlaying = [];
  let livePlayAt = 0;
  let activeStudentMsg = null;
  let activeTeacherMsg = null;
  let toastTimer = null;

  /* ===== Helpers ===== */
  function showToast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 2200);
  }

  function setStatus(id, msg) {
    const el = $(id);
    if (el) el.textContent = msg;
  }

  function setLiveBadge(text) {
    $("liveBadge").textContent = text;
  }

  function setOrbState(state) {
    const wrap = $("orbWrap");
    const wave = $("waveBars");
    wrap.classList.remove("listening", "speaking");
    wave.classList.remove("active");
    if (state === "listening") {
      wrap.classList.add("listening");
    } else if (state === "speaking") {
      wrap.classList.add("speaking");
      wave.classList.add("active");
    }
  }

  function appendFeed(role, text, reuseExisting = false) {
    const feed = $("feedScroll");
    if (reuseExisting && role === "student" && activeStudentMsg) {
      activeStudentMsg.p.textContent += text;
      feed.scrollTop = feed.scrollHeight;
      return;
    }
    if (reuseExisting && role === "teacher" && activeTeacherMsg) {
      activeTeacherMsg.p.textContent += text;
      lastAnswer = activeTeacherMsg.p.textContent;
      feed.scrollTop = feed.scrollHeight;
      return;
    }

    const box = document.createElement("div");
    box.className = "feed-msg " + role;
    if (role !== "system") {
      const who = document.createElement("span");
      who.className = "feed-who";
      who.textContent = role === "student" ? "أنت" : "المدرس";
      box.append(who);
    }
    const p = document.createElement("p");
    p.textContent = text;
    box.append(p);
    feed.append(box);
    feed.scrollTop = feed.scrollHeight;

    if (role === "student") activeStudentMsg = { box, p };
    if (role === "teacher") {
      activeTeacherMsg = { box, p };
      lastAnswer = text;
    }
  }

  function showSources(sources) {
    const strip = $("sourcesStrip");
    if (!Array.isArray(sources) || !sources.length) {
      strip.hidden = true;
      strip.textContent = "";
      return;
    }
    const unique = [...new Set(sources.map((s) => `${s.title || "كتاب"} (ص ${s.page || "?"})`))];
    strip.textContent = "المصادر: " + unique.join(" · ");
    strip.hidden = false;
  }

  function flashAiDrawPill() {
    const pill = $("aiDrawPill");
    pill.hidden = false;
    clearTimeout(drawPillTimer);
    drawPillTimer = setTimeout(() => {
      pill.hidden = true;
    }, 2400);
  }

  async function api(path, payload, includeToken = false) {
    const headers = { "Content-Type": "application/json" };
    if (includeToken && roomToken) headers["X-Room-Token"] = roomToken;
    const response = await fetch(path, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = typeof data.detail === "string" ? data.detail : "حدث خطأ في الاتصال بالسيرفر.";
      throw new Error(detail);
    }
    return data;
  }

  /* ===== Catalog Loading ===== */
  let catalogState = "loading";
  let responseLanguageTouched = false;

  function setCatalogControls(enabled) {
    $("grade").disabled = !enabled;
    $("subject").disabled = !enabled || !$("grade").value;
    $("createBtn").disabled = !enabled;
  }

  async function loadCatalog() {
    catalogState = "loading";
    setCatalogControls(false);
    setStatus("entryStatus", "جارٍ تحميل الصفوف والمواد...");
    $("grade").replaceChildren(new Option("جارٍ تحميل الصفوف...", ""));
    $("subject").replaceChildren(new Option("اختر الصف أولًا", ""));
    try {
      const response = await fetch("/catalog", { headers: { Accept: "application/json" } });
      if (!response.ok) {
        throw new Error(response.status >= 500
          ? "السيرفر غير متاح حاليًا أثناء تحميل الصفوف. حاول مرة أخرى."
          : "تعذر قراءة قائمة الصفوف والمواد.");
      }
      const data = await response.json();
      catalog = window.MozakerCatalog.normalize(data);
      if (!catalog.length) throw new Error("لا توجد صفوف دراسية متاحة حاليًا.");
      const gradeSel = $("grade");
      gradeSel.replaceChildren(new Option("اختر الصف الدراسي", ""));
      catalog.forEach((item) => gradeSel.add(new Option(item.name, item.name)));
      catalogState = "ready";
      setCatalogControls(true);
      updateSubjects();
      setStatus("entryStatus", "");
    } catch (err) {
      catalog = [];
      catalogState = "error";
      $("grade").replaceChildren(new Option("تعذر تحميل الصفوف", ""));
      $("subject").replaceChildren(new Option("المواد غير متاحة", ""));
      setCatalogControls(false);
      setStatus("entryStatus", err instanceof TypeError
        ? "تعذر الاتصال بالسيرفر لتحميل الصفوف والمواد. تحقق من الاتصال ثم حدّث الصفحة."
        : (err.message || "تعذر تحميل قائمة الصفوف والمواد. حدّث الصفحة وحاول مجددًا."));
    }
  }

  function updateSubjects() {
    const selected = $("grade").value;
    const found = catalog.find((item) => item.name === selected);
    const sel = $("subject");
    sel.replaceChildren();
    const subjects = found?.subjects || [];
    if (!subjects.length) {
      sel.add(new Option("لا توجد مواد متاحة لهذا الصف", ""));
      sel.disabled = true;
      return;
    }
    sel.add(new Option("اختر المادة", ""));
    const subjectLabels = {
      "الرياضيات": "الرياضيات / Mathematics",
      "العلوم": "العلوم / Science",
      "الفيزياء": "الفيزياء / Physics",
      "الكيمياء": "الكيمياء / Chemistry",
      "الأحياء": "الأحياء / Biology",
    };
    subjects.forEach((subject) => {
      sel.add(new Option(subjectLabels[subject] || subject, subject));
    });
    sel.disabled = false;
    if (!responseLanguageTouched) {
      $("responseLanguage").value = ["الرياضيات", "العلوم"].includes(sel.value) ? "both" : "ar";
    }
  }

  $("grade").addEventListener("change", updateSubjects);
  $("subject").addEventListener("change", () => {
    if (!responseLanguageTouched) {
      $("responseLanguage").value = ["الرياضيات", "العلوم"].includes($("subject").value) ? "both" : "ar";
    }
  });
  $("responseLanguage").addEventListener("change", () => {
    responseLanguageTouched = true;
  });

  /* ===== Room Create / Leave ===== */
  function readProfile() {
    const name = $("name").value.trim();
    const grade = $("grade").value;
    const subject = $("subject").value;
    const term = $("term").value;
    const lesson = $("lesson").value.trim();
    const response_language = $("responseLanguage").value || "ar";
    if (catalogState !== "ready") {
      throw new Error("قائمة الصفوف والمواد غير جاهزة. حدّث الصفحة وحاول مرة أخرى.");
    }
    if (!name || !grade || !subject) {
      throw new Error("اكتب اسم العرض واختر الصف والمادة أولًا.");
    }
    return { name, grade, subject, term, lesson, response_language };
  }

  function enterRoom(data, profile) {
    roomCode = data.code;
    roomToken = data.token;
    roomGrade = data.grade || profile.grade;
    roomSubject = data.subject || profile.subject;
    roomTerm = data.term || profile.term;
    roomLesson = data.lesson || profile.lesson || "";
    studentName = profile.name;

    $("roomCode").textContent = roomCode;
    $("roomMeta").textContent = `${roomGrade} · ${roomSubject} · ${roomTerm}`;
    $("entryScreen").hidden = true;
    $("classroomScreen").hidden = false;

    fitCanvas(false);
    if (!restorePersistedBoard()) pushUndoSnapshot();
    connectBoardSocket();
    setStatus("roomStatus", "متصل بالحصة");
  }

  $("createBtn").addEventListener("click", async () => {
    try {
      setStatus("entryStatus", "جارٍ تجهيز حصتك الخاصة...");
      const profile = readProfile();
      const data = await api("/classroom/create", profile);
      enterRoom(data, profile);
    } catch (err) {
      setStatus("entryStatus", err.message);
    }
  });

  $("leaveBtn").addEventListener("click", () => {
    stopLiveSession(false);
    if (ws) {
      ws.close();
      ws = null;
    }
    if ("speechSynthesis" in window) speechSynthesis.cancel();
    roomCode = null;
    roomToken = null;
    undoStack = [];
    redoStack = [];
    $("classroomScreen").hidden = true;
    $("entryScreen").hidden = false;
    setStatus("entryStatus", "");
  });

  $("copyCode").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(roomCode || "");
      showToast("تم نسخ كود الحصة: " + roomCode);
    } catch {
      showToast("كود الحصة: " + roomCode);
    }
  });

  $("dismissTip").addEventListener("click", () => {
    $("rotateTip").style.display = "none";
  });

  /* ===== Board WebSocket (Whiteboard sync + HTTP teacher events) ===== */
  function connectBoardSocket() {
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    const qs = new URLSearchParams({
      token: roomToken || "",
      name: studentName || "طالب",
      grade: roomGrade || "",
      subject: roomSubject || "",
      term: roomTerm || "",
    });
    ws = new WebSocket(`${scheme}://${location.host}/classroom/ws/${roomCode}?${qs.toString()}`);
    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "system") {
          setStatus("roomStatus", "متصل وآمن");
        } else if (msg.type === "draw" && Array.isArray(msg.points) && msg.points.length === 2) {
          drawSegment(msg.points[0], msg.points[1], msg.color || "#1d3557", msg.width || 3, Boolean(msg.eraser), false);
        } else if (msg.type === "clear") {
          clearCanvasOnly();
        } else if (msg.type === "teacher") {
          if (msg.answer) appendFeed("teacher", msg.answer, false);
          if (Array.isArray(msg.sources)) showSources(msg.sources);
          if (Array.isArray(msg.actions) && msg.actions.length) {
            applyBoardActions(msg.actions);
          }
        }
      } catch {
        // Ignore malformed event
      }
    };
    ws.onclose = () => {
      setStatus("roomStatus", "انقطع اتصال السبورة");
    };
  }

  /* ===== Interactive High-DPI Canvas & Undo/Redo ===== */
  function fitCanvas(preserve = true) {
    const rect = boardSurface.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);

    let snapshot = null;
    if (preserve && canvas.width > 0 && canvas.height > 0) {
      snapshot = document.createElement("canvas");
      snapshot.width = canvas.width;
      snapshot.height = canvas.height;
      snapshot.getContext("2d").drawImage(canvas, 0, 0);
    }

    canvas.width = Math.round(rect.width * dpr);
    canvas.height = Math.round(rect.height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";

    if (snapshot) {
      ctx.drawImage(snapshot, 0, 0, snapshot.width, snapshot.height, 0, 0, rect.width, rect.height);
    }
  }

  function pushUndoSnapshot() {
    try {
      const snap = canvas.toDataURL("image/png");
      if (roomCode) {
        try { sessionStorage.setItem("mozaker:board:" + roomCode, snap); } catch {}
      }
      undoStack.push(snap);
      if (undoStack.length > 25) undoStack.shift();
      redoStack = [];
    } catch {
      // Ignore snapshot errors
    }
  }

  function restoreSnapshot(dataUrl) {
    const img = new Image();
    img.onload = () => {
      const rect = boardSurface.getBoundingClientRect();
      ctx.save();
      ctx.globalCompositeOperation = "source-over";
      ctx.clearRect(0, 0, rect.width, rect.height);
      ctx.drawImage(img, 0, 0, rect.width, rect.height);
      ctx.restore();
    };
    img.src = dataUrl;
  }

  function restorePersistedBoard() {
    if (!roomCode) return false;
    let saved = null;
    try { saved = sessionStorage.getItem("mozaker:board:" + roomCode); } catch {}
    if (!saved) return false;
    const img = new Image();
    img.onload = () => {
      const rect = boardSurface.getBoundingClientRect();
      ctx.save();
      ctx.globalCompositeOperation = "source-over";
      ctx.clearRect(0, 0, rect.width, rect.height);
      ctx.drawImage(img, 0, 0, rect.width, rect.height);
      ctx.restore();
      undoStack = [canvas.toDataURL("image/png")];
      redoStack = [];
    };
    img.onerror = () => {
      try { sessionStorage.removeItem("mozaker:board:" + roomCode); } catch {}
    };
    img.src = saved;
    return true;
  }

  function clearCanvasOnly() {
    const rect = boardSurface.getBoundingClientRect();
    ctx.save();
    ctx.globalCompositeOperation = "source-over";
    ctx.clearRect(0, 0, rect.width, rect.height);
    ctx.restore();
  }

  function pointFromEvent(e) {
    const rect = canvas.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)),
      y: Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height)),
    };
  }

  function drawSegment(a, b, color, width, isEraser, isHighlighter) {
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    ctx.save();
    if (isEraser) {
      ctx.globalCompositeOperation = "destination-out";
      ctx.strokeStyle = "rgba(0,0,0,1)";
      ctx.lineWidth = Math.max(12, width * 3.5);
    } else if (isHighlighter) {
      ctx.globalCompositeOperation = "source-over";
      ctx.globalAlpha = 0.28;
      ctx.strokeStyle = color;
      ctx.lineWidth = Math.max(14, width * 3);
    } else {
      ctx.globalCompositeOperation = "source-over";
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
    }
    ctx.beginPath();
    ctx.moveTo(a.x * w, a.y * h);
    ctx.lineTo(b.x * w, b.y * h);
    ctx.stroke();
    ctx.restore();
  }

  canvas.addEventListener("pointerdown", (e) => {
    drawing = true;
    lastPoint = pointFromEvent(e);
    canvas.setPointerCapture(e.pointerId);
  });

  canvas.addEventListener("pointermove", (e) => {
    if (!drawing || !lastPoint) return;
    const next = pointFromEvent(e);
    const isEraser = activeTool === "eraser";
    const isHighlighter = activeTool === "highlighter";
    drawSegment(lastPoint, next, penColor, penWidth, isEraser, isHighlighter);
    if (!isHighlighter && ws?.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({
        type: "draw",
        points: [lastPoint, next],
        color: penColor,
        width: penWidth,
        eraser: isEraser,
      }));
    }
    lastPoint = next;
  });

  const endDraw = () => {
    if (drawing) {
      drawing = false;
      lastPoint = null;
      pushUndoSnapshot();
    }
  };
  canvas.addEventListener("pointerup", endDraw);
  canvas.addEventListener("pointercancel", endDraw);

  /* ===== Rich AI Whiteboard Renderer (live audio service + HTTP Teacher) ===== */
  function resolveBoardColor(color) {
    const isChalk = $("boardBg").value === "chalk";
    if (!color) return isChalk ? "#fef08a" : "#1d3557";
    if (isChalk && (color === "#1d3557" || color === "#1a202c")) return "#f8fafc";
    return color;
  }

  function wrapLines(text, maxWidth) {
    const words = String(text || "").split(/\s+/);
    const lines = [];
    let current = "";
    for (const word of words) {
      const test = current ? current + " " + word : word;
      if (ctx.measureText(test).width > maxWidth && current) {
        lines.push(current);
        current = word;
      } else {
        current = test;
      }
    }
    if (current) lines.push(current);
    return lines;
  }

  function roundRectPath(x, y, w, h, r) {
    const radius = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + radius, y);
    ctx.arcTo(x + w, y, x + w, y + h, radius);
    ctx.arcTo(x + w, y + h, x, y + h, radius);
    ctx.arcTo(x, y + h, x, y, radius);
    ctx.arcTo(x, y, x + w, y, radius);
    ctx.closePath();
  }

  function drawSingleAction(action) {
    if (!action || typeof action !== "object") return;
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    if (!w || !h) return;

    const num = (k, def = 0) => {
      const v = Number(action[k]);
      return Number.isFinite(v) ? Math.max(0, Math.min(1, v)) : def;
    };

    if (action.type === "clear") {
      clearCanvasOnly();
      return;
    }

    const color = resolveBoardColor(action.color);
    const isChalk = $("boardBg").value === "chalk";
    ctx.save();
    ctx.globalCompositeOperation = "source-over";
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineWidth = Math.max(2, Math.min(8, Number(action.width) || 3));

    if (action.type === "text") {
      const size = Math.max(14, Math.min(38, Number(action.size) || 22));
      const tx = num("x", 0.5) * w;
      const ty = num("y", 0.15) * h;
      ctx.font = `800 ${Math.round(size)}px Tajawal, sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      const lines = wrapLines(action.text, w * 0.86);
      const lineHeight = size * 1.38;
      lines.forEach((line, idx) => {
        ctx.fillText(line, tx, ty + (idx - (lines.length - 1) / 2) * lineHeight, w * 0.9);
      });
    } else if (action.type === "card") {
      const cw = num("w", 0.4) * w;
      const ch = num("h", 0.24) * h;
      const cx = Math.min(w - cw - 8, Math.max(8, num("x", 0.08) * w));
      const cy = Math.min(h - ch - 8, Math.max(8, num("y", 0.18) * h));
      roundRectPath(cx, cy, cw, ch, 14);
      ctx.fillStyle = isChalk ? "rgba(255,255,255,0.08)" : "rgba(255,255,255,0.88)";
      ctx.fill();
      ctx.strokeStyle = color;
      ctx.lineWidth = 2.5;
      ctx.stroke();

      // Accent top bar
      ctx.fillStyle = color;
      ctx.fillRect(cx + 12, cy + 10, Math.max(24, cw - 24), 4);

      if (action.title) {
        ctx.font = "800 17px Tajawal, sans-serif";
        ctx.textAlign = "right";
        ctx.textBaseline = "top";
        ctx.fillStyle = color;
        ctx.fillText(String(action.title).slice(0, 80), cx + cw - 14, cy + 20, cw - 28);
      }
      if (action.body) {
        ctx.font = "600 15px Tajawal, sans-serif";
        ctx.textAlign = "right";
        ctx.textBaseline = "top";
        ctx.fillStyle = isChalk ? "#f1f5f9" : "#1e293b";
        const bodyLines = wrapLines(action.body, cw - 28);
        bodyLines.slice(0, 6).forEach((ln, i) => {
          ctx.fillText(ln, cx + cw - 14, cy + 48 + i * 22, cw - 28);
        });
      }
    } else if (action.type === "line" || action.type === "arrow") {
      const x1 = num("x1") * w;
      const y1 = num("y1") * h;
      const x2 = num("x2") * w;
      const y2 = num("y2") * h;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
      if (action.type === "arrow") {
        const angle = Math.atan2(y2 - y1, x2 - x1);
        const head = 13;
        ctx.beginPath();
        ctx.moveTo(x2, y2);
        ctx.lineTo(x2 - head * Math.cos(angle - Math.PI / 6), y2 - head * Math.sin(angle - Math.PI / 6));
        ctx.lineTo(x2 - head * Math.cos(angle + Math.PI / 6), y2 - head * Math.sin(angle + Math.PI / 6));
        ctx.closePath();
        ctx.fill();
        if (action.label) {
          ctx.font = "700 14px Tajawal, sans-serif";
          ctx.textAlign = "center";
          ctx.textBaseline = "bottom";
          ctx.fillText(String(action.label).slice(0, 60), (x1 + x2) / 2, (y1 + y2) / 2 - 6);
        }
      }
    } else if (action.type === "circle") {
      const cx = num("x") * w;
      const cy = num("y") * h;
      const r = num("r", 0.08) * Math.min(w, h);
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
      ctx.fillStyle = isChalk ? "rgba(255,255,255,0.06)" : "rgba(37,99,235,0.06)";
      ctx.fill();
      ctx.stroke();
      if (action.label) {
        ctx.font = "700 15px Tajawal, sans-serif";
        ctx.fillStyle = color;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(String(action.label).slice(0, 60), cx, cy, r * 1.8);
      }
    } else if (action.type === "rect") {
      const rx = num("x") * w;
      const ry = num("y") * h;
      const rw = num("w", 0.25) * w;
      const rh = num("h", 0.16) * h;
      roundRectPath(rx, ry, rw, rh, 10);
      ctx.fillStyle = isChalk ? "rgba(255,255,255,0.06)" : "rgba(15,118,110,0.07)";
      ctx.fill();
      ctx.stroke();
      if (action.label) {
        ctx.font = "700 15px Tajawal, sans-serif";
        ctx.fillStyle = color;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(String(action.label).slice(0, 60), rx + rw / 2, ry + rh / 2, rw - 16);
      }
    }
    ctx.restore();
  }

  function applyBoardActions(actions) {
    flashAiDrawPill();
    actions.slice(0, 24).forEach((action, idx) => {
      setTimeout(() => {
        drawSingleAction(action);
        if (idx === Math.min(actions.length, 24) - 1) pushUndoSnapshot();
      }, idx * 140);
    });
  }

  /* ===== Toolbar Wiring ===== */
  document.querySelectorAll("[data-tool]").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeTool = btn.dataset.tool;
      document.querySelectorAll("[data-tool]").forEach((b) => b.classList.toggle("active", b === btn));
    });
  });

  document.querySelectorAll(".c-dot").forEach((dot) => {
    dot.addEventListener("click", () => {
      penColor = dot.dataset.color;
      $("penColor").value = penColor;
      document.querySelectorAll(".c-dot").forEach((d) => d.classList.toggle("active", d === dot));
      if (activeTool === "eraser") {
        activeTool = "pen";
        document.querySelectorAll("[data-tool]").forEach((b) => b.classList.toggle("active", b.dataset.tool === "pen"));
      }
    });
  });

  $("penColor").addEventListener("input", (e) => {
    penColor = e.target.value;
    document.querySelectorAll(".c-dot").forEach((d) => d.classList.remove("active"));
  });

  $("penWidth").addEventListener("input", (e) => {
    penWidth = Number(e.target.value) || 3;
  });

  $("boardBg").addEventListener("change", (e) => {
    boardSurface.className = "board-surface bg-" + e.target.value;
  });

  $("undoBtn").addEventListener("click", () => {
    if (undoStack.length <= 1) return;
    const current = undoStack.pop();
    redoStack.push(current);
    restoreSnapshot(undoStack[undoStack.length - 1]);
  });

  $("redoBtn").addEventListener("click", () => {
    if (!redoStack.length) return;
    const next = redoStack.pop();
    undoStack.push(next);
    restoreSnapshot(next);
  });

  $("clearBoardBtn").addEventListener("click", () => {
    clearCanvasOnly();
    pushUndoSnapshot();
    if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "clear" }));
  });

  $("saveBoardBtn").addEventListener("click", () => {
    const out = document.createElement("canvas");
    out.width = canvas.width;
    out.height = canvas.height;
    const octx = out.getContext("2d");
    octx.fillStyle = $("boardBg").value === "chalk" ? "#163329" : "#fffef9";
    octx.fillRect(0, 0, out.width, out.height);
    octx.drawImage(canvas, 0, 0);
    const link = document.createElement("a");
    link.download = `mozaker-board-${roomCode || "lesson"}.png`;
    link.href = out.toDataURL("image/png");
    link.click();
    showToast("تم حفظ صورة السبورة");
  });

  window.addEventListener("resize", () => {
    if (!$("classroomScreen").hidden) fitCanvas(true);
  });

  /* ===== live audio service Audio + Live Whiteboard Engine ===== */
  function encodePcm16(floatData, inputRate, targetRate = 16000) {
    const ratio = inputRate / targetRate;
    const outLen = Math.floor(floatData.length / ratio);
    const buffer = new ArrayBuffer(outLen * 2);
    const view = new DataView(buffer);
    for (let i = 0; i < outLen; i++) {
      const pos = i * ratio;
      const left = Math.floor(pos);
      const frac = pos - left;
      const a = floatData[left] || 0;
      const b = floatData[Math.min(left + 1, floatData.length - 1)] || a;
      const sample = Math.max(-1, Math.min(1, a + (b - a) * frac));
      view.setInt16(i * 2, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
    }
    return buffer;
  }

  function bytesToBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    let binary = "";
    for (let i = 0; i < bytes.length; i += 0x8000) {
      binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    }
    return btoa(binary);
  }

  function stopLivePlayback() {
    livePlaying.forEach((src) => {
      try { src.stop(); } catch {}
    });
    livePlaying = [];
    livePlayAt = liveContext ? liveContext.currentTime : 0;
  }

  function playLiveAudio(encoded) {
    if (!liveContext) return;
    const binary = atob(encoded);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
    const view = new DataView(bytes.buffer);
    const count = Math.floor(bytes.length / 2);
    if (!count) return;
    const audioBuf = liveContext.createBuffer(1, count, 24000);
    const channel = audioBuf.getChannelData(0);
    for (let i = 0; i < count; i++) {
      channel[i] = view.getInt16(i * 2, true) / 0x8000;
    }
    const src = liveContext.createBufferSource();
    src.buffer = audioBuf;
    src.connect(liveContext.destination);
    const startAt = Math.max(liveContext.currentTime + 0.03, livePlayAt);
    src.start(startAt);
    livePlayAt = startAt + audioBuf.duration;
    livePlaying.push(src);
    setOrbState("speaking");
    src.onended = () => {
      livePlaying = livePlaying.filter((item) => item !== src);
      if (!livePlaying.length && liveActive) setOrbState("listening");
    };
  }

  async function startLiveSession() {
    if (liveActive) return;
    if (!navigator.mediaDevices?.getUserMedia) {
      appendFeed("system", "المتصفح لا يدعم الميكروفون المباشر هنا. يمكنك الكتابة للمدرس بالأسفل.");
      return;
    }

    $("startLiveBtn").disabled = true;
    setStatus("roomStatus", "جارٍ فتح الميكروفون والاتصال بخدمة الشرح الصوتي...");
    setLiveBadge("جارٍ الاتصال...");

    try {
      liveStream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      liveContext = new AudioCtx();
      if (liveContext.state === "suspended") await liveContext.resume();

      const scheme = location.protocol === "https:" ? "wss" : "ws";
      const qs = new URLSearchParams({
        token: roomToken || "",
        grade: roomGrade || "",
        subject: roomSubject || "",
        term: roomTerm || "",
      });
      liveSocket = new WebSocket(`${scheme}://${location.host}/classroom/live/${roomCode}?${qs.toString()}`);

      liveSocket.onmessage = (event) => {
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === "live_status" && msg.status === "connected") {
            liveActive = true;
            micMuted = false;
            $("startLiveBtn").hidden = true;
            $("liveSubControls").hidden = false;
            $("muteBtn").textContent = "كتم الصوت";
            setLiveBadge("الصوت مباشر");
            $("teacherState").textContent = "بسمعك دلوقتي — اتكلم أو قاطعني في أي لحظة!";
            setOrbState("listening");
            showSources(msg.sources || []);
            beginMicStreaming();
          } else if (msg.type === "live_audio" && msg.data) {
            playLiveAudio(msg.data);
          } else if (msg.type === "live_board_action" && msg.action) {
            flashAiDrawPill();
            drawSingleAction(msg.action);
            pushUndoSnapshot();
          } else if (msg.type === "live_transcript") {
            if (msg.speaker === "student") {
              activeTeacherMsg = null;
              appendFeed("student", msg.text, Boolean(activeStudentMsg));
            } else {
              activeStudentMsg = null;
              appendFeed("teacher", msg.text, Boolean(activeTeacherMsg));
            }
          } else if (msg.type === "live_interrupted") {
            stopLivePlayback();
            activeTeacherMsg = null;
            setOrbState("listening");
            $("teacherState").textContent = "سامعك، كمّل سؤالك...";
          } else if (msg.type === "live_turn_complete") {
            activeStudentMsg = null;
            activeTeacherMsg = null;
            if (!livePlaying.length) setOrbState("listening");
          } else if (msg.type === "live_warning" && msg.message) {
            showToast(msg.message);
          } else if (msg.type === "live_error") {
            appendFeed("system", msg.message || "تعذر تشغيل جلسة الشرح الصوتي.");
            stopLiveSession(false);
          }
        } catch {
          // Ignore malformed frame
        }
      };

      liveSocket.onerror = () => {
        appendFeed("system", "تعذر الاتصال بخدمة الشرح الصوتي. يمكنك استخدام الكتابة وصوت المتصفح.");
        stopLiveSession(false);
      };

      liveSocket.onclose = () => {
        if (liveActive) stopLiveSession(false);
      };
    } catch {
      appendFeed("system", "تعذر تشغيل الميكروفون. تأكد من السماح بالوصول للميكروفون أو اكتب سؤالك.");
      stopLiveSession(false);
    } finally {
      $("startLiveBtn").disabled = false;
    }
  }

  function beginMicStreaming() {
    if (!liveStream || !liveContext) return;
    const source = liveContext.createMediaStreamSource(liveStream);
    liveProcessor = liveContext.createScriptProcessor(4096, 1, 1);
    liveGain = liveContext.createGain();
    liveGain.gain.value = 0;

    liveProcessor.onaudioprocess = (event) => {
      if (!liveActive || micMuted || liveSocket?.readyState !== WebSocket.OPEN) return;
      const samples = event.inputBuffer.getChannelData(0);
      const pcm = encodePcm16(samples, liveContext.sampleRate, 16000);
      liveSocket.send(JSON.stringify({ type: "audio", data: bytesToBase64(pcm) }));
    };

    source.connect(liveProcessor);
    liveProcessor.connect(liveGain);
    liveGain.connect(liveContext.destination);
  }

  function stopLiveSession(sendStop = true) {
    liveActive = false;
    micMuted = false;
    activeStudentMsg = null;
    activeTeacherMsg = null;
    stopLivePlayback();

    if (liveSocket) {
      if (sendStop && liveSocket.readyState === WebSocket.OPEN) {
        try { liveSocket.send(JSON.stringify({ type: "stop" })); } catch {}
      }
      try { liveSocket.close(); } catch {}
      liveSocket = null;
    }
    if (liveProcessor) {
      try { liveProcessor.disconnect(); } catch {}
      liveProcessor = null;
    }
    if (liveGain) {
      try { liveGain.disconnect(); } catch {}
      liveGain = null;
    }
    if (liveStream) {
      liveStream.getTracks().forEach((track) => track.stop());
      liveStream = null;
    }
    if (liveContext) {
      try { liveContext.close(); } catch {}
      liveContext = null;
    }

    $("startLiveBtn").hidden = false;
    $("startLiveBtn").disabled = false;
    $("liveSubControls").hidden = true;
    setLiveBadge("جاهز للبدء");
    setOrbState("idle");
    $("teacherState").textContent = "الحصة الصوتية متوقفة — تقدر تعيد تشغيلها أو تكتب سؤالك.";
  }

  $("startLiveBtn").addEventListener("click", startLiveSession);
  $("stopLiveBtn").addEventListener("click", () => stopLiveSession(true));
  $("muteBtn").addEventListener("click", () => {
    micMuted = !micMuted;
    $("muteBtn").textContent = micMuted ? "إلغاء الكتم" : "كتم الصوت";
    $("teacherState").textContent = micMuted ? "الميكروفون مكتوم مؤقتًا" : "بسمعك دلوقتي...";
  });

  /* ===== Text Question Fallback (also works during Live!) ===== */
  async function askTeacherText(question) {
    const clean = question.trim();
    if (!clean) return;
    if (liveActive && liveSocket?.readyState === WebSocket.OPEN) {
      liveSocket.send(JSON.stringify({ type: "text", text: clean }));
      activeTeacherMsg = null;
      appendFeed("student", clean, false);
      return;
    }

    appendFeed("student", clean, false);
    $("teacherState").textContent = "المدرس بيكتب الشرح والسبورة...";
    $("askSendBtn").disabled = true;
    setOrbState("speaking");

    try {
      const data = await api("/classroom/teacher", { code: roomCode, message: clean }, true);
      lastAnswer = data.answer || "";
      appendFeed("teacher", lastAnswer, false);
      showSources(data.sources || []);
      if (Array.isArray(data.actions) && data.actions.length) {
        applyBoardActions(data.actions);
      }
      $("teacherState").textContent = "المدرس خلّص الشرح — اسأل سؤال تاني!";
      speakAnswer();
    } catch (err) {
      appendFeed("system", err.message);
      $("teacherState").textContent = "حدثت مشكلة، حاول مجددًا.";
    } finally {
      $("askSendBtn").disabled = false;
      setOrbState("idle");
    }
  }

  $("askForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const q = $("questionInput").value.trim();
    if (!q) return;
    $("questionInput").value = "";
    askTeacherText(q);
  });

  function speakAnswer() {
    if (!lastAnswer || !("speechSynthesis" in window)) return;
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(lastAnswer);
    u.lang = "ar-EG";
    u.rate = 0.96;
    speechSynthesis.speak(u);
  }

  $("speakBtn").addEventListener("click", speakAnswer);
  $("stopAudioBtn").addEventListener("click", () => {
    if ("speechSynthesis" in window) speechSynthesis.cancel();
    stopLivePlayback();
    showToast("تم إيقاف الصوت");
  });

  loadCatalog();
})();
