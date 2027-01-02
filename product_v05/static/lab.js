"use strict";
const $ = id => document.getElementById(id);
const names = {A:"대상 시연만", B:"일반 정규화", C:"Translator", D:"+ Abstractor", E:"+ Transfer"};
const labels = {adaptive:"v0.7 본시험 · 결과", expanded:"v0.6 확장 · 결과", reference:"v0.6 초기 · 결과"};
const verdict = {INCONCLUSIVE:"판단 보류", NOT_SUPPORTED:"미지지", SUPPORTED_IN_SIMULATION:"모의실험 지지"};
const pct = n => n == null ? "—" : `${+(n*100).toFixed(2)}%`;
const seconds = n => n == null ? "—" : `${+n.toFixed(3)}초`;
const text = (id, s) => { $(id).textContent = s; };
let report, demo, revision=0, demoRequest=0, watched=null, imported=[];
function error(e) {
  $("error").hidden=false;
  text("error",e.message);
}
async function request(url, options) {
  const response=await fetch(url,options);
  const value=await response.json();
  if (!response.ok) throw Error(value.error||"결과를 가져오지 못했습니다.");
  return value;
}
function options(id, values, format = String) {
  $(id).replaceChildren(...values.map(v=>new Option(format(v), v)));
}
function row(id, cells, head=false) {
  const tr=document.createElement("tr");
  for (const value of cells) {
    const td=document.createElement(head?"th":"td");
    td.textContent=value??"—";
    tr.append(td);
  }
  $(id).append(tr);
  return tr;
}
function saving(comparison) {
  const values=report.summary.results.map(r=>r.savings_vs[comparison].percent);
  if (values.some(v=>v==null)) return "산출 불가";
  const low=Math.min(...values), high=Math.max(...values);
  return (low===high?"":`${+low.toFixed(2)}–`)+`${+high.toFixed(2)}%`;
}
function comparison() {
  const s=report.summary, selected=s.results.find(r=>String(r.seed)===$("seed").value);
  const test=report.curves.filter(c=>c.seed===$("seed").value && c.split==="test");
  for (const id of ["arms","budgets","curve"]) $(id).replaceChildren();
  row("budgets",["조건",...s.budgets.map(n=>n+"회")],true);
  for (const [a,v] of Object.entries(selected.arms)) {
    const range=v.test_wilson95?.map(pct).join(" – ");
    row("arms", [a+" · "+names[a], v.budget==null?"—":v.budget+"회",
      v.minutes==null?"—":seconds(v.minutes*60),pct(v.test_rate),range,v.test_violations,
      v.status==="CONFIRMED"?"통과":v.status==="VALIDATION_NOT_REACHED"?"검증 미달":"시험 미달"]);
    const points=s.budgets.map(b=>test.find(r=>r.arm===a && Number(r.budget)===b));
    const tr=row("curve",[a,...points.map(p=>pct(+p.rate)+(Number(p.violations)?` · 위반 ${p.violations}`:""))]);
    points.forEach((p,i)=>{
      const element=tr.children[i+1];
      element.classList.toggle("selected",v.budget===+p.budget);
      element.classList.toggle("warning",+p.violations>0);
      element.title=`성공 ${p.successes}/${p.n} · ${p.failures||"실패 없음"}`;
    });
  }
  const count=test.reduce((total,p)=>total+Number(p.violations),0);
  const all=s.evaluation?.test;
  text("safety",`색 테두리: 검증에서 선택한 횟수. 이 시드의 전체 시험 위반 ${count}건. `+
    (all?`모든 시드·예산의 시험 결과 ${all.trials.toLocaleString()}건 중 낙하 ${all.drops}건, 충돌 ${all.collisions}건. 동일 명령 재사용 ${all.reused_rollouts}건 포함.`:""));
}
function draw() {
  if (!demo) return;
  const canvas=$("trace"), dpr=window.devicePixelRatio||1, width=canvas.clientWidth, height=canvas.clientHeight;
  const ctx=canvas.getContext("2d"), samples=demo.common;
  canvas.width=width*dpr; canvas.height=height*dpr; ctx.scale(dpr,dpr);
  const x=i=>43+(width-60)*samples[i].time/samples.at(-1).time;
  const y=z=>height-22-(height-46)*z/0.15;
  if (demo.carry) {
    const a=x(demo.carry.first);
    ctx.fillStyle="#d0e3d7";ctx.fillRect(a,10,x(demo.carry.last)-a,height-32);
  }
  ctx.font="11px system-ui";ctx.fillStyle="#535d60";ctx.lineWidth=1;
  for (const n of [0,50,100,150]) {
    ctx.fillText(n+"㎜",3,y(n/1000)+4);
    ctx.strokeStyle="#d9dcd6";ctx.beginPath();ctx.moveTo(43,y(n/1000));ctx.lineTo(width-17,y(n/1000));ctx.stroke();
  }
  for (const [k,color] of [["tool_xyz","#76563e"],["object_xyz","#237878"]]) {
    ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=2;
    let prior=null;
    samples.forEach((s,i)=>{
      if (!s[k]) {prior=null;return;}
      if (prior==null||s.time-prior>0.060000001) ctx.moveTo(x(i),y(s[k][2]));
      else ctx.lineTo(x(i),y(s[k][2]));
      prior=s.time;
    });
    ctx.stroke();
  }
  const cursor=x(+$("sample").value);
  ctx.strokeStyle="#333";ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(cursor,10);ctx.lineTo(cursor,height-22);ctx.stroke();
  ctx.fillText("0 s",43,height-5);ctx.fillText(samples.at(-1).time.toFixed(2)+" s",width-55,height-5);
}
function sample() {
  if (!demo) return;
  const i=+$("sample").value, a=demo.samples[i], b=demo.common[i], ppp=demo.split==="source";
  const vec=v=>v?.map(x=>+x.toFixed(5)).join(" / ")??"미관측";
  const tactile=v=>v==null?"미관측":v?"접촉":"비접촉";
  text("point",`${i} / ${demo.samples.length-1}`);
  $("translation").replaceChildren();
  row("translation",["시각",a.time+(ppp?" ms":" s"),b.time.toFixed(3)+" s"]);
  for(const [key,name] of [["object_xyz","물체 XYZ"],["tool_xyz","도구 XYZ"]])
    row("translation",[name,vec(a[key])+(ppp?" mm":" cm"),vec(b[key])+" m"]);
  row("translation",["좌 / 우 모의 접촉",`${a.left} / ${a.right}`,`${tactile(b.left)} / ${tactile(b.right)}`]);
  draw();
}
async function showDemo() {
  const serial=++demoRequest;
  const query=new URLSearchParams({id:$("runs").value,example:$("example").value});
  const value=await request("/api/lab/example?"+query);
  if (serial!==demoRequest) return;
  demo=value;
  const c=demo.carry, t=demo.decision, o=demo.outcome;
  text("mapping",`${demo.mapping} → table.m.s.v1 · ${demo.split==="source"?"원천 · XYZ / mm / ms":"대상 · Y, −X, Z / cm / s"} · 50 Hz`);
  $("sample").max=demo.samples.length-1;$("sample").value=c?Math.floor((c.first+c.last)/2):0;
  text("event",c?`양쪽 접촉과 도구 근접이 이어진 표본 ${c.first}–${c.last} · ${seconds(c.end_s-c.start_s)}. 수평 순변위 ${(Math.hypot(...c.delta_m)*1000).toFixed(1)} mm, 상승 ${(c.rise_m*1000).toFixed(1)} mm.`:"운반을 뒷받침할 연속 관측이 없습니다.");
  text("transfer",!t?"대상 시연입니다. 원천 시연을 선택하면 재구성 결과를 확인할 수 있습니다.":t.command?
    `RPP 모의실험 가능 · 목표 높이 변화 ${(t.command.lift*1000).toFixed(1)} mm, 이동 ${seconds(t.command.travel)}. 정격 하중·그리퍼 폭·도달 거리 검사 통과.`:`적용 보류 · ${t.reason}`);
  text("evidence",`${demo.id} · ${o.success?"시연 성공":o.reason} · 실행 ${seconds(o.duration_s)} · 원본 행 SHA-256 ${demo.sha256}`);
  sample();
}
async function load() {
  const serial=++revision, id=$("runs").value;
  ++demoRequest; demo=null;
  $("data").hidden=true;$("study").hidden=true;$("error").hidden=true;$("report").removeAttribute("href");
  text("task","저장된 장면별 원장에서 판정을 다시 계산해 확인하는 중입니다.");
  const data=await request("/api/lab/report?id="+encodeURIComponent(id));
  if(serial!==revision)return;
  const isStudy=data.kind==="study";
  text("edition",isStudy?"V0.7":"V0.6");
  text("task",isStudy?"6축 로봇의 기록을 7축 로봇으로 · 기둥을 피해 품목 8개 옮기기 · MuJoCo":"직교형 PPP에서 회전형 RPP로 · 원통 집어 옮기기 · MuJoCo");
  if(isStudy) return showStudy(data,id);
  report=data;
  const s=data.summary,r=data.runtime,c=s.criteria;
  text("verdict",verdict[s.status]||s.status);
  text("source",labels[id]||(imported.includes(id)?"가져온 보고서":"이 컴퓨터에서 실행한 결과"));
  text("size",`${s.seeds.length} × ${s.splits.test[1]}`);
  text("savingA",saving("A"));text("savingB",saving("B"));
  text("why",s.results.some(x=>x.savings_vs.B.reason==="ZERO_BASELINE_TIME")?"일반 정규화 시연 시간이 0초인 시드 포함":"신규 대상 시연 시간 기준");
  text("criteria",`성공률 ${pct(c.min_rate)} 이상 · 낙하와 충돌 합계 ${c.max_violations}건 이하 · 시연 시간 절감 목표 ${c.min_savings_percent}% 이상`);
  text("timing",`전체 ${seconds(r.elapsed_s)} · 학습 ${seconds(r.fit_s)} · 검증 ${seconds(r.validation_s)} · 시험 ${seconds(r.test_s)} · CPU 누적 ${seconds(r.cpu_s)}`);
  text("cost",`MuJoCo ${r.mujoco} · ${r.os} · 시연 시간은 모의 시간입니다. 현장 매핑·보정·검수·인건비는 측정하지 않았습니다.`);
  options("seed",s.seeds); options("example",data.examples);
  $("data").hidden=false;$("report").href="/api/lab/download?id="+encodeURIComponent(id);
  comparison();await showDemo();
}
async function status() {
  const {job,runs,imported:opened}=await request("/api/lab/status");
  imported=opened;
  const running=job?.state==="running";
  $("start").disabled=running;
  if(job) {
    text("job",running?`실험 진행 중 · ${job.profile} · 완료되면 결과가 열립니다.`:
      job.state==="failed"?`실험 중단 · ${job.error}`:`실험 완료 · ${job.id}`);
  }
  if (!$("runs").value || (job?.state==="complete" && watched===job.id)) {
    options("runs",runs,runLabel);
    if(job?.state==="complete")$("runs").value=job.id;
    watched=null; await load();
  }
  if(running) {
    watched=job.id;
    setTimeout(()=>status().catch(error),3000);
  }
}
function runLabel(v) {
  return labels[v]||(imported.includes(v)?"가져온 보고서 · ":"실행 · ")+v;
}
$("open-report").onchange=async()=>{
  const file=$("open-report").files[0];
  if(!file)return;
  $("error").hidden=true;
  try {
    if(file.size>25*1024*1024) throw Error("보고서 ZIP이 25 MB를 넘습니다.");
    text("job",`${file.name} 확인 중 · 파일 해시와 판정을 다시 계산합니다.`);
    const bytes=new Uint8Array(await file.arrayBuffer());
    let raw="";
    for(let i=0;i<bytes.length;i+=32768) raw+=String.fromCharCode(...bytes.subarray(i,i+32768));
    const r=await request("/api/lab/import",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({data:btoa(raw)})});
    const s=await request("/api/lab/status");
    imported=s.imported;options("runs",s.runs,runLabel);$("runs").value=r.id;
    await load();
    text("job",`${file.name} · ${r.added?"보고서를 열었습니다.":"이미 저장된 보고서입니다."}`);
  } catch(e) { text("job","보고서를 열지 못했습니다.");error(e); }
  finally { $("open-report").value=""; }
};
$("start").onclick=async()=>{
  $("start").disabled=true;
  try {
    const job=await request("/api/lab/start",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({profile:$("profile").value})});
    watched=job.id;await status();
  } catch(e) { $("start").disabled=false;error(e); }
};
$("runs").onchange=()=>load().catch(error);
$("seed").onchange=comparison;
$("example").onchange=()=>showDemo().catch(error);
$("sample").oninput=sample;
$("print").onclick=()=>window.print();
window.addEventListener("resize",draw);
status().catch(error);
