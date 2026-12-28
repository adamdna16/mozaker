const $ = id => document.getElementById(id);
let room = null, grade = null, name = null, ws = null, lastAnswer = "";
let recognition = null, listening = false, finishing = false, recognizedText = "";
const canvas = $("board");
let ctx = canvas.getContext("2d"), drawing = false, lastPoint = null;
let catalog = [];
async function loadClassroomCatalog() {
  try {
    const response = await fetch("/catalog");
    if (!response.ok) throw new Error("catalog");
    const data = await response.json();
    catalog = data.grades || [];
    $("grade").replaceChildren(new Option("اختار الصف الدراسي", ""));
    catalog.forEach(item => $("grade").add(new Option(item.name, item.name)));
    updateClassroomSubjects();
  } catch {
    status("entryStatus", "تعذر تحميل الصفوف والمواد. حدّث الصفحة وحاول مجددًا.");
  }
}
function updateClassroomSubjects() {
  const item = catalog.find(x => x.name === $("grade").value);
  $("subject").replaceChildren();
  (item?.subjects || ["اللغة العربية"]).forEach(subject => $("subject").add(new Option(subject, subject)));
}
$("grade").addEventListener("change", updateClassroomSubjects);
loadClassroomCatalog();
function status(id, message) { $(id).textContent = message; }
async function api(path, data) {
  const response = await fetch(path, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)});
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail || "حدث خطأ");
  return result;
}
function profile() {
  name=$("name").value.trim(); grade=$("grade").value;
  const subject=$("subject").value, term=$("term").value;
  if (!name || !grade || !subject) throw new Error("اكتب اسم العرض واختار الصف والمادة.");
  return {name, grade, subject, term};
}
async function enter(code) {
  room=code; $("roomCode").textContent=code; $("roomGrade").textContent=grade;
  $("roomSubject").textContent="المادة: "+$("subject").value+" · "+$("term").value;
  $("entry").hidden=true; $("classroom").hidden=false; fitCanvas(); connect();
}
$("create").onclick=async()=>{try{const d=await api("/classroom/create",profile());await enter(d.code);}catch(e){status("entryStatus",e.message);}};
$("join").onclick=async()=>{try{const p=profile();const d=await api("/classroom/join",{...p,code:$("code").value.trim().toUpperCase()});await enter(d.code);}catch(e){status("entryStatus",e.message);}};
function connect() {
  const scheme=location.protocol==="https:"?"wss":"ws";
  ws=new WebSocket(`${scheme}://${location.host}/classroom/ws/${room}?name=${encodeURIComponent(name)}&grade=${encodeURIComponent(grade)}`);
  ws.onopen=()=>status("roomStatus","الحصة الخاصة متصلة.");
  ws.onclose=()=>status("roomStatus","انقطع الاتصال. حدّث الصفحة وحاول الدخول مجددًا.");
  ws.onmessage=e=>{
    const d=JSON.parse(e.data);
    if(d.type==="system") status("roomStatus",d.text);
    if(d.type==="draw") drawRemote(d);
    if(d.type==="clear") clearLocal();
    if(d.type==="teacher") {
      $("teacherAnswer").textContent=d.answer;
      drawTeacherActions(Array.isArray(d.actions) ? d.actions : []);
    }
  };
}
function fitCanvas() {
  const rect=canvas.getBoundingClientRect(), dpr=window.devicePixelRatio||1;
  const old=document.createElement("canvas"); old.width=canvas.width; old.height=canvas.height;
  if(old.width&&old.height) old.getContext("2d").drawImage(canvas,0,0);
  canvas.width=Math.round(rect.width*dpr); canvas.height=Math.round(rect.height*dpr);
  ctx=canvas.getContext("2d"); ctx.setTransform(dpr,0,0,dpr,0,0); ctx.lineCap="round"; ctx.lineJoin="round";
  if(old.width&&old.height) ctx.drawImage(old,0,0,old.width,old.height,0,0,rect.width,rect.height);
}
function point(e) { const r=canvas.getBoundingClientRect(); return {x:(e.clientX-r.left)/r.width,y:(e.clientY-r.top)/r.height}; }
function line(a,b,color,width) {
  ctx.strokeStyle=color; ctx.lineWidth=width; ctx.beginPath();
  ctx.moveTo(a.x*canvas.clientWidth,a.y*canvas.clientHeight);
  ctx.lineTo(b.x*canvas.clientWidth,b.y*canvas.clientHeight); ctx.stroke();
}
function drawRemote(d) { if(Array.isArray(d.points)&&d.points.length===2) line(d.points[0],d.points[1],d.color,d.width); }
function drawTeacherActions(actions) {
  const w=canvas.clientWidth, h=canvas.clientHeight;
  ctx.save();
  ctx.strokeStyle="#244a9b"; ctx.fillStyle="#244a9b"; ctx.lineWidth=3;
  ctx.font="bold 20px Tajawal, sans-serif"; ctx.textAlign="right"; ctx.textBaseline="middle";
  for (const a of actions.slice(0,20)) {
    const n=k=>Number.isFinite(Number(a[k]))?Math.max(0,Math.min(1,Number(a[k]))):0;
    if(a.type==="text" && typeof a.text==="string") {
      ctx.fillText(a.text.slice(0,120),n("x")*w,n("y")*h,Math.max(20,w*.8));
    } else if(a.type==="line") {
      ctx.beginPath();ctx.moveTo(n("x1")*w,n("y1")*h);ctx.lineTo(n("x2")*w,n("y2")*h);ctx.stroke();
    } else if(a.type==="circle") {
      ctx.beginPath();ctx.arc(n("x")*w,n("y")*h,n("r")*Math.min(w,h),0,Math.PI*2);ctx.stroke();
    } else if(a.type==="rect") {
      ctx.strokeRect(n("x")*w,n("y")*h,n("w")*w,n("h")*h);
    }
  }
  ctx.restore();
}
canvas.onpointerdown=e=>{drawing=true;lastPoint=point(e);canvas.setPointerCapture(e.pointerId);};
canvas.onpointermove=e=>{if(!drawing)return;const next=point(e),color=$("penColor").value;line(lastPoint,next,color,3);if(ws?.readyState===1)ws.send(JSON.stringify({type:"draw",points:[lastPoint,next],color,width:3}));lastPoint=next;};
canvas.onpointerup=canvas.onpointercancel=()=>{drawing=false;lastPoint=null;};
function clearLocal(){ctx.clearRect(0,0,canvas.clientWidth,canvas.clientHeight);ctx.fillStyle="#fffdf5";ctx.fillRect(0,0,canvas.clientWidth,canvas.clientHeight);}
$("clearBoard").onclick=()=>{clearLocal();if(ws?.readyState===1)ws.send(JSON.stringify({type:"clear"}));};
$("copyCode").onclick=async()=>{try{await navigator.clipboard.writeText(room);status("roomStatus","تم نسخ كود الحصة.");}catch{status("roomStatus","كود الحصة: "+room);}};
window.addEventListener("resize",()=>{if(!$("classroom").hidden)fitCanvas();});

async function askTeacher(question) {
  const clean=question.trim(); if(!clean)return;
  $("teacherAnswer").textContent="المدرس بيجهز الشرح...";
  $("teacherState").textContent="جاري التفكير في سؤالك...";
  try {
    const data=await api("/classroom/teacher",{code:room,message:clean});
    lastAnswer=data.answer; $("teacherAnswer").textContent=lastAnswer;
    $("teacherState").textContent="المدرس خلص الإجابة. تقدر تسأله سؤالًا جديدًا.";
    speakAnswer();
  } catch(error) {
    $("teacherAnswer").textContent=error.message;
    $("teacherState").textContent="حصلت مشكلة. جرّب مرة تانية.";
  }
}
$("askForm").onsubmit=e=>{e.preventDefault();const q=$("question").value.trim();if(q){$("question").value="";askTeacher(q);}};
function speakAnswer() {
  if(!lastAnswer)return;
  if(!("speechSynthesis" in window)){status("roomStatus","المتصفح لا يدعم القراءة الصوتية.");return;}
  speechSynthesis.cancel(); const utterance=new SpeechSynthesisUtterance(lastAnswer);
  utterance.lang="ar-EG"; utterance.rate=0.96; speechSynthesis.speak(utterance);
}
$("speak").onclick=speakAnswer;
$("stopTeacher").onclick=()=>{if("speechSynthesis"in window)speechSynthesis.cancel();status("roomStatus","تم إيقاف صوت المدرس.");};

function setupRecognition() {
  const SpeechRecognition=window.SpeechRecognition||window.webkitSpeechRecognition;
  if(!SpeechRecognition) throw new Error("التسجيل الصوتي غير مدعوم في المتصفح ده. جرّب Chrome أو اكتب سؤالك.");
  recognition=new SpeechRecognition(); recognition.lang="ar-EG"; recognition.continuous=true; recognition.interimResults=true;
  recognition.onresult=event=>{
    let interim="";
    for(let i=event.resultIndex;i<event.results.length;i++){
      const text=event.results[i][0].transcript;
      if(event.results[i].isFinal) recognizedText+=text+" ";
      else interim+=text;
    }
    $("transcript").textContent=(recognizedText+" "+interim).trim()||"جاري الاستماع...";
  };
  recognition.onerror=event=>{status("roomStatus","مشكلة في التعرف على الصوت: "+event.error);};
  recognition.onend=()=>{
    listening=false; $("startVoice").disabled=false; $("finishVoice").disabled=true;
    if(finishing){finishing=false;const question=recognizedText.trim();recognizedText="";if(question)askTeacher(question);else status("roomStatus","ما التقطتش كلام واضح. جرّب تاني أو اكتب سؤالك.");}
    else $("teacherState").textContent="التسجيل متوقف.";
  };
}
$("startVoice").onclick=()=>{
  try{
    if(listening)return;
    if(!recognition)setupRecognition();
    if("speechSynthesis"in window)speechSynthesis.cancel();
    recognizedText=""; finishing=false; $("transcript").textContent="أنا بسمعك دلوقتي...";
    recognition.start(); listening=true; $("startVoice").disabled=true; $("finishVoice").disabled=false;
    $("teacherState").textContent="بتكلم دلوقتي... اضغط انتهيت لما تخلص.";
  }catch(error){status("roomStatus",error.message);}
};
$("finishVoice").onclick=()=>{
  if(!listening||!recognition)return;
  finishing=true; $("teacherState").textContent="بجهز سؤالك للمدرس...";
  recognition.stop();
};
