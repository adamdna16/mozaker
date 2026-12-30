function pickApi() {
  if (location.protocol === "http:" || location.protocol === "https:") return location.origin;
  return "http://127.0.0.1:8000";
}
const API_URL = pickApi();

const $ = (s) => document.querySelector(s);
const gradeSelect = $("#gradeSelect");
const subjectSelect = $("#subjectSelect");
const termSelect = $("#termSelect");
const responseLanguageSelect = $("#responseLanguage");
let responseLanguageTouched = false;
const sourceNotice = $("#sourceNotice");
const msg = $("#msg");
const fill = $("#fill");
const countEl = $("#count");
const LET = ["أ", "ب", "ج", "د"];

let catalogGrades = [];
let questions = [];
let title = "";
let groundedFlag = false;
let userAnswers = {};
let quizGraded = false;

function updateSourceNotice() {
  if (!sourceNotice) return;
  const gName = gradeSelect?.value || "";
  const sName = subjectSelect?.value || "";
  const term = termSelect?.value || "";
  const entry = catalogGrades.find((g) => (typeof g === "object" ? g.name : g) === gName);
  const indexedTerms = entry?.indexed_terms?.[sName];
  const hasAnyIndexed = Array.isArray(entry?.indexed_subjects) && entry.indexed_subjects.includes(sName);
  const indexed = Array.isArray(indexedTerms)
    ? indexedTerms.includes(term)
    : hasAnyIndexed;
  if (indexed) {
    sourceNotice.textContent = "يوجد ملف منهج محلي مطابق للصف والمادة والترم — ستُبنى الأسئلة عليه.";
    sourceNotice.className = "source-note";
  } else if (hasAnyIndexed) {
    sourceNotice.textContent = "الملف المحلي لا يغطي الترم المختار — الأسئلة ستكون تدريبًا عامًا مناسبًا للمستوى، دون استخدام ملف ترم آخر.";
    sourceNotice.className = "source-note general";
  } else {
    sourceNotice.textContent = "لا يوجد كتاب مفهرس مطابق لهذه المادة والصف — الأسئلة ستكون تدريبًا عامًا مناسبًا للمستوى.";
    sourceNotice.className = "source-note general";
  }
}

function updateSubjects() {
  if (!subjectSelect) return;
  const gName = gradeSelect?.value || "";
  const entry = catalogGrades.find((g) => (typeof g === "object" ? g.name : g) === gName);
  const subjects = entry?.subjects || ["اللغة العربية"];
  subjectSelect.replaceChildren();
  const subjectLabels = {
    "الرياضيات": "الرياضيات / Mathematics",
    "العلوم": "العلوم / Science",
    "الفيزياء": "الفيزياء / Physics",
    "الكيمياء": "الكيمياء / Chemistry",
    "الأحياء": "الأحياء / Biology",
  };
  subjects.forEach((subj) => {
    const opt = document.createElement("option");
    opt.value = subj;
    opt.textContent = subjectLabels[subj] || subj;
    subjectSelect.append(opt);
  });
  if (responseLanguageSelect && !responseLanguageTouched) {
    responseLanguageSelect.value = ["الرياضيات", "العلوم"].includes(subjectSelect.value) ? "both" : "ar";
  }
  updateSourceNotice();
}

async function loadGrades() {
  if (!gradeSelect) return;
  gradeSelect.replaceChildren();
  const wait = document.createElement("option");
  wait.value = "";
  wait.textContent = "جارٍ تحميل الصفوف...";
  gradeSelect.append(wait);
  try {
    const r = await fetch(API_URL + "/catalog");
    if (!r.ok) throw new Error(String(r.status));
    const data = await r.json();
    const rawGrades = data.grades || [];
    catalogGrades = Array.isArray(rawGrades) ? rawGrades : Object.keys(rawGrades).map((name) => ({ name, subjects: ["اللغة العربية"] }));
    if (!catalogGrades.length) throw new Error("empty");
    gradeSelect.replaceChildren();
    catalogGrades.forEach((item) => {
      const name = typeof item === "string" ? item : item.name;
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = name;
      gradeSelect.append(opt);
    });
    updateSubjects();
  } catch {
    gradeSelect.replaceChildren();
    const errOpt = document.createElement("option");
    errOpt.value = "";
    errOpt.textContent = "تعذر تحميل الصفوف — أعد تحميل الصفحة";
    gradeSelect.append(errOpt);
  }
}

const toAscii = (s) => s.replace(/[٠-٩]/g, (d) => "٠١٢٣٤٥٦٧٨٩".indexOf(d));
if (countEl && countEl.addEventListener) {
  countEl.addEventListener("input", () => {
    let v = toAscii(countEl.value).replace(/\D/g, "").slice(0, 2);
    if (v && +v > 20) v = "20";
    countEl.value = v;
  });
}

function render() {
  const has = questions.length > 0;
  const paper = $("#paper");
  const acts = $("#acts");
  const emptyPreview = $("#emptyPreview");
  const scoreBanner = $("#scoreBanner");
  const badge = $("#paperSourceBadge");

  if (paper) paper.hidden = !has;
  if (acts) acts.hidden = !has;
  if (emptyPreview) emptyPreview.hidden = has;
  if (!has) return;

  $("#ttl").textContent = "امتحان: " + title;
  $("#cnt").textContent = questions.length + " سؤال";
  if (badge) {
    badge.textContent = (groundedFlag ? "مستند إلى ملف منهج محلي" : "تدريب عام مناسب للمستوى")
      + " · الإجابات خضعت لمراجعة آلية ثانية";
  }

  const ol = $("#qs");
  ol.replaceChildren();
  const key = [];
  let correctCount = 0;
  let objectiveCount = 0;
  let writtenCount = 0;

  questions.forEach((q, i) => {
    const li = document.createElement("li");
    const qDiv = document.createElement("div");
    qDiv.className = "q-text";
    const written = ["explain", "justify", "essay", "short"].includes(q.type);
    qDiv.textContent = q.type === "tf" ? "ضع علامة (صح) أو (غلط): " + q.q : q.q;
    li.append(qDiv);

    if (written) {
      writtenCount++;
      const answer = document.createElement("textarea");
      answer.className = "written-answer";
      answer.rows = q.type === "essay" ? 5 : 3;
      answer.placeholder = q.type === "essay" ? "اكتب إجابتك في عناصر واضحة..." : "اكتب إجابتك هنا...";
      answer.value = typeof userAnswers[i] === "string" ? userAnswers[i] : "";
      answer.setAttribute("aria-label", "إجابتك عن السؤال " + (i + 1));
      answer.addEventListener("input", () => { userAnswers[i] = answer.value; });
      li.append(answer);
      const label = document.createElement("p");
      label.className = "manual-review-note";
      label.textContent = quizGraded ? "هذا السؤال كتابي ويحتاج مراجعة يدوية." : "اكتب إجابتك، ثم اعرض نموذج الإجابة بعد الانتهاء.";
      li.append(label);
      const rubric = Array.isArray(q.rubric) ? q.rubric.filter(Boolean) : [];
      key.push((i + 1) + ") " + q.answer + (rubric.length ? " · عناصر التصحيح: " + rubric.join("؛ ") : ""));
      if (quizGraded) {
        const review = document.createElement("div");
        review.className = "written-review";
        const heading = document.createElement("strong");
        heading.textContent = "نموذج الإجابة";
        const modelAnswer = document.createElement("p");
        modelAnswer.className = "written-model-answer";
        modelAnswer.textContent = q.answer;
        review.append(heading, modelAnswer);
        if (rubric.length) {
          const rubricHeading = document.createElement("strong");
          rubricHeading.textContent = "عناصر التصحيح";
          const list = document.createElement("ul");
          rubric.forEach((item) => {
            const point = document.createElement("li");
            point.textContent = item;
            list.append(point);
          });
          review.append(rubricHeading, list);
        }
        li.append(review);
      }
      ol.append(li);
      return;
    }

    objectiveCount++;
    const ch = document.createElement("div");
    ch.className = "ch-grid";
    const picked = userAnswers[i];
    if (quizGraded && picked === q.answer) correctCount++;

    (Array.isArray(q.choices) ? q.choices : []).forEach((choiceText, k) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "choice-btn";
      if (!quizGraded && picked === k) btn.classList.add("picked");
      if (quizGraded) {
        if (k === q.answer) btn.classList.add("correct");
        else if (picked === k) btn.classList.add("wrong");
      }
      btn.textContent = q.type === "tf" ? (k === 0 ? "صح" : "غلط") : LET[k] + ") " + choiceText;
      btn.addEventListener("click", () => {
        if (quizGraded) return;
        userAnswers[i] = k;
        render();
      });
      ch.append(btn);
    });

    li.append(ch);
    ol.append(li);
    key.push((i + 1) + ") " + (q.type === "tf" ? q.choices[q.answer] : LET[q.answer]));
  });

  $("#keyList").textContent = key.join("\n\n");
  if (scoreBanner) {
    if (quizGraded) {
      const pct = objectiveCount ? Math.round((correctCount / objectiveCount) * 100) : 0;
      scoreBanner.textContent = objectiveCount
        ? "نتيجتك في الأسئلة الموضوعية: " + correctCount + " من " + objectiveCount + " (" + pct + "%)." + (writtenCount ? " الأسئلة الكتابية (" + writtenCount + ") تحتاج مراجعة يدوية." : "")
        : "الامتحان كتابي بالكامل؛ راجع إجاباتك باستخدام نموذج الإجابة وعناصر التصحيح.";
      scoreBanner.hidden = false;
    } else {
      scoreBanner.hidden = true;
    }
  }
}

async function apiError(r, fallback) {
  try {
    const j = await r.json();
    if (typeof j.detail === "string" && j.detail) return j.detail;
    if (Array.isArray(j.detail)) return "البيانات المدخلة غير صحيحة. راجع الصف والمادة وعدد الأسئلة.";
    if (typeof j.error === "string" && j.error) return j.error;
  } catch {
    // Non-JSON
  }
  return fallback;
}

async function poll(id) {
  let netFails = 0;
  for (;;) {
    let j;
    try {
      const r = await fetch(API_URL + "/exam/" + encodeURIComponent(id));
      if (!r.ok) throw new Error(String(r.status));
      j = await r.json();
      netFails = 0;
    } catch {
      if (++netFails >= 5) throw new Error("انقطع الاتصال بالسيرفر. حاول تاني.");
      await new Promise((res) => setTimeout(res, 3000));
      continue;
    }
    questions = j.questions || [];
    if (typeof j.grounded === "boolean") groundedFlag = j.grounded;
    fill.style.width = (j.total ? Math.round((100 * j.done) / j.total) : 0) + "%";
    render();
    if (j.status === "done") {
      msg.textContent = questions.length
        ? "الامتحان جاهز! تقدر تحله مباشرةً أو تطبعه."
        : "مقدرتش أعمل أسئلة. جرّب موضوع تاني.";
      return;
    }
    if (j.status === "partial") {
      msg.textContent = "جهّزت " + questions.length + " من " + j.total + " سؤال بس. تقدر تستخدمهم أو تعيد المحاولة.";
      return;
    }
    if (j.status === "error" || j.status === "missing") {
      throw new Error("مقدرتش أجهّز الامتحان. جرّب تاني أو غيّر الموضوع.");
    }
    msg.textContent = "خلّصت " + j.done + " من " + j.total + "...";
    await new Promise((res) => setTimeout(res, 3000));
  }
}

gradeSelect?.addEventListener("change", updateSubjects);
subjectSelect?.addEventListener("change", () => {
  if (responseLanguageSelect && !responseLanguageTouched) {
    responseLanguageSelect.value = ["الرياضيات", "العلوم"].includes(subjectSelect.value) ? "both" : "ar";
  }
  updateSourceNotice();
});
termSelect?.addEventListener("change", updateSourceNotice);
responseLanguageSelect?.addEventListener("change", () => {
  responseLanguageTouched = true;
});

$("#f")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const grade = gradeSelect?.value || "";
  const subject = subjectSelect?.value || "اللغة العربية";
  const term = termSelect?.value || "الترم الأول";
  const kind = $("#kindSelect")?.value || "mcq";
  const topic = ($("#topic")?.value || "").trim();
  const count = parseInt(countEl?.value || "0", 10);

  if (!grade) {
    msg.textContent = "اختار الصف الدراسي الأول.";
    return;
  }
  if (!count || count < 1) {
    msg.textContent = "اكتب عدد الأسئلة (من 1 لـ 20).";
    countEl?.focus();
    return;
  }

  $("#go").disabled = true;
  msg.textContent = "جارٍ تجهيز الامتحان...";
  questions = [];
  userAnswers = {};
  quizGraded = false;
  if ($("#gfbox")) $("#gfbox").hidden = true;
  render();
  fill.style.width = "0";

  try {
    const r = await fetch(API_URL + "/exam/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        grade, subject, term, topic, count: Math.min(count, 20), kind,
        response_language: responseLanguageSelect?.value || "ar",
      }),
    });
    if (!r.ok) throw new Error(await apiError(r, "حصل خطأ في السيرفر. حاول تاني بعد شوية."));
    const d = await r.json();
    if (!d.id) throw new Error("رد السيرفر غير مفهوم. حاول تاني.");
    groundedFlag = Boolean(d.grounded);
    title = `${subject} — ${grade} (${term})${topic ? " - " + topic : ""}`;
    await poll(d.id);
  } catch (err) {
    msg.textContent = err.message || "حصل خطأ.";
  } finally {
    $("#go").disabled = false;
  }
});

$("#gradeBtn")?.addEventListener("click", () => {
  if (!questions.length) return;
  quizGraded = true;
  render();
});

$("#resetQuizBtn")?.addEventListener("click", () => {
  userAnswers = {};
  quizGraded = false;
  render();
});

$("#pdf")?.addEventListener("click", () => {
  const key = $("#key");
  key?.classList.remove("hide");
  window.print();
  window.setTimeout(() => key?.classList.add("hide"), 1000);
});

$("#gf")?.addEventListener("click", () => {
  const data = questions.filter((q) => ["mcq", "tf"].includes(q.type) && Array.isArray(q.choices)).map((q) => ({ q: q.q, c: q.choices, a: q.answer }));
  if (!data.length) {
    $("#msg").textContent = "تصدير Google Form متاح حاليًا لأسئلة الاختيار والصح والغلط فقط؛ الأسئلة الكتابية تُراجع يدويًا.";
    return;
  }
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

$("#copy")?.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText($("#code").value);
    $("#copy").textContent = "اتنسخ";
  } catch {
    $("#code").select();
  }
});

loadGrades();
