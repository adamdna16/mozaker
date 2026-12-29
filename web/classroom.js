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

let liveSocket = null, liveStream = null, liveContext = null, liveProcessor = null, liveGain = null;
let livePlaying = [], livePlayAt = 0, liveActive = false;

function encodePcm16(floatData, inputRate, targetRate = 16000) {
  const ratio = inputRate / targetRate;
  const outLength = Math.floor(floatData.length / ratio);
  const buffer = new ArrayBuffer(outLength * 2);
  const view = new DataView(buffer);
  for (let i = 0; i < outLength; i++) {
    const position = i * ratio;
    const left = Math.floor(position);
    const fraction = position - left;
    const a = floatData[left] || 0;
    const b = floatData[Math.min(left + 1, floatData.length - 1)] || a;
    const sample = Math.max(-1, Math.min(1, a + (b - a) * fraction));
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
  livePlaying.forEach(source => { try { source.stop(); } catch {} });
  livePlaying = [];
  livePlayAt = liveContext ? liveContext.currentTime : 0;
}
function playLiveAudio(encoded) {
  if (!liveContext) return;
  const binary = atob(encoded);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  const samples = new Int16Array(bytes.buffer);
  if (!samples.length) return;
  const audio = liveContext.createBuffer(1, samples.length, 24000);
  const channel = audio.getChannelData(0);
  for (let i = 0; i < samples.length; i++) channel[i] = samples[i] / 32768;
  const source = liveContext.createBufferSource();
  source.buffer = audio;
  source.connect(liveContext.destination);
  const startAt = Math.max(liveContext.currentTime + 0.025, livePlayAt);
  source.start(startAt);
  livePlayAt = startAt + audio.duration;
  livePlaying.push(source);
  source.onended = () => { livePlaying = livePlaying.filter(item => item !== source); };
}
function appendTranscript(speaker, text) {
  const line = (speaker === "teacher" ? "المدرس: " : "أنت: ") + text;
  const box = $("transcript");
  box.textContent = (box.textContent && !box.textContent.includes("ستظهر تفريغات") ? box.textContent + "\\n" : "") + line;
  box.scrollTop = box.scrollHeight;
  if (speaker === "teacher") {
    lastAnswer = text;
    $("teacherAnswer").textContent = text;
  }
}
async function startLive() {
  if (liveActive) return;
  if (!navigator.mediaDevices?.getUserMedia) {
    status("roomStatus", "المتصفح يحتاج اتصال HTTPS أو localhost للسماح بالميكروفون.");
    return;
  }
  try {
    $("startLive").disabled = true;
    status("roomStatus", "بنطلب إذن الميكروفون...");
    liveStream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true }
    });
    liveContext = new (window.AudioContext || window.webkitAudioContext)({sampleRate: 16000});
    await liveContext.resume();
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    liveSocket = new WebSocket(`${scheme}://${location.host}/classroom/live/${room}?name=${encodeURIComponent(name)}&grade=${encodeURIComponent(grade)}`);
    liveSocket.onmessage = event => {
      const data = JSON.parse(event.data);
      if (data.type === "live_status") {
        liveActive = true;
        $("stopLive").disabled = false;
        status("roomStatus", "المدرس الصوتي متصل. اتكلم بشكل طبيعي، وتقدر تقاطع المدرس في أي وقت.");
        const sources = data.sources || [];
        $("liveSources").textContent = sources.length
          ? "مصادر الشرح: " + sources.map(x => x.title + "، ص " + x.page).join(" · ")
          : "الشرح الحالي عام؛ لا توجد صفحات كتاب مفهرسة لهذه المادة بعد.";
      } else if (data.type === "live_audio") {
        playLiveAudio(data.data);
      } else if (data.type === "live_board_action") {
        drawTeacherActions([data.action]);
      } else if (data.type === "live_transcript") {
        appendTranscript(data.speaker, data.text || "");
      } else if (data.type === "live_interrupted") {
        stopLivePlayback();
        status("roomStatus", "المدرس وقف كلامه عشان يسمعك.");
      } else if (data.type === "live_turn_complete") {
        $("teacherState").textContent = "المدرس خلص الجزء ده. اتكلم أو اسأل في أي وقت.";
      } else if (data.type === "live_error") {
        status("roomStatus", data.message || "حصل خطأ في المدرس الصوتي.");
      }
    };
    liveSocket.onerror = () => status("roomStatus", "اتصال المدرس الصوتي حصل فيه خطأ.");
    liveSocket.onclose = () => {
      if (liveActive) status("roomStatus", "جلسة المدرس الصوتي اتقفلت.");
      liveActive = false;
      $("startLive").disabled = false;
      $("stopLive").disabled = true;
      if (liveStream || liveContext) stopLive();
    };
    await new Promise((resolve, reject) => {
      liveSocket.addEventListener("open", resolve, {once:true});
      liveSocket.addEventListener("error", () => reject(new Error("تعذر فتح اتصال المدرس الصوتي.")), {once:true});
    });
    const source = liveContext.createMediaStreamSource(liveStream);
    liveProcessor = liveContext.createScriptProcessor(2048, 1, 1);
    liveGain = liveContext.createGain();
    liveGain.gain.value = 0;
    liveProcessor.onaudioprocess = event => {
      if (!liveActive || liveSocket?.readyState !== WebSocket.OPEN) return;
      const pcm = encodePcm16(event.inputBuffer.getChannelData(0), liveContext.sampleRate);
      if (pcm.byteLength) liveSocket.send(JSON.stringify({type:"audio", data:bytesToBase64(pcm)}));
    };
    source.connect(liveProcessor);
    liveProcessor.connect(liveGain);
    liveGain.connect(liveContext.destination);
    $("transcript").textContent = "";
    $("teacherState").textContent = "جلسة صوتية مباشرة مفتوحة.";
  } catch (error) {
    status("roomStatus", error.message || "تعذر بدء المدرس الصوتي.");
    await stopLive();
    $("startLive").disabled = false;
  }
}
async function stopLive() {
  liveActive = false;
  if (liveSocket?.readyState === WebSocket.OPEN) {
    try { liveSocket.send(JSON.stringify({type:"stop"})); } catch {}
    liveSocket.close();
  }
  liveSocket = null;
  if (liveProcessor) { liveProcessor.disconnect(); liveProcessor.onaudioprocess = null; liveProcessor = null; }
  if (liveGain) { liveGain.disconnect(); liveGain = null; }
  if (liveStream) { liveStream.getTracks().forEach(track => track.stop()); liveStream = null; }
  stopLivePlayback();
  if (liveContext) { await liveContext.close().catch(() => {}); liveContext = null; }
  $("startLive").disabled = false;
  $("stopLive").disabled = true;
  status("roomStatus", "تم إنهاء جلسة الصوت وإيقاف الميكروفون.");
}
$("startLive").onclick = startLive;
$("stopLive").onclick = stopLive;
window.addEventListener("beforeunload", () => {
  if (liveStream) liveStream.getTracks().forEach(track => track.stop());
  if (liveSocket) liveSocket.close();
});

async function askTeacher(question) {
  const clean = question.trim();
  if (!clean) return;
  if (liveActive && liveSocket?.readyState === WebSocket.OPEN) {
    liveSocket.send(JSON.stringify({type:"text", text:clean}));
    appendTranscript("student", clean);
    $("question").value = "";
    return;
  }
  $("teacherAnswer").textContent = "المدرس بيجهز الشرح...";
  $("teacherState").textContent = "جاري التفكير في سؤالك...";
  try {
    const data = await api("/classroom/teacher", {code:room, message:clean});
    lastAnswer = data.answer;
    $("teacherAnswer").textContent = lastAnswer;
    $("teacherState").textContent = "المدرس خلص الإجابة. تقدر تسأله سؤالًا جديدًا.";
    speakAnswer();
  } catch(error) {
    $("teacherAnswer").textContent = error.message;
    $("teacherState").textContent = "حصلت مشكلة. جرّب مرة تانية.";
  }
}
$("askForm").onsubmit = event => {
  event.preventDefault();
  const question = $("question").value.trim();
  if (question) {
    if (!(liveActive && liveSocket?.readyState === WebSocket.OPEN)) $("question").value = "";
    askTeacher(question);
  }
};
function speakAnswer() {
  if (!lastAnswer) return;
  if (!("speechSynthesis" in window)) {
    status("roomStatus", "المتصفح لا يدعم القراءة الصوتية.");
    return;
  }
  speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(lastAnswer);
  utterance.lang = "ar-EG";
  utterance.rate = 0.96;
  speechSynthesis.speak(utterance);
}
$("speak").onclick = speakAnswer;
$("stopTeacher").onclick = () => {
  if ("speechSynthesis" in window) speechSynthesis.cancel();
  stopLivePlayback();
  status("roomStatus", "تم إيقاف صوت المدرس.");
};
