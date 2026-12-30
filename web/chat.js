  /* إعداد المحادثات */
(() => {
  "use strict";

  const API_URL =
    location.protocol === "http:" || location.protocol === "https:"
      ? location.origin
      : "http://127.0.0.1:8000";

  const $ = (sel) => document.querySelector(sel);
  const viewport = $("#messagesViewport");
  const msgsEl = $("#msgs");
  const listEl = $("#list");
  const searchEl = $("#searchChats");
  const inp = $("#inp");
  const sendBtn = $("#send");
  const stopBtn = $("#stopBtn");
  const dot = $("#dot");
  const st = $("#st");
  const side = $("#side");
  const scrim = $("#scrim");
  const pop = $("#pop");
  const att = $("#att");
  const attImg = $("#attImg");
  const attName = $("#attName");
  const attSt = $("#attSt");
  const fileEl = $("#file");
  const jumpBtn = $("#jumpBottom");
  const toastEl = $("#toast");
  const responseLanguageSelect = $("#responseLanguage");

  const NEW_TITLE = "محادثة جديدة";
  const SUGG = [
    "اشرح لي الفاعل والمفعول به بأمثلة",
    "حل لي معادلة: 3س + 5 = 20 خطوة بخطوة",
    "اعمل لي جدول مذاكرة ذكي ليومي",
    "إنت مين؟",
  ];
  const DIACRITICS_RE = /[\u064B-\u065F\u0670]/;

  const store = {
    get(key, fallback) {
      try {
        const raw = localStorage.getItem(key);
        return raw ? JSON.parse(raw) : fallback;
      } catch {
        return fallback;
      }
    },
    set(key, val) {
      try {
        localStorage.setItem(key, JSON.stringify(val));
      } catch {
        // Storage unavailable
      }
    },
  };

  let chats = Array.isArray(store.get("mz_chats", [])) ? store.get("mz_chats", []) : [];
  if (responseLanguageSelect) {
    const savedLanguage = store.get("mz_response_language", "auto");
    responseLanguageSelect.value = ["auto", "ar", "en", "both"].includes(savedLanguage) ? savedLanguage : "auto";
    responseLanguageSelect.addEventListener("change", () => {
      store.set("mz_response_language", responseLanguageSelect.value);
    });
  }
  let cur = null;
  let attached = null;
  let toastTimer = null;
  const live = new Map();
  const imgs = new WeakMap();
  let queue = Promise.resolve();

  /* ===== Utilities ===== */
  function showToast(text) {
    toastEl.textContent = text;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("show"), 2200);
  }

  function saveAll() {
    let unpinned = 0;
    chats = chats.filter((c) => c.pinned || ++unpinned <= 50);
    store.set("mz_chats", chats);
  }

  function fullText(m) {
    return m.extra
      ? "نص من صورة مرفقة:\n" + m.extra + "\n\nسؤالي: " + m.content
      : m.content;
  }

  /* ===== Smart Scroll Management (NO forced lock!) ===== */
  function isNearBottom(threshold = 96) {
    return viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight <= threshold;
  }

  function updateJumpButton() {
    const canScroll = viewport.scrollHeight > viewport.clientHeight + 24;
    jumpBtn.classList.toggle("show", canScroll && !isNearBottom(110));
  }

  function scrollToBottom(behavior = "auto") {
    viewport.scrollTo({ top: viewport.scrollHeight, behavior });
    requestAnimationFrame(updateJumpButton);
  }

  viewport.addEventListener("scroll", updateJumpButton, { passive: true });
  jumpBtn.addEventListener("click", () => scrollToBottom("smooth"));

  /* Keep exact height synced with mobile virtual keyboard via visualViewport */
  function syncViewport() {
    const vv = window.visualViewport;
    const root = document.documentElement.style;
    if (vv) {
      root.setProperty("--vv-height", vv.height + "px");
      root.setProperty("--vv-top", vv.offsetTop + "px");
    } else {
      root.setProperty("--vv-height", window.innerHeight + "px");
      root.setProperty("--vv-top", "0px");
    }
    requestAnimationFrame(updateJumpButton);
  }

  if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", syncViewport);
    window.visualViewport.addEventListener("scroll", syncViewport);
  }
  window.addEventListener("resize", syncViewport);

  /* ===== Message Rendering (Zero innerHTML!) ===== */
  function buildBubbleRow(roleClass, text, imgUrl, isErr = false) {
    const row = document.createElement("div");
    row.className = "msg-row " + roleClass + (isErr ? " err" : "");

    const bubble = document.createElement("div");
    bubble.className = "bubble";
    if (imgUrl) {
      const im = document.createElement("img");
      im.src = imgUrl;
      im.alt = "الصورة المرفقة";
      bubble.append(im);
    }
    bubble.append(document.createTextNode(text));
    row.append(bubble);

    if (text && !isErr) {
      const tools = document.createElement("div");
      tools.className = "msg-tools";
      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "copy-mini";
      copyBtn.textContent = "نسخ";
      copyBtn.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(bubble.textContent || text);
          showToast("تم النسخ");
        } catch {
          showToast("تعذر النسخ تلقائيًا");
        }
      });
      tools.append(copyBtn);
      row.append(tools);
    }

    msgsEl.append(row);
    return { row, bubble };
  }

  function renderWelcome() {
    const box = document.createElement("div");
    box.className = "hello-box";

    const mark = document.createElement("div");
    mark.className = "hello-mark";
    mark.textContent = "م";

    const h2 = document.createElement("h2");
    h2.textContent = "أهلًا بك في مُذاكِر";

    const p = document.createElement("p");
    p.textContent = "اسأل في أي درس أو ارفع صورة مسألة، أو اختر سؤالًا للبدء فورًا.";

    const chips = document.createElement("div");
    chips.className = "chips";
    SUGG.forEach((label) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip";
      btn.textContent = label;
      btn.addEventListener("click", () => send(label));
      chips.append(btn);
    });

    box.append(mark, h2, p, chips);
    msgsEl.append(box);
  }

  function lockComposer() {
    const waiting = Boolean(cur && live.has(cur));
    sendBtn.disabled = waiting;
    stopBtn.hidden = !waiting;
    inp.placeholder = waiting ? "جارٍ كتابة الإجابة... تقدر تقلّب براحتك" : "اكتب سؤالك هنا...";
  }

  function render(options = {}) {
    const { preserveScroll = false, stickBottom = false } = options;
    const prevTop = viewport.scrollTop;
    const wasBottom = isNearBottom(96);

    msgsEl.replaceChildren();
    if (!cur.msgs.length) renderWelcome();

    cur.msgs.forEach((m) => {
      const note = m.pic && !imgs.has(m) ? "[صورة مرفقة]\n" : "";
      buildBubbleRow(m.role === "user" ? "u" : "b", note + m.content, imgs.get(m), Boolean(m.err));
    });

    const state = live.get(cur);
    if (state) {
      const built = buildBubbleRow("b", state.text || "بيفكّر", null, false);
      built.bubble.className = state.text ? "bubble streaming" : "bubble typing";
      state.el = built.bubble;
    }

    renderList();
    lockComposer();

    if (stickBottom || (!preserveScroll && wasBottom)) {
      requestAnimationFrame(() => scrollToBottom("auto"));
    } else if (preserveScroll) {
      viewport.scrollTop = prevTop;
      requestAnimationFrame(updateJumpButton);
    } else {
      requestAnimationFrame(updateJumpButton);
    }
  }

  /* ===== Sidebar History & Context Menu ===== */
  function orderedChats() {
    const q = (searchEl.value || "").trim().toLowerCase();
    const filtered = q
      ? chats.filter((c) => String(c.title || "").toLowerCase().includes(q))
      : chats;
    return filtered.filter((c) => c.pinned).concat(filtered.filter((c) => !c.pinned));
  }

  function closePop() {
    pop.hidden = true;
    pop.replaceChildren();
  }

  function openPop(c, row, x, y) {
    pop.replaceChildren();
    const add = (label, fn, cls) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = label;
      if (cls) b.className = cls;
      b.addEventListener("click", () => {
        closePop();
        fn();
      });
      pop.append(b);
    };
    add(c.pinned ? "إلغاء التثبيت" : "تثبيت", () => {
      c.pinned = !c.pinned;
      saveAll();
      renderList();
    });
    add("تغيير الاسم", () => startRename(c, row));
    add("مسح", () => {
      if (confirm("تمسح المحادثة دي؟")) removeChat(c);
    }, "danger");

    pop.hidden = false;
    const w = pop.offsetWidth;
    const h = pop.offsetHeight;
    pop.style.left = Math.max(8, Math.min(x, window.innerWidth - w - 8)) + "px";
    pop.style.top = Math.max(8, Math.min(y, window.innerHeight - h - 8)) + "px";
    pop.querySelector("button")?.focus();
  }

  function startRename(c, row) {
    const box = document.createElement("input");
    box.className = "ren";
    box.value = c.title;
    box.maxLength = 60;
    box.setAttribute("aria-label", "اسم المحادثة");
    row.replaceChildren(box);
    box.focus();
    box.select();
    let done = false;
    const finish = (ok) => {
      if (done) return;
      done = true;
      const v = box.value.trim();
      if (ok && v) {
        c.title = v;
        saveAll();
      }
      renderList();
    };
    box.addEventListener("keydown", (e) => {
      if (e.key === "Enter") finish(true);
      if (e.key === "Escape") finish(false);
    });
    box.addEventListener("blur", () => finish(true));
  }

  function renderList() {
    listEl.replaceChildren();
    const items = orderedChats();
    if (!items.length) {
      const p = document.createElement("p");
      p.className = "side-empty";
      p.textContent = searchEl.value.trim() ? "لا توجد نتائج مطابقة." : "مفيش محادثات محفوظة لسه.";
      listEl.append(p);
      return;
    }

    items.forEach((c) => {
      const row = document.createElement("div");
      row.className = "chat-item" + (c === cur ? " on" : "");

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "t";
      btn.textContent = (c.pinned ? "• " : "") + (live.has(c) ? "… " : "") + c.title;

      let timer = null;
      let sx = 0;
      let sy = 0;
      let longPress = false;
      const cancel = () => {
        clearTimeout(timer);
        timer = null;
      };
      btn.addEventListener("pointerdown", (e) => {
        if (e.button > 0) return;
        sx = e.clientX;
        sy = e.clientY;
        longPress = false;
        timer = setTimeout(() => {
          longPress = true;
          openPop(c, row, sx, sy);
        }, 500);
      });
      btn.addEventListener("pointermove", (e) => {
        if (timer && Math.hypot(e.clientX - sx, e.clientY - sy) > 10) cancel();
      });
      ["pointerup", "pointerleave", "pointercancel"].forEach((ev) => btn.addEventListener(ev, cancel));
      btn.addEventListener("click", (e) => {
        if (longPress) {
          e.preventDefault();
          longPress = false;
          return;
        }
        openChat(c);
      });
      btn.addEventListener("contextmenu", (e) => {
        e.preventDefault();
        openPop(c, row, e.clientX, e.clientY);
      });

      row.append(btn);
      listEl.append(row);
    });
  }

  function openSide() {
    side.classList.add("open");
    scrim.classList.add("show");
  }

  function closeSide() {
    side.classList.remove("open");
    scrim.classList.remove("show");
  }

  function openChat(c) {
    cur = c;
    render({ stickBottom: true });
    closeSide();
  }

  function newChat() {
    if (cur && !cur.msgs.length) {
      closeSide();
      inp.focus();
      return;
    }
    cur = { id: Date.now(), title: NEW_TITLE, msgs: [] };
    render({ stickBottom: true });
    closeSide();
    inp.focus();
  }

  function removeChat(c) {
    const state = live.get(c);
    if (state?.ctl) state.ctl.abort();
    chats = chats.filter((x) => x !== c);
    saveAll();
    if (cur === c) {
      cur = null;
      newChat();
    } else {
      renderList();
    }
  }

  /* ===== Health Check ===== */
  async function checkHealth() {
    try {
      const r = await fetch(API_URL + "/health");
      if (!r.ok) throw new Error(String(r.status));
      const data = await r.json();
      dot.classList.toggle("on", Boolean(data.ai_enabled));
      dot.classList.toggle("off", !data.ai_enabled);
      st.textContent = data.ai_enabled ? "متصل وجاهز" : "السيرفر متصل، لكن خدمة المساعد غير مهيأة؛ يلزم ضبط مفتاح API في إعدادات الاستضافة.";
    } catch {
      dot.classList.remove("on");
      dot.classList.add("off");
      st.textContent = "السيرفر غير متصل حاليًا";
    }
  }

  /* ===== Streaming Chat Engine ===== */
  const sleep = (ms) => new Promise((res) => setTimeout(res, ms));

  function paintStreaming(chat, state) {
    if (cur !== chat || !state.el) return;
    const follow = isNearBottom(96);
    state.el.className = "bubble streaming";
    state.el.textContent = state.text;
    if (follow) {
      viewport.scrollTop = viewport.scrollHeight;
    }
    updateJumpButton();
  }

  function startTyper(chat, state) {
    return setInterval(() => {
      if (state.text.length >= state.full.length) return;
      const backlog = state.full.length - state.text.length;
      const step = Math.min(12, Math.max(2, Math.ceil(backlog / 24)));
      let n = state.text.length + step;
      while (n < state.full.length && DIACRITICS_RE.test(state.full[n])) n++;
      state.text = state.full.slice(0, n);
      paintStreaming(chat, state);
    }, 18);
  }

  async function ask(chat, state) {
    const last = chat.msgs[chat.msgs.length - 1];
    const history = chat.msgs
      .slice(0, -1)
      .filter((m) => !m.err)
      .slice(-10)
      .map((m) => ({
        role: m.role,
        content: m.role === "user" ? fullText(m) : m.content,
      }));

    const ctl = new AbortController();
    state.ctl = ctl;
    const timeout = setTimeout(() => ctl.abort(), 180000);
    let failed = false;
    let stoppedByUser = false;
    state.full = "";
    const typer = startTyper(chat, state);

    try {
      const payload = buildChatPayload(
        fullText(last),
        history,
        responseLanguageSelect?.value || "auto",
      );
      const r = await fetch(API_URL + "/chat_stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: payload.body,
        signal: ctl.signal,
      });
      if (!r.ok || !r.body) {
        let detail = r.status === 422
          ? "الرسالة أو سجل المحادثة طويل جدًا أو يحتوي على بيانات غير صحيحة. اختصر السؤال أو أرسل الصورة مرة أخرى."
          : "حدث خطأ في الاتصال بالسيرفر.";
        try {
          const j = await r.json();
          if (typeof j.detail === "string" && j.detail) detail = j.detail;
        } catch {
          // non-JSON
        }
        state.full = detail;
        failed = true;
        return;
      }
      const reader = r.body.getReader();
      const dec = new TextDecoder();
      const keepaliveMarker = "[MOZAKER_KEEPALIVE]";
      let pendingText = "";
      const appendVisibleText = (chunk, flush = false) => {
        pendingText += chunk;
        let visible = "";
        let markerAt;
        while ((markerAt = pendingText.indexOf(keepaliveMarker)) !== -1) {
          visible += pendingText.slice(0, markerAt);
          pendingText = pendingText.slice(markerAt + keepaliveMarker.length);
        }
        if (flush) {
          visible += pendingText;
          pendingText = "";
        } else {
          // Retain a possible marker prefix split across network chunks.
          let overlap = Math.min(pendingText.length, keepaliveMarker.length - 1);
          while (overlap > 0 &&
            pendingText.slice(-overlap) !== keepaliveMarker.slice(0, overlap)) {
            overlap--;
          }
          visible += pendingText.slice(0, pendingText.length - overlap);
          pendingText = pendingText.slice(pendingText.length - overlap);
        }
        state.full += visible;
      };
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        appendVisibleText(dec.decode(value, { stream: true }));
      }
      appendVisibleText(dec.decode(), true);
      if (!state.full.trim()) throw new Error("empty");

      const marker = "\n\n[MOZAKER_ERROR]";
      const idx = state.full.indexOf(marker);
      if (idx !== -1) {
        failed = true;
        state.full = (state.full.slice(0, idx) + "\n" + state.full.slice(idx + marker.length)).trim();
      }
    } catch (err) {
      if (err?.name === "AbortError" && state.abortedByUser) {
        stoppedByUser = true;
      } else {
        failed = true;
      }
    } finally {
      clearTimeout(timeout);
      while (!failed && !stoppedByUser && state.text.length < state.full.length) {
        await sleep(16);
      }
      clearInterval(typer);

      const finalText = stoppedByUser
        ? (state.text || state.full || "تم إيقاف الرد.")
        : failed
          ? (state.full || "حصل خطأ في الاتصال بالسيرفر. جرّب مرة تانية بعد شوية.")
          : state.full;

      chat.msgs.push({
        role: "assistant",
        content: finalText,
        err: failed,
      });
      live.delete(chat);
      saveAll();
      if (cur === chat) {
        render({ preserveScroll: true });
      } else {
        renderList();
      }
    }
  }

  function send(text, attachment) {
    const clean = (text || "").trim();
    const chat = cur;
    if (!chat || live.has(chat) || (!clean && !attachment)) return;

    const msg = { role: "user", content: clean || "اشرحلي النص اللي في الصورة" };
    if (attachment) {
      msg.pic = true;
      msg.extra = attachment.text.slice(0, 6000);
      imgs.set(msg, attachment.url);
    }

    chat.msgs.push(msg);
    if (chat.title === NEW_TITLE) chat.title = msg.content.slice(0, 36);
    if (!chats.includes(chat)) chats.unshift(chat);

    const state = { text: "", full: "", el: null, ctl: null, abortedByUser: false };
    live.set(chat, state);
    saveAll();
    render({ stickBottom: true });

    queue = queue.then(() => ask(chat, state));
  }

  stopBtn.addEventListener("click", () => {
    const state = live.get(cur);
    if (!state) return;
    state.abortedByUser = true;
    state.ctl?.abort();
  });

  /* ===== Image Attachment & OCR ===== */
  function clearAttachment(revoke) {
    if (revoke && attached) URL.revokeObjectURL(attached.url);
    attached = null;
    att.hidden = true;
  }

  fileEl.addEventListener("change", async () => {
    const f = fileEl.files[0];
    fileEl.value = "";
    if (!f) return;
    clearAttachment(true);
    const a = { url: URL.createObjectURL(f), text: "", busy: true };
    attached = a;
    attImg.src = a.url;
    attName.textContent = f.name;
    attSt.textContent = "جارٍ استخراج النص من الصورة...";
    att.hidden = false;

    try {
      const fd = new FormData();
      fd.append("file", f);
      const r = await fetch(API_URL + "/ocr", { method: "POST", body: fd });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) {
        attSt.textContent = typeof data.detail === "string" ? data.detail : "تعذر قراءة الصورة.";
        return;
      }
      a.text = String(data.text || "").trim();
      attSt.textContent = a.text ? "تم استخراج النص وجاهزة للإرسال" : "لم يظهر نص واضح في الصورة";
    } catch {
      attSt.textContent = "تعذر الاتصال بالسيرفر لقراءة الصورة.";
    } finally {
      a.busy = false;
    }
  });

  $("#attachBtn").addEventListener("click", () => fileEl.click());
  $("#attX").addEventListener("click", () => clearAttachment(true));

  /* ===== Composer Events ===== */
  $("#form").addEventListener("submit", (e) => {
    e.preventDefault();
    if (live.has(cur)) return;
    if (attached && attached.busy) {
      attSt.textContent = "انتظر قليلًا حتى ينتهي استخراج النص...";
      return;
    }
    const validAtt = attached && attached.text ? attached : null;
    const text = inp.value.trim();
    if (!text && !validAtt) return;
    inp.value = "";
    inp.style.height = "auto";
    send(text, validAtt);
    clearAttachment(false);
  });

  inp.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      $("#form").requestSubmit();
    }
  });

  inp.addEventListener("input", () => {
    inp.style.height = "auto";
    inp.style.height = Math.min(inp.scrollHeight, 150) + "px";
  });

  $("#newBtn").addEventListener("click", newChat);
  $("#menuBtn").addEventListener("click", openSide);
  $("#sideClose").addEventListener("click", closeSide);
  scrim.addEventListener("click", closeSide);
  searchEl.addEventListener("input", renderList);

  document.addEventListener("pointerdown", (e) => {
    if (!pop.hidden && !pop.contains(e.target)) closePop();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closePop();
      closeSide();
    }
  });
  listEl.addEventListener("scroll", closePop);
  window.addEventListener("resize", closePop);

  syncViewport();
  newChat();
  checkHealth();
})();
