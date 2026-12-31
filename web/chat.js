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
  function buildBubbleRow(roleClass, text, imgUrl, isErr = false, actions = {}) {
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

    if (text && (!isErr || actions.retry)) {
      const tools = document.createElement("div");
      tools.className = "msg-tools";
      const addTool = (label, handler, disabled = false) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "copy-mini";
        button.textContent = label;
        button.disabled = disabled;
        if (handler) button.addEventListener("click", handler);
        tools.append(button);
      };
      if (!isErr) {
        addTool("نسخ", async () => {
          try {
            await navigator.clipboard.writeText(bubble.textContent || text);
            showToast("تم النسخ");
          } catch {
            showToast("تعذر النسخ تلقائيًا");
          }
        });
      }
      if (actions.review) addTool("راجع الإجابة", actions.review);
      if (actions.reviewed) addTool("تمت المراجعة ✓", null, true);
      if (actions.retry) addTool("إعادة المحاولة", actions.retry);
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
      const actions = m.role !== "assistant" ? {} : (m.err || m.incomplete
        ? { retry: () => retryMessage(cur, m) }
        : (m.reviewed ? { reviewed: true } : { review: () => reviewAnswer(cur, m) }));
      buildBubbleRow(m.role === "user" ? "u" : "b", note + m.content, imgs.get(m), Boolean(m.err), actions);
    });

    const state = live.get(cur);
    if (state) {
      const built = buildBubbleRow("b", state.full || "بيفكّر", null, false);
      built.bubble.className = state.full ? "bubble streaming" : "bubble typing";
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
  function paintStreaming(chat, state) {
    if (cur !== chat || !state.el) return;
    const follow = isNearBottom(96);
    state.el.className = "bubble streaming";
    state.el.textContent = state.full;
    if (follow) viewport.scrollTop = viewport.scrollHeight;
    updateJumpButton();
  }

  function appendVisible(chat, state, text) {
    if (!text) return;
    state.full += text;
    paintStreaming(chat, state);
  }

  async function ask(chat, state) {
    const last = chat.msgs[chat.msgs.length - 1];
    const history = chat.msgs.slice(0, -1)
      .filter((m) => !m.err)
      .slice(-10)
      .map((m) => ({ role: m.role, content: m.role === "user" ? fullText(m) : m.content }));

    const ctl = new AbortController();
    state.ctl = ctl;
    const timeout = setTimeout(() => ctl.abort(), 170000);
    let failed = false;
    let incomplete = false;
    let stoppedByUser = false;
    let completed = false;
    let protocolError = null;
    state.full = "";

    const keepaliveMarker = "[MOZAKER_KEEPALIVE]";
    const doneMarker = "[MOZAKER_DONE]";
    const errorMarker = "[MOZAKER_ERROR]";
    const markers = [keepaliveMarker, doneMarker, errorMarker];
    let protocolBuffer = "";

    const parseProtocol = (chunk, flush = false) => {
      protocolBuffer += chunk;
      while (protocolBuffer) {
        let found = null;
        for (const marker of markers) {
          const at = protocolBuffer.indexOf(marker);
          if (at !== -1 && (!found || at < found.at)) found = { marker, at };
        }
        if (!found) {
          if (flush) {
            appendVisible(chat, state, protocolBuffer);
            protocolBuffer = "";
            break;
          }
          let hold = 0;
          for (const marker of markers) {
            const max = Math.min(protocolBuffer.length, marker.length - 1);
            for (let n = max; n > hold; n--) {
              if (protocolBuffer.endsWith(marker.slice(0, n))) hold = n;
            }
          }
          appendVisible(chat, state, protocolBuffer.slice(0, protocolBuffer.length - hold));
          protocolBuffer = protocolBuffer.slice(protocolBuffer.length - hold);
          break;
        }
        if (found.at) appendVisible(chat, state, protocolBuffer.slice(0, found.at));
        protocolBuffer = protocolBuffer.slice(found.at + found.marker.length);
        if (found.marker === keepaliveMarker) continue;
        if (found.marker === doneMarker) {
          completed = true;
          continue;
        }
        let lineEnd = protocolBuffer.indexOf("\n");
        if (lineEnd === -1 && !flush) {
          protocolBuffer = errorMarker + protocolBuffer;
          break;
        }
        const raw = lineEnd === -1 ? protocolBuffer : protocolBuffer.slice(0, lineEnd);
        try { protocolError = JSON.parse(raw); }
        catch { protocolError = { kind: "server", code: 500, message: "تعذر قراءة تفاصيل الخطأ." }; }
        protocolBuffer = lineEnd === -1 ? "" : protocolBuffer.slice(lineEnd + 1);
      }
    };

    try {
      const payload = buildChatPayload(fullText(last), history, responseLanguageSelect?.value || "auto");
      const r = await fetch(API_URL + "/chat_stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: payload.body,
        signal: ctl.signal,
      });
      if (!r.ok || !r.body) {
        let detail = "";
        let requestId = r.headers.get("x-request-id") || "";
        try {
          const data = await r.json();
          detail = typeof data.detail === "string" ? data.detail : "";
          requestId = data.request_id || requestId;
        } catch { /* non-JSON server response */ }
        failed = true;
        if (r.status === 413) {
          state.full = detail || "حجم الرسالة أو سجل المحادثة أكبر من المسموح به. اختصر المحتوى ثم أعد المحاولة.";
        } else if (r.status === 422) {
          state.full = detail || "الرسالة أو سجل المحادثة طويل جدًا أو يحتوي على بيانات غير صحيحة. اختصر السؤال أو أرسل الصورة مرة أخرى.";
        } else if (r.status === 429) {
          state.full = detail || "طلبات كثيرة في وقت قصير. انتظر قليلًا ثم أعد المحاولة.";
        } else if (r.status === 503) {
          state.full = (detail || "خدمة المساعد غير متاحة حاليًا.") +
            " (HTTP 503). " + (requestId ? "رقم الطلب: " + requestId : "");
        } else if (r.status === 504 || r.status === 408) {
          state.full = "انتهت مهلة الرد (HTTP " + r.status + "). " + (requestId ? "رقم الطلب: " + requestId : "");
        } else {
          state.full = "خطأ من السيرفر (HTTP " + r.status + "). " +
            (requestId ? "رقم الطلب: " + requestId : "لم يصل رقم طلب.");
        }
        return;
      }

      const reader = r.body.getReader();
      const decoder = new TextDecoder();
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        parseProtocol(decoder.decode(value, { stream: true }));
      }
      parseProtocol(decoder.decode(), true);

      if (protocolError) {
        failed = true;
        incomplete = Boolean(state.full.trim());
        const kind = protocolError.kind;
        const code = protocolError.code || (kind === "timeout" ? 504 : 500);
        const requestId = protocolError.request_id || "";
        const prefix = kind === "timeout" ? "انتهت مهلة الرد" :
          kind === "empty" ? "وصل رد فارغ من الخدمة" : "حدث خطأ من السيرفر";
        state.full += (state.full ? "\n\n" : "") + prefix + " (HTTP " + code + "). " +
          (protocolError.message || "") + (requestId ? " رقم الطلب: " + requestId : "");
      } else if (!completed) {
        failed = true;
        incomplete = Boolean(state.full.trim());
        state.full += (state.full ? "\n\n" : "") +
          (incomplete ? "انقطع الاتصال أثناء الرد؛ الجزء الظاهر غير مكتمل." :
            "انقطع الاتصال قبل وصول الإجابة. تحقق من الإنترنت ثم أعد المحاولة.");
      } else if (!state.full.trim()) {
        failed = true;
        state.full = "وصل رد فارغ من الخدمة. أعد المحاولة.";
      }
    } catch (err) {
      if (err?.name === "AbortError" && state.abortedByUser) {
        stoppedByUser = true;
      } else {
        failed = true;
        incomplete = Boolean(state.full.trim());
        let message;
        if (err instanceof RangeError) {
          message = "الرسالة أو سجل المحادثة طويل جدًا. اختصر المحتوى ثم أعد المحاولة. ";
        } else if (err?.name === "AbortError") {
          message = "انتهت مهلة انتظار الرد. ";
        } else if (!navigator.onLine || err?.name === "TypeError") {
          message = "انقطع الاتصال بالإنترنت. ";
        } else {
          message = "انقطع الاتصال أثناء الرد. ";
        }
        state.full += (state.full ? "\n\n" : "") + message +
          (incomplete ? "الجزء الظاهر غير مكتمل." : "حاول الاتصال مرة أخرى ثم أعد المحاولة.");
      }
    } finally {
      clearTimeout(timeout);
      const finalText = stoppedByUser
        ? (state.full || "تم إيقاف الرد.")
        : state.full || "وصل رد فارغ من الخدمة. أعد المحاولة.";
      chat.msgs.push({
        role: "assistant",
        content: finalText,
        err: failed,
        incomplete,
      });
      live.delete(chat);
      saveAll();
      if (cur === chat) render({ preserveScroll: true });
      else renderList();
    }
  }

  async function reviewAnswer(chat, answerMessage) {
    const answerIndex = chat.msgs.indexOf(answerMessage);
    const questionIndex = chat.msgs.slice(0, answerIndex).map((m) => m.role).lastIndexOf("user");
    if (answerIndex < 0 || questionIndex < 0) return;
    const question = chat.msgs[questionIndex];
    const history = chat.msgs.slice(0, questionIndex)
      .filter((m) => !m.err).slice(-6)
      .map((m) => ({
        role: m.role,
        content: (m.role === "user" ? fullText(m) : m.content).slice(0, 1000),
      }));
    const reviewBody = {
      message: fullText(question),
      history,
      draft: answerMessage.content,
      response_language: responseLanguageSelect?.value || "auto",
    };
    const serializedReview = JSON.stringify(reviewBody);
    if (new TextEncoder().encode(serializedReview).byteLength > 120 * 1024) {
      showToast("حجم طلب المراجعة أكبر من المسموح. اختصر المحادثة ثم حاول مرة أخرى.");
      return;
    }
    try {
      const response = await fetch(API_URL + "/chat_review", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: serializedReview,
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        showToast(typeof data.detail === "string" ? data.detail : "تعذرت مراجعة الإجابة.");
        return;
      }
      answerMessage.content = String(data.answer || "").trim() || answerMessage.content;
      answerMessage.reviewed = true;
      saveAll();
      if (cur === chat) render({ preserveScroll: true });
      showToast("انتهت مراجعة الإجابة");
    } catch {
      showToast("تعذر الاتصال بالخادم لمراجعة الإجابة");
    }
  }

  function retryMessage(chat, failedMessage) {
    if (live.has(chat)) return;
    const index = chat.msgs.indexOf(failedMessage);
    if (index < 0) return;
    const hasQuestion = chat.msgs.slice(0, index).some((m) => m.role === "user");
    if (!hasQuestion) return;
    chat.msgs.splice(index);
    const state = { full: "", el: null, ctl: null, abortedByUser: false };
    live.set(chat, state);
    saveAll();
    if (cur === chat) render({ stickBottom: true });
    queue = queue.then(() => ask(chat, state));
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

    const state = { full: "", el: null, ctl: null, abortedByUser: false };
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
