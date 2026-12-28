function pickApi() {
    // لو الموقع بيتفتح من السيرفر نفسه، نستخدم نفس العنوان. ولو اتفتح كملف مباشرة، نستخدم العنوان المحلي.
    if (location.protocol === "http:" || location.protocol === "https:") return location.origin;
    return "http://127.0.0.1:8000";
}
const API_URL = pickApi();

const $ = s => document.querySelector(s);
const msgsEl = $("#msgs"), listEl = $("#list"), inp = $("#inp"), sendBtn = $("#send");
const dot = $("#dot"), st = $("#st"), side = $("#side"), scrim = $("#scrim"), pop = $("#pop");
const att = $("#att"), attImg = $("#attImg"), attName = $("#attName"), attSt = $("#attSt");
const fileEl = $("#file"), attachBtn = $("#attachBtn");
const jumpBottom = $("#jumpBottom");
let userPausedScroll = false;
function nearBottom() { return msgsEl.scrollHeight - msgsEl.scrollTop - msgsEl.clientHeight < 80; }
function updateJump() { if (jumpBottom) jumpBottom.classList.toggle("show", !nearBottom() && msgsEl.scrollHeight > msgsEl.clientHeight); }
function scrollToLatest() { msgsEl.scrollTop = msgsEl.scrollHeight; updateJump(); }
const NEW_TITLE = "محادثة جديدة";
const SUGG = ["اشرح لي درس النحو", "إنت مين؟", "اعمل لي جدول مذاكرة"];

const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* التخزين مش متاح */ } }
};

let chats = store.get("mz_chats", []);
let cur = null;
let attached = null;               // المرفق اللي لسه ماتبعتش
const live = new Map();            // المحادثات اللي مستنية رد
const imgs = new WeakMap();        // صور الجلسة دي (الصورة نفسها مش بتتحفظ)
let queue = Promise.resolve();     // الطلبات بتمشي واحد ورا التاني

function saveAll() {
    let n = 0;
    chats = chats.filter(c => c.pinned || ++n <= 50);
    store.set("mz_chats", chats);
}

function fullText(m) {
    return m.extra ? "نص من صورة مرفقة:\n" + m.extra + "\n\nسؤالي: " + m.content : m.content;
}

function bubble(cls, txt, img) {
    const d = document.createElement("div");
    d.className = "m " + cls;
    if (img) {
        const im = document.createElement("img");
        im.src = img;
        im.alt = "الصورة المرفقة";
        d.append(im);
    }
    d.append(document.createTextNode(txt));
    msgsEl.append(d);
    return d;
}

function hello() {
    const box = document.createElement("div");
    box.className = "hello";
    box.id = "hello";
    box.innerHTML = "<h2>أهلًا! أنا مُذاكِر</h2><p>اسألني عن أي درس، أو اختار سؤال من تحت.</p>";
    const chips = document.createElement("div");
    chips.className = "chips";
    SUGG.forEach(s => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "chip";
        b.textContent = s;
        b.addEventListener("click", () => send(s));
        chips.append(b);
    });
    box.append(chips);
    msgsEl.append(box);
}

function lock() {
    const wait = live.has(cur);
    sendBtn.disabled = wait;
    inp.placeholder = wait ? "استنى الرد..." : "اكتب سؤالك هنا";
}

function render() {
    msgsEl.replaceChildren();
    if (!cur.msgs.length) hello();
    cur.msgs.forEach(m => {
        const note = m.pic && !imgs.has(m) ? "📎 صورة مرفقة\n" : "";
        bubble(m.role === "user" ? "u" : "b", note + m.content, imgs.get(m));
    });
    const s = live.get(cur);
    if (s) s.el = bubble(s.text ? "b" : "b typing", s.text || "بيفكّر");
    renderList();
    lock();
}

function ordered() {
    return chats.filter(c => c.pinned).concat(chats.filter(c => !c.pinned));
}

/* قايمة الضغطة المطوّلة */
function closePop() { pop.hidden = true; pop.replaceChildren(); }

function openPop(c, row, x, y) {
    pop.replaceChildren();
    const add = (label, fn, cls) => {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = label;
        if (cls) b.className = cls;
        b.addEventListener("click", () => { closePop(); fn(); });
        pop.append(b);
    };
    add(c.pinned ? "إلغاء التثبيت" : "تثبيت", () => { c.pinned = !c.pinned; saveAll(); renderList(); });
    add("تغيير الاسم", () => startRename(c, row));
    add("مسح", () => { if (confirm("تمسح المحادثة دي؟")) removeChat(c); }, "danger");
    pop.hidden = false;
    const w = pop.offsetWidth, h = pop.offsetHeight;
    pop.style.left = Math.max(8, Math.min(x, innerWidth - w - 8)) + "px";
    pop.style.top = Math.max(8, Math.min(y, innerHeight - h - 8)) + "px";
    pop.querySelector("button").focus();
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
    let finished = false;
    const done = ok => {
        if (finished) return;
        finished = true;
        const v = box.value.trim();
        if (ok && v) { c.title = v; saveAll(); }
        renderList();
    };
    box.addEventListener("keydown", e => {
        if (e.key === "Enter") done(true);
        if (e.key === "Escape") done(false);
    });
    box.addEventListener("blur", () => done(true));
}

function renderList() {
    listEl.replaceChildren();
    if (!chats.length) {
        const p = document.createElement("p");
        p.className = "none";
        p.textContent = "مفيش محادثات محفوظة لسه.";
        listEl.append(p);
        return;
    }
    ordered().forEach(c => {
        const row = document.createElement("div");
        row.className = "item" + (c === cur ? " on" : "");
        const t = document.createElement("button");
        t.type = "button";
        t.className = "t";
        t.textContent = (c.pinned ? "📌 " : "") + (live.has(c) ? "⏳ " : "") + c.title;
        let timer = null, sx = 0, sy = 0, long = false;
        const cancel = () => { clearTimeout(timer); timer = null; };
        t.addEventListener("pointerdown", e => {
            if (e.button > 0) return;
            long = false;
            sx = e.clientX;
            sy = e.clientY;
            timer = setTimeout(() => { long = true; openPop(c, row, sx, sy); }, 500);
        });
        t.addEventListener("pointermove", e => {
            if (timer && Math.hypot(e.clientX - sx, e.clientY - sy) > 10) cancel();
        });
        ["pointerup", "pointerleave", "pointercancel"].forEach(ev => t.addEventListener(ev, cancel));
        t.addEventListener("click", e => {
            if (long) { e.preventDefault(); long = false; return; }
            openChat(c);
        });
        t.addEventListener("contextmenu", e => {
            e.preventDefault();
            if (pop.hidden) openPop(c, row, e.clientX, e.clientY);
        });
        row.append(t);
        listEl.append(row);
    });
}

function openSide() { side.classList.add("open"); scrim.classList.add("show"); }
function closeSide() { side.classList.remove("open"); scrim.classList.remove("show"); }

function openChat(c) { cur = c; render(); closeSide(); inp.focus(); }

function newChat() {
    if (cur && !cur.msgs.length) { closeSide(); inp.focus(); return; }
    cur = { id: Date.now(), title: NEW_TITLE, msgs: [] };
    render();
    closeSide();
    inp.focus();
}

function removeChat(c) {
    chats = chats.filter(k => k !== c);
    saveAll();
    if (cur === c) {
        cur = null;
        // ابدأ دائمًا بمحادثة جديدة عند فتح الصفحة، مع الاحتفاظ بالمحادثات السابقة في السجل.
newChat();
    } else {
        renderList();
    }
}

async function health() {
    try {
        const r = await fetch(API_URL + "/health");
        if (!r.ok) throw new Error(r.status);
        dot.classList.add("on");
        st.textContent = "أونلاين";
    } catch (e) {
        st.textContent = "السيرفر مش شغّال دلوقتي";
    }
}

function paint(chat, state) {
    if (cur === chat && state.el) {
        state.el.className = "m b streaming";
        state.el.textContent = state.text;
        updateJump();
    }
}

/* الرد بيظهر بالترتيب حرف حرف، حتى لو السيرفر بعته كله مرة واحدة */
const sleep = ms => new Promise(res => setTimeout(res, ms));
const MARK = /[\u064B-\u065F\u0670]/;   // علامات التشكيل ماتتقطعش عن حرفها

function startTyper(chat, state) {
    return setInterval(() => {
        if (state.text.length >= state.full.length) return;
        const backlog = state.full.length - state.text.length;
        const step = Math.min(8, Math.max(2, Math.ceil(backlog / 30)));
        let n = state.text.length + step;
        while (n < state.full.length && MARK.test(state.full[n])) n++;
        state.text = state.full.slice(0, n);
        paint(chat, state);
    }, 20);
}

async function ask(chat, state) {
    const last = chat.msgs[chat.msgs.length - 1];
    const history = chat.msgs.slice(0, -1).filter(m => !m.err).slice(-8)
        .map(m => ({ role: m.role, content: m.role === "user" ? fullText(m) : m.content }));
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), 600000);
    let failed = false;
    state.full = "";
    const typer = startTyper(chat, state);
    try {
        const r = await fetch(API_URL + "/chat_stream", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ message: fullText(last), history }),
            signal: ctl.signal
        });
        if (!r.ok || !r.body) throw new Error(r.status);
        const reader = r.body.getReader();
        const dec = new TextDecoder();
        for (; ;) {
            const { done, value } = await reader.read();
            if (done) break;
            state.full += dec.decode(value, { stream: true });
        }
        state.full += dec.decode(); // Flush any remaining UTF-8 bytes.
        if (!state.full.trim()) throw new Error("empty");
        const errorMarker = "\n\n[MOZAKER_ERROR]";
        const errorAt = state.full.indexOf(errorMarker);
        if (errorAt !== -1) {
            failed = true;
            state.full = (state.full.slice(0, errorAt) + state.full.slice(errorAt + errorMarker.length)).trim();
        }
    } catch (e) {
        failed = true;
    } finally {
        clearTimeout(t);
        while (!failed && state.text.length < state.full.length) await sleep(20);
        clearInterval(typer);
        if (failed) {
            chat.msgs.push({ role: "assistant", content: state.full || "حصل خطأ في الاتصال بالسيرفر. جرّب تاني بعد شوية.", err: true });
        } else {
            chat.msgs.push({ role: "assistant", content: state.full });
        }
        live.delete(chat);
        saveAll();
        if (cur === chat) render(); else renderList();
    }
}

function send(text, a) {
    text = (text || "").trim();
    const chat = cur;
    if (live.has(chat) || (!text && !a)) return;
    const m = { role: "user", content: text || "اشرحلي النص اللي في الصورة" };
    if (a) { m.pic = true; m.extra = a.text.slice(0, 3000); imgs.set(m, a.url); }
    chat.msgs.push(m);
    if (chat.title === NEW_TITLE) chat.title = m.content.slice(0, 32);
    if (!chats.includes(chat)) chats.unshift(chat);
    const state = { text: "", full: "", el: null };
    live.set(chat, state);
    saveAll();
    render();
    const lastUserBubble = msgsEl.querySelector(".m.u:last-of-type");
    if (lastUserBubble) msgsEl.scrollTop = Math.max(0, lastUserBubble.offsetTop - msgsEl.offsetTop - 8);
    userPausedScroll = true;
    updateJump();
    queue = queue.then(() => ask(chat, state));
}

/* المرفقات */
function clearAtt(revoke) {
    if (revoke && attached) URL.revokeObjectURL(attached.url);
    attached = null;
    att.hidden = true;
}

fileEl.addEventListener("change", async () => {
    const f = fileEl.files[0];
    fileEl.value = "";
    if (!f) return;
    clearAtt(true);
    const a = { url: URL.createObjectURL(f), text: "", busy: true };
    attached = a;
    attImg.src = a.url;
    attName.textContent = f.name;
    attSt.textContent = "بقرا الصورة...";
    att.hidden = false;
    try {
        const fd = new FormData();
        fd.append("file", f);
        const r = await fetch(API_URL + "/ocr", { method: "POST", body: fd });
        if (!r.ok) throw new Error(r.status);
        a.text = ((await r.json()).text || "").trim();
        attSt.textContent = a.text ? "جاهزة ✓" : "مالقيتش كلام واضح في الصورة";
    } catch (e) {
        attSt.textContent = "مقدرتش أقرا الصورة";
    } finally {
        a.busy = false;
    }
});
attachBtn.addEventListener("click", () => fileEl.click());
$("#attX").addEventListener("click", () => clearAtt(true));

$("#form").addEventListener("submit", e => {
    e.preventDefault();
    if (live.has(cur)) return;
    if (attached && attached.busy) { attSt.textContent = "استنى لحد ما أخلّص قراءة الصورة..."; return; }
    const a = attached && attached.text ? attached : null;
    const v = inp.value.trim();
    if (!v && !a) return;
    inp.value = "";
    inp.style.height = "auto";
    send(v, a);
    clearAtt(false);
});

/* Enter = إرسال، Shift+Enter = سطر جديد */
inp.addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        $("#form").requestSubmit();
    }
});
inp.addEventListener("input", () => {
    inp.style.height = "auto";
    inp.style.height = Math.min(inp.scrollHeight, 140) + "px";
});

$("#newBtn").addEventListener("click", newChat);
$("#menuBtn").addEventListener("click", openSide);
scrim.addEventListener("click", closeSide);
document.addEventListener("pointerdown", e => { if (!pop.hidden && !pop.contains(e.target)) closePop(); });
document.addEventListener("keydown", e => { if (e.key === "Escape") closePop(); });
listEl.addEventListener("scroll", closePop);
addEventListener("resize", closePop);
msgsEl.addEventListener("scroll", updateJump, { passive:true });
if (jumpBottom) jumpBottom.addEventListener("click", () => { scrollToLatest(); });
if (window.visualViewport) {
    const fitViewport = () => { document.documentElement.style.setProperty("--chat-vh", window.visualViewport.height + "px"); };
    window.visualViewport.addEventListener("resize", fitViewport);
    window.visualViewport.addEventListener("scroll", fitViewport);
    fitViewport();
}

// ابدأ بمحادثة جديدة عند فتح الصفحة، مع الاحتفاظ بالمحادثات السابقة في السجل.
newChat();
health();