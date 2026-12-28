function pickApi() {
    // لو الموقع بيتفتح من السيرفر نفسه، نستخدم نفس العنوان. ولو اتفتح كملف مباشرة، نستخدم العنوان المحلي.
    if (location.protocol === "http:" || location.protocol === "https:") return location.origin;
    return "http://127.0.0.1:8000";
}
const API_URL = pickApi();

const $ = s => document.querySelector(s);
const gradesEl = $("#grades"), subjectEl = $("#subject"), msg = $("#msg"), fill = $("#fill"), countEl = $("#count");
let catalog = [];
const LET = ["أ", "ب", "ج", "د"];
let questions = [], title = "";

async function loadGrades() {
    gradesEl.replaceChildren();
    const wait = document.createElement("span");
    wait.textContent = "بنحمّل الصفوف...";
    gradesEl.append(wait);
    try {
        const r = await fetch(API_URL + "/catalog");
        if (!r.ok) throw new Error(r.status);
        const data = await r.json();
        catalog = Array.isArray(data.grades) ? data.grades : [];
        if (!catalog.length) throw new Error("empty");
        gradesEl.replaceChildren();
        catalog.forEach((item, index) => {
            const label = document.createElement("label");
            label.className = "pill";
            const i = document.createElement("input");
            i.type = "radio";
            i.name = "grade";
            i.value = item.name;
            i.checked = index === 0;
            const s = document.createElement("span");
            s.textContent = item.name;
            label.append(i, s);
            gradesEl.append(label);
        });
        updateSubjects(catalog[0].name);
    } catch (e) {
        gradesEl.replaceChildren();
        const b = document.createElement("button");
        b.type = "button";
        b.className = "retry";
        b.textContent = "مقدرتش أحمّل الصفوف. دوس هنا وحاول تاني";
        b.addEventListener("click", loadGrades);
        gradesEl.append(b);
    }
}

function updateSubjects(gradeName) {
    const grade = catalog.find(item => item.name === gradeName);
    subjectEl.replaceChildren();
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = "اختر المادة";
    subjectEl.append(placeholder);
    (grade?.subjects || []).forEach(subject => {
        const option = document.createElement("option");
        option.value = subject;
        option.textContent = subject;
        subjectEl.append(option);
    });
    if (subjectEl.options.length > 1) subjectEl.selectedIndex = 1;
}

gradesEl.addEventListener("change", event => {
    if (event.target.name === "grade") updateSubjects(event.target.value);
});

/* عدد الأسئلة: أرقام بس، والحد الأقصى 20 */
const toAscii = s => s.replace(/[٠-٩]/g, d => "٠١٢٣٤٥٦٧٨٩".indexOf(d));
countEl.addEventListener("input", () => {
    let v = toAscii(countEl.value).replace(/\D/g, "").slice(0, 2);
    if (v && +v > 20) v = "20";
    countEl.value = v;
});

function render() {
    const has = questions.length > 0;
    $("#paper").hidden = !has;
    $("#acts").hidden = !has;
    if (!has) return;
    $("#ttl").textContent = "امتحان: " + title;
    $("#cnt").textContent = questions.length + " سؤال";
    const ol = $("#qs");
    ol.replaceChildren();
    const key = [];
    questions.forEach((q, i) => {
        const li = document.createElement("li");
        li.append(q.type === "tf" ? "ضع علامة (صح) أو (غلط): " + q.q : q.q);
        const ch = document.createElement("div");
        ch.className = "ch";
        q.choices.forEach((c, k) => {
            const s = document.createElement("span");
            s.textContent = q.type === "tf" ? "(   ) " + c : LET[k] + ") " + c;
            ch.append(s);
        });
        li.append(ch);
        ol.append(li);
        key.push((i + 1) + ") " + (q.type === "tf" ? q.choices[q.answer] : LET[q.answer]));
    });
    $("#keyList").textContent = key.join("   ·   ");
}

/* رسالة الخطأ من السيرفر: FastAPI بيرجّع {detail: "نص"} أو {detail: [ ... ]} في أخطاء التحقق */
async function apiError(r, fallback) {
    try {
        const j = await r.json();
        if (typeof j.detail === "string" && j.detail) return j.detail;
        if (Array.isArray(j.detail)) return "البيانات المدخلة غير صحيحة. راجع الصف وعدد الأسئلة.";
        if (typeof j.error === "string" && j.error) return j.error;
    } catch (e) { /* الرد مش JSON */ }
    return fallback;
}

async function poll(id) {
    let netFails = 0;
    for (; ;) {
        let j;
        try {
            const r = await fetch(API_URL + "/exam/" + encodeURIComponent(id));
            if (!r.ok) throw new Error(r.status);
            j = await r.json();
            netFails = 0;
        } catch (e) {
            // انقطاع مؤقت في الشبكة: نحاول كام مرة قبل ما نستسلم
            if (++netFails >= 5) throw new Error("انقطع الاتصال بالسيرفر. حاول تاني.");
            await new Promise(res => setTimeout(res, 3000));
            continue;
        }
        questions = j.questions || [];
        fill.style.width = (j.total ? Math.round(100 * j.done / j.total) : 0) + "%";
        render();
        if (j.status === "done") {
            msg.textContent = questions.length ? "الامتحان جاهز." : "مقدرتش أعمل أسئلة. جرّب موضوع تاني أو صف تاني.";
            return;
        }
        if (j.status === "partial") {
            // السيرفر خلّص لكن مقدرش يكمّل العدد المطلوب: نعرض اللي اتعمل بدل ما نستنى للأبد
            msg.textContent = "جهّزت " + questions.length + " من " + j.total + " سؤال بس. تقدر تستخدمهم أو تعيد المحاولة.";
            return;
        }
        if (j.status === "error" || j.status === "missing") throw new Error("مقدرتش أجهّز الامتحان. جرّب تاني أو غيّر الموضوع.");
        msg.textContent = "خلّصت " + j.done + " من " + j.total + "...";
        await new Promise(res => setTimeout(res, 3000));
    }
}

$("#f").addEventListener("submit", async e => {
    e.preventDefault();
    const picked = document.querySelector('input[name="grade"]:checked');
    const kind = document.querySelector('input[name="kind"]:checked').value;
    const topic = $("#topic").value.trim();
    const subject = subjectEl.value;
    const term = "العام الدراسي " + $("#term").value;
    const count = parseInt(countEl.value, 10);
    if (!picked) { msg.textContent = "اختار الصف الأول."; return; }
    if (!subject) { msg.textContent = "اختار المادة."; return; }
    if (!count || count < 1) { msg.textContent = "اكتب عدد الأسئلة (من 1 لـ 20)."; countEl.focus(); return; }

    $("#go").disabled = true;
    msg.textContent = "بنجهّز الامتحان... ممكن ياخد كام دقيقة.";
    questions = [];
    render();
    fill.style.width = "0";
    try {
        const r = await fetch(API_URL + "/exam/start", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ grade: picked.value, subject, term, topic, count: Math.min(count, 20), kind })
        });
        if (!r.ok) throw new Error(await apiError(r, "حصل خطأ في السيرفر. حاول تاني بعد شوية."));
        const d = await r.json();
        if (!d.id) throw new Error("رد السيرفر مش مفهوم. حاول تاني.");
        title = picked.value + " - " + subject + (topic ? " - " + topic : "");
        await poll(d.id);
    } catch (err) {
        msg.textContent = err.message || "حصل خطأ.";
    } finally {
        $("#go").disabled = false;
    }
});

$("#pdf").addEventListener("click", () => {
    $("#key").classList.toggle("hide", !$("#showKey").checked);
    window.print();
});

$("#gf").addEventListener("click", () => {
    const data = questions.map(q => ({ q: q.q, c: q.choices, a: q.answer }));
    const code = `function createExam() {
  const form = FormApp.create(${JSON.stringify("امتحان: " + title)});
  form.setIsQuiz(true);
  const data = ${JSON.stringify(data, null, 1)};
  data.forEach(function (d) {
    const item = form.addMultipleChoiceItem();
    item.setTitle(d.q).setPoints(1).setRequired(true);
    item.setChoices(d.c.map(function (t, i) { return item.createChoice(t, i === d.a); }));
  });
  Logger.log(form.getEditUrl());
  Logger.log(form.getPublishedUrl());
}`;
    $("#code").value = code;
    $("#gfbox").hidden = false;
    $("#gfbox").scrollIntoView({ behavior: "smooth" });
});

$("#copy").addEventListener("click", async () => {
    try {
        await navigator.clipboard.writeText($("#code").value);
        $("#copy").textContent = "اتنسخ ✓";
    } catch (e) {
        $("#code").select();
    }
});

loadGrades();
