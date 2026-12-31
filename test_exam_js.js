const fs = require("fs"), vm = require("vm");
const path = require("path");
const src = fs.readFileSync(path.join(__dirname, "web", "exam.js"), "utf8");
const htmlSrc = fs.readFileSync(path.join(__dirname, "web", "exam.html"), "utf8");
const cssSrc = fs.readFileSync(path.join(__dirname, "web", "exam.css"), "utf8");
const chatSrc = fs.readFileSync(path.join(__dirname, "web", "chat.js"), "utf8");
if (!htmlSrc.includes('<select id="kindSelect">') ||
    !["explain", "justify", "essay", "short", "all"].every((kind) => htmlSrc.includes('value="' + kind + '"'))) {
  throw new Error("exam page is missing written-question type controls");
}
if (chatSrc.includes("startTyper") ||
    !chatSrc.includes('API_URL + "/chat_review"') ||
    !chatSrc.includes("إعادة المحاولة") ||
    !chatSrc.includes("[MOZAKER_DONE]") ||
    !chatSrc.includes("[MOZAKER_ERROR]")) {
  throw new Error("chat frontend must render real stream chunks, optional review, and retry/error states");
}
if (!src.includes('const kind = $("#kindSelect")?.value || "mcq"') ||
    !src.includes('className = "written-answer"') ||
    !src.includes('className = "manual-review-note"') ||
    !src.includes('className = "written-review"') ||
    !src.includes('if (quizGraded)') ||
    src.includes("showKey") ||
    !cssSrc.includes(".written-answer") ||
    !chatSrc.includes('attachment.text.slice(0, 6000)') ||
    !chatSrc.includes('r.status === 422') ||
    !chatSrc.includes("الرسالة أو سجل المحادثة طويل جدًا")) {
  throw new Error("exam/chat frontend is missing grading review or OCR/422 handling");
}

function makeEnv(fetchImpl) {
  const els = {};
  const mk = () => ({ hidden:false, textContent:"", value:"", style:{}, disabled:false, checked:true, children:[],
    classList:{toggle(){}, add(){}, remove(){}}, append(...items){ this.children.push(...items); },
    replaceChildren(){ this.children = []; }, addEventListener(){}, setAttribute(){}, focus(){}, select(){}, scrollIntoView(){} });
  const document = {
    querySelector(s){ return els[s] || (els[s] = mk()); },
    createElement(){ return mk(); }
  };
  const ctx = { document, location:{protocol:"http:", origin:"http://t"}, fetch:fetchImpl,
    setTimeout:(f)=>setTimeout(f,0), console, JSON, Math, parseInt, Array, Object, Error, Promise, encodeURIComponent, window:{print(){}}, navigator:{} };
  vm.createContext(ctx);
  vm.runInContext(src + "\n;this.__poll=poll;this.__apiError=apiError;this.__get=()=>({q:questions});this.__renderQuiz=(items,graded)=>{questions=items;quizGraded=graded;render();};", ctx);
  return { ctx, els };
}
const resp = (status, body) => ({ ok: status < 400, status, json: async () => body });
let pass = 0, fail = 0;
const check = (n, c) => { c ? pass++ : fail++; console.log((c ? "PASS " : "FAIL ") + n); };
const buildChatPayload = require("./web/chat_payload.js");

const withTimeout = (p, ms) => Promise.race([p, new Promise((_, rej) => setTimeout(() => rej(new Error("TIMEOUT (infinite loop)")), ms))]);


  // Chat request size is measured as UTF-8 bytes for the entire serialized body.
  const byteEncoder = new TextEncoder();
  const arabicPayload = buildChatPayload("سؤال", [{ role:"user", content:"إجابة" }], "ar", 1024);
  check("chat payload counts Arabic UTF-8 bytes, not JavaScript characters",
    arabicPayload.bytes === byteEncoder.encode(arabicPayload.body).byteLength
    && arabicPayload.bytes > arabicPayload.body.length);
  const historyForLimit = [
    { role:"user", content:"قديم".repeat(80) },
    { role:"assistant", content:"أحدث".repeat(80) },
  ];
  const bounded = buildChatPayload("السؤال الحالي", historyForLimit, "ar", 750);
  const parsedBounded = JSON.parse(bounded.body);
  check("chat payload drops oldest history first until full JSON fits",
    bounded.bytes <= 750 && parsedBounded.history.length === 1
    && parsedBounded.history[0].content === historyForLimit[1].content);
  let oversizedMessageRejected = false;
  try { buildChatPayload("ع".repeat(500), [], "ar", 100); }
  catch (err) { oversizedMessageRejected = err instanceof RangeError; }
  check("chat payload rejects a message that alone exceeds byte limit", oversizedMessageRejected);
(async () => {
  // 1) partial terminates and shows questions
  let n = 0;
  let { ctx, els } = makeEnv(async () => { n++; return resp(200, { status: n < 2 ? "running" : "partial", questions: [{q:"a",choices:["1","2"],type:"mcq",answer:0}], done: 1, total: 3 }); });
  try { await withTimeout(ctx.__poll("abc"), 2000); check("poll stops on 'partial'", true);
        check("partial message mentions 1 of 3", /1.*3/.test(els["#msg"].textContent)); }
  catch (e) { check("poll stops on 'partial': " + e.message, false); }

  // 2) done
  ({ ctx, els } = makeEnv(async () => resp(200, { status: "done", questions: [{q:"a",choices:["1","2"],type:"mcq",answer:0}], done: 1, total: 1 })));
  await withTimeout(ctx.__poll("x"), 2000); check("poll stops on 'done'", els["#msg"].textContent.includes("جاهز"));

  // 3) error / missing throw
  for (const st of ["error", "missing"]) {
    ({ ctx } = makeEnv(async () => resp(200, { status: st, questions: [], done: 0, total: 0 })));
    try { await withTimeout(ctx.__poll("x"), 2000); check("poll throws on " + st, false); } catch (e) { check("poll throws on " + st, !/TIMEOUT/.test(e.message)); }
  }

  // 4) network failures: gives up after retries instead of hanging
  ({ ctx } = makeEnv(async () => { throw new Error("net"); }));
  try { await withTimeout(ctx.__poll("x"), 3000); check("poll gives up on repeated network failure", false); }
  catch (e) { check("poll gives up on repeated network failure", /انقطع/.test(e.message)); }

  // 5) transient failure then recovery
  let k = 0;
  ({ ctx } = makeEnv(async () => { if (++k < 3) throw new Error("net"); return resp(200, { status: "done", questions: [], done: 0, total: 0 }); }));
  try { await withTimeout(ctx.__poll("x"), 3000); check("poll recovers after transient failures", true); } catch (e) { check("poll recovers after transient failures: " + e.message, false); }

  // 6) apiError parsing
  ({ ctx } = makeEnv(async () => null));
  check("apiError string detail", await ctx.__apiError(resp(503, { detail: "السيرفر مشغول" }), "fb") === "السيرفر مشغول");
  check("apiError list detail (422)", /غير صحيحة/.test(await ctx.__apiError(resp(422, { detail: [{ loc: [] }] }), "fb")));
  check("apiError non-JSON falls back", await ctx.__apiError({ json: async () => { throw new Error("x"); } }, "fb") === "fb");

  // 7) written answer and rubric are revealed only after grading
  ({ ctx, els } = makeEnv(async () => resp(200, {})));
  const written = { type:"essay", q:"اشرح", answer:"الإجابة النموذجية", rubric:["العنصر الأول","العنصر الثاني"] };
  ctx.__renderQuiz([written], false);
  const beforeGrade = els["#qs"].children[0].children.some((node) => node.className === "written-review");
  ctx.__renderQuiz([written], true);
  const afterGrade = els["#qs"].children[0].children.find((node) => node.className === "written-review");
  check("written model answer stays hidden before grading", !beforeGrade);
  check("written model answer and rubric appear after grading",
    Boolean(afterGrade) && afterGrade.children.some((node) => node.textContent === "الإجابة النموذجية")
    && afterGrade.children.some((node) => node.children?.length === 2));

  console.log(`\n${pass}/${pass + fail} passed`);
  process.exit(fail ? 1 : 0);
})();
