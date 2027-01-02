"use strict";
// v0.7 study view. Helpers ($, text, row, options, request, pct, seconds, error) come from lab.js.
const METHODS = {A:"기존 기록 없음", PR:"기록 전부", PA:"물체가 도착한 기록", PT:"단순 규칙", PH:"사람이 고름", ES:"Brown 선별만", EP:"Brown 전체"};
const STAGES = {before:"집기 전", lift:"들기", carry:"운반", lower:"내리기", after:"놓은 뒤"};
const DECISIONS = {REUSABLE:"그대로 사용", ADAPTABLE:"바꿔서 사용", PARTIAL:"일부만 확인 · 학습 제외", INSUFFICIENT_EVIDENCE:"근거 부족 · 학습 제외", INCOMPATIBLE:"사용 불가"};
const REASONS = {
  success:"성공", too_slow:"너무 느림", disc_shift:"원판 밀림", disc_drop:"원판 낙하", arm_disc:"로봇이 원판에 닿음",
  no_proposal:"제안 없음", drop:"원통 낙하", no_path:"경로 없음", PLANNER_TIMEOUT:"경로 탐색 한도 초과",
  hits_post:"원래 경로가 기둥에 부딪힘", cargo_moved:"원판이 5 mm 넘게 밀림", goal_missed:"목표에 놓이지 않음",
  cargo_move_within_measurement_error:"원판이 안전했는지 측정 오차 때문에 확신할 수 없음",
  cargo_unobserved:"원판 위치 미관측", start_unobserved:"시작 구간 미관측", release_unobserved:"놓은 뒤 미관측",
  command_contradicts_observation:"명령과 움직임이 다름", inside_every_checked_limit:"모든 한계 안",
  tool_speed:"도구 속도 한계 초과", joint_speed:"관절 속도 한계 초과", joint_acceleration:"관절 가속도 한계 초과"
};
const CHANGES = {carry_route:"운반 경로", carry_time:"운반 시간"};
const CHECKS = {opening_m:["물체 지름 / 그리퍼 폭",1000,"mm"], load_kg:["하중 상한 / 정격",1,"kg"],
  cargo_shift_m:["원판 이동 / 허용",1000,"mm"], peak_acceleration_m_s2:["새 경로 최대 가속도 / 시연에서 확인",1,"m/s²"]};
const STATUS = {CONFIRMED:"통과", NOT_CONFIRMED:"시험 미달", NOT_REACHED:"검증 미달"};
const LEVELS = {REPRODUCED:"재현함 · v0.6 결과", CHECKED:"사전 점검 통과 · 비교 시험 아님", COMPLETED:"완료", NOT_RUN:"실행 안 함 (NOT_RUN)"};
const GROUPS = {coordinates:"단위·좌표", clock:"시계", sensors:"센서 의미"};
const why = k => REASONS[k]||k;
const points = n => n==null?"—":`${n>0?"+":""}${(n*100).toFixed(1)}%p`;
let study, trace, sceneRequest=0, traceRequest=0, alignRequest=0;

function studyNeed(seed, method) {
  return study.summary.needs.find(n=>n.seed===seed&&n.method===method);
}
function studyCurve(split, seed, method, budget) {
  return study.curves.find(r=>r.split===split&&+r.seed===seed&&r.method===method&&+r.budget===budget);
}
function needTime(n) {
  return seconds(n.lower_bound_s)+(n.status==="CONFIRMED"?"":" 이상");
}
function showStudy(data, id) {
  study=data;
  const s=data.summary, rules=data.rules, seeds=data.source.map(x=>x.seed), lost=seeds.filter(x=>studyNeed(x,"EP").status!=="CONFIRMED");
  $("practice").hidden=s.purpose==="MAIN_STUDY";
  text("h1-verdict",verdict[s.hypothesis_1.verdict]||s.hypothesis_1.verdict);
  text("h2-verdict",verdict[s.hypothesis_2.verdict]||s.hypothesis_2.verdict);
  text("ep-confirmed",`${seeds.length-lost.length} / ${seeds.length} 시드`);
  text("ep-lost",lost.length?`확인 실패: ${lost.join(", ")}`:"모든 시드에서 확인");
  text("study-size",`${seeds.length} × ${study.curves[0].n}`);
  text("study-rules",`성공률 ${pct(rules.success)} 이상, 중대 위반 ${rules.violations}건인 가장 적은 시연 횟수를 검증에서 고르고 시험에서 다시 확인합니다. `+
    `"이상"은 확인하지 못한 시드가 있어 실제로는 더 걸린다는 뜻이며 절감률로 바꾸지 않습니다.`);
  $("totals").replaceChildren();
  for (const [m,name] of Object.entries(METHODS)) {
    const t=s.totals_s[m], all=t.confirmed_seeds===seeds.length, tests=study.curves.filter(r=>r.split==="test"&&r.method===m);
    row("totals",[`${m} · ${name}`,`${t.confirmed_seeds} / ${seeds.length}`,seconds(t.seconds)+(all?"":" 이상"),
      `${m==="PH"?seeds.length*32:0}건`,tests.reduce((n,r)=>n+ +r.violation_scenes,0)+"건"]);
  }
  text("brown-claim",s.brown_specific_claim?"단순 규칙이 통과하지 못한 조건을 Brown이 통과했습니다.":
    "Brown 고유의 효과는 주장하지 않습니다. "+(s.one_threshold_rule.passed?"기준값 하나를 둔 단순 규칙도 같은 조건을 통과했습니다.":"Brown과 단순 규칙 모두 조건을 통과하지 못했습니다.")
      .replace("Brown과 단순 규칙 모두",s.hypothesis_2.passed?"단순 규칙이":"Brown과 단순 규칙 모두"));
  options("study-seed",seeds);options("pair-budget",data.budgets,n=>n+"회");
  options("pair-baseline",["PH","A","PR","PT","ES"],m=>`${m} · ${METHODS[m]}`);
  const r=data.runtime, sum=k=>r.seeds.reduce((n,x)=>n+x[k],0);
  text("study-time",`전체 ${seconds(r.elapsed_s)} · 동시 실행 ${r.workers}개. 시드 합계: 시연과 기록 ${seconds(sum("demonstrate_and_record_s"))}, `+
    `Brown 구간 판독 ${seconds(sum("brown_observe_s"))}, 판정과 재구성 ${seconds(sum("brown_decide_and_reconstruct_s"))}, 검증 ${seconds(sum("validation_s"))}, 시험 ${seconds(sum("test_s"))}.`);
  $("study-costs").replaceChildren();
  for (const [item,name] of [["new_target_demonstrations","신규 대상 시연 (모의 시간)"],["records_marked_by_a_person","사람이 확인한 기록"],
    ["mapping_review_and_setup","장치 매핑·검수·설치 인시"],["money","금액"]]) {
    row("study-costs",[name,...["A","PR","PT","PH","EP"].map(m=>{
      const all=data.costs.filter(c=>c.item===item&&c.method===m);
      if (all.some(c=>c.status==="UNMEASURED_COST")) return "측정하지 않음";
      const total=all.reduce((n,c)=>n+ +c.quantity,0);
      return item==="records_marked_by_a_person"?total+"건":seconds(total)+(all.some(c=>c.status==="LOWER_BOUND")?" 이상":"");
    })]);
  }
  $("levels").replaceChildren();
  for (const l of data.levels) row("levels",[`${l.level} · ${l.what}`,LEVELS[l.status]]).lastChild.classList.toggle("warning",l.status==="NOT_RUN");
  text("study-versions",`MuJoCo ${data.versions.mujoco} · NumPy ${data.versions.numpy} · ${data.versions.os}. 모의 시연 1초를 현장 인건비 1초로 환산하지 않습니다.`);
  const a=data.alignment;
  $("align-cells").replaceChildren();
  for (const c of a.cells) row("align-cells",[`${GROUPS[c.group]} · ${c.format}`,
    ...["B","C"].flatMap(m=>[`${c[m].normal_usable} / ${c[m].normal}`,`${c[m].wrongly_accepted} / ${c[m].refuse}`])]);
  options("align-case",a.cells.flatMap(c=>["usable","refuse"].map(e=>`${c.group}|${c.format}|${e}`)),v=>{
    const [g,f,e]=v.split("|"); return `${GROUPS[g]} · ${f} · ${e==="usable"?"정상":"차단 대상"}`;
  });
  $("study").hidden=false;$("report").href="/api/lab/download?id="+encodeURIComponent(id);
  studySeed();
  return Promise.all([showPairs(),showTrace(),showAlignment()]);
}
function studySeed() {
  const seed=+$("study-seed").value, budgets=study.budgets;
  for (const id of ["needs","study-budgets","study-curve","conditions"]) $(id).replaceChildren();
  row("study-budgets",["방법",...budgets.map(n=>n+"회")],true);
  for (const [m,name] of Object.entries(METHODS)) {
    const n=studyNeed(seed,m), cell=studyCurve("test",seed,m,n.last_tried);
    row("needs",[`${m} · ${name}`,cell.source_rows+"건",n.budget==null?"—":n.budget+"회",needTime(n),
      `${n.test_successes} / ${n.n}`,`${pct(+cell.wilson_low)} – ${pct(+cell.wilson_high)}`,n.test_violations+"건",STATUS[n.status]])
      .lastChild.classList.toggle("warning",n.status!=="CONFIRMED");
    const tests=budgets.map(b=>studyCurve("test",seed,m,b));
    const tr=row("study-curve",[m,...tests.map(r=>r.successes+(+r.violation_scenes?` · 위반 ${r.violation_scenes}`:""))]);
    tests.forEach((r,i)=>{
      const td=tr.children[i+1], v=studyCurve("validation",seed,m,+r.budget);
      td.classList.toggle("selected",n.budget===+r.budget);td.classList.toggle("warning",+r.violation_scenes>0);
      td.title=`시험 ${r.successes}/${r.n}, 위반 장면 ${r.violation_scenes} · 검증 ${v.successes}/${v.n}, 위반 장면 ${v.violation_scenes}`;
    });
  }
  const ep=studyNeed(seed,"EP"), h=study.summary.hypothesis_1.per_seed.find(r=>r.seed===seed), m=study.rules.margin;
  const ph=studyCurve("test",seed,"PH",ep.last_tried), gap=(ep.test_successes-ph.successes)/ep.n;
  const condition=(name,value,good)=>row("conditions",[name,value,good==null?"산출 안 함":good?"충족":"미충족"]).lastChild.classList.toggle("warning",good===false);
  condition("EP가 시험에서 목표 성능을 확인",`${ep.test_successes} / ${ep.n}, 위반 ${ep.test_violations}건`,ep.status==="CONFIRMED");
  condition(`가설 1 · A 대비 시연 시간 절감 ${pct(study.rules.saving)} 이상`,h.saving_vs_A==null?"산출 안 함":pct(h.saving_vs_A)+(h.baseline==="LOWER_BOUND"?" 이상 (A 미확인)":""),
    h.saving_vs_A==null?null:h.saving_vs_A>=study.rules.saving);
  condition(`가설 1 · A보다 성공률이 ${m*100}%p 넘게 낮지 않음`,points(h.success_difference),h.success_difference>=-m);
  condition(`가설 2 · 같은 시연 횟수에서 PH보다 ${m*100}%p 넘게 낮지 않음`,points(gap),gap>=-m);
  const other=studyNeed(seed,"PH"), known=ep.status==="CONFIRMED"&&other.status==="CONFIRMED", less=known?other.seconds-ep.seconds:null;
  row("conditions",["참고 · PH 대비 시연 시간 차이",!known?"산출 안 함 (미확인 방법 있음)":
    `${seconds(less)} 절감 · 비율 ${other.seconds?pct(less/other.seconds):"산출 불가 (PH 0초)"}`,"판정에 안 씀"]);
  $("pair-budget").value=ep.last_tried;
  const logs=study.source.find(x=>x.seed===seed).logs;
  options("trace-id",logs.map(l=>l.record),id=>{
    const l=logs.find(x=>x.record===id);
    return `${id} · 품목 ${l.item} · ${DECISIONS[l.verdict].split(" · ")[0]}`;
  });
}
async function showPairs() {
  const serial=++sceneRequest, q=new URLSearchParams({id:$("runs").value,seed:$("study-seed").value,budget:$("pair-budget").value,baseline:$("pair-baseline").value});
  const d=await request("/api/lab/scenes?"+q);
  if(serial!==sceneRequest)return;
  const c=d.count;
  text("pair-count",`둘 다 성공 ${c.both} · EP만 성공 ${c.only_EP} · ${d.baseline}만 성공 ${c.only_baseline} · 둘 다 실패 ${c.neither}`);
  const failed=d.scenes.filter(x=>x.EP.reason!=="success"), tally=f=>{
    const n={};for(const x of failed) n[f(x)]=(n[f(x)]||0)+1;
    return Object.entries(n).sort((a,b)=>b[1]-a[1]).map(([k,v])=>`${k} ${v}건`).join(", ");
  };
  text("pair-why",failed.length?`EP 실패 ${failed.length}건: ${tally(x=>why(x.EP.reason))} · ${tally(x=>"품목 "+x.item)}`:"EP가 실패한 장면이 없습니다.");
  $("pairs").replaceChildren();
  const cell=r=>why(r.reason)+(r.travel_s==null?"":` · ${seconds(r.travel_s)}`)+(r.violations.length?` · 위반 ${r.violations.map(why).join(", ")}`:"");
  for(const x of d.scenes) row("pairs",[x.scene,"품목 "+x.item,cell(x.EP),cell(x.baseline)]);
  if(!d.scenes.length) row("pairs",["차이가 난 장면이 없습니다.","","",""]);
}
async function showTrace() {
  const serial=++traceRequest;
  const d=await request("/api/lab/example?"+new URLSearchParams({id:$("runs").value,example:$("trace-id").value}));
  if(serial!==traceRequest)return;
  trace=d;
  const t=d.transition, k=d.decision, n=d.samples.time.length;
  text("trace-log",`${d.device} · 품목 ${d.item} · 표본 ${n}개, 50 Hz · `+
    (d.log.cut?"움직이는 중에 "+[d.log.cut[0]==null?"":"시작",d.log.cut[1]==null?"":"끝"].filter(Boolean).join("·")+"이 잘린 기록":"온전한 기록")+` · SHA-256 ${d.sha256}`);
  text("trace-decision",DECISIONS[k.verdict]||k.verdict);
  text("trace-reasons",k.reasons.map(why).join(", "));
  text("trace-seen",t.delta?`원통 이동 ${(Math.hypot(...t.delta)*1000).toFixed(1)} mm, 상승 ${(t.rise*1000).toFixed(1)} mm, 목표 오차 ${t.goal_error==null?"미관측":(t.goal_error*1000).toFixed(1)+" mm"}, `+
    `원판 이동 ${t.cargo_shift==null?"미관측":(t.cargo_shift*1000).toFixed(1)+" mm"} (측정 오차 ${(d.shift_error_m*1000).toFixed(1)} mm)`:"운반 구간을 찾지 못했습니다.");
  text("trace-changed",k.motion?`운반 시간 ${seconds(d.command.travel)} → ${seconds(k.motion.travel)}. 바뀐 것: ${k.changed.map(x=>CHANGES[x]||x).join(", ")||"없음"}. 모의실험용 제안이며 로봇 명령이 아닙니다.`:
    "새 경로를 만들지 않았습니다. 필요한 근거: "+(k.needs.map(why).join(", ")||"없음"));
  text("trace-used",d.lessons.length?d.lessons.map(l=>`${l.method} (${seconds(l.travel)}${l.post?", 바꾼 경로":""})`).join(" · "):"어떤 방법도 학습에 쓰지 않았습니다.");
  text("trace-score",`${why(d.log.scorer)}. 채점 결과는 PH에만 알려 주며 Brown은 읽지 않습니다.`);
  $("trace-checks").replaceChildren();
  for(const [key,v] of Object.entries(k.checks||{})) {
    const [name,scale,unit]=CHECKS[key]||[key,1,""];
    row("trace-checks",[name,...v.map(x=>x==null?"미확인":`${(x*scale).toFixed(unit==="m/s²"?3:unit==="kg"?2:1)} ${unit}`)]);
  }
  $("stages").replaceChildren(...Object.entries(STAGES).map(([key,name])=>{
    const b=document.createElement("button"), span=t.stages[key];
    b.type="button";b.dataset.stage=key;b.className="stage";
    b.textContent=`${name} · ${!span?"미관측":k.excluded.includes(key)?"제외":k.kept.includes(key)?"유지":k.motion?"변경":"관측"}`;
    b.onclick=()=>pickStage(key);
    return b;
  }));
  $("trace-sample").max=n-1;
  pickStage("carry");
}
function pickStage(key) {
  trace.stage=key;
  const span=trace.transition.stages[key], k=trace.decision;
  for(const b of $("stages").children) b.setAttribute("aria-pressed",String(b.dataset.stage===key));
  text("stage-why",!span?`${STAGES[key]} 구간은 관측으로 확인하지 못했습니다.`:
    `표본 ${span[0]}–${span[1]} · ${seconds(trace.samples.time[span[1]]-trace.samples.time[span[0]])}. `+
    (k.excluded.includes(key)?"제외 이유: "+k.reasons.map(why).join(", "):k.kept.includes(key)?"원래 시연의 제약을 유지합니다.":
      k.motion?"변경 이유: "+k.reasons.map(why).join(", ")+". 시연에서 확인한 가속도는 넘지 않습니다.":"판정: "+k.reasons.map(why).join(", ")));
  $("trace-sample").value=span?Math.floor((span[0]+span[1])/2):0;
  traceSample();
}
function traceSample() {
  if(!trace)return;
  const i=+$("trace-sample").value, s=trace.samples, mm=v=>v?v.map(x=>(x*1000).toFixed(1)).join(" / ")+" mm":"미관측";
  const gap=j=>s.disc[j]&&s.part[j]?[0,1].map(a=>s.disc[j][a]-s.part[j][a]):null, now=gap(i), first=gap(0);
  text("trace-point",`${i} / ${s.time.length-1}`);
  $("trace-values").replaceChildren();
  row("trace-values",["시각",s.time[i].toFixed(2)+" s"]);
  row("trace-values",["도구 XYZ",mm(s.tool[i])]);row("trace-values",["원통 XYZ",mm(s.part[i])]);row("trace-values",["원판 XYZ",mm(s.disc[i])]);
  row("trace-values",["원판이 밀린 거리 · 첫 표본 기준",now&&first?(Math.hypot(now[0]-first[0],now[1]-first[1])*1000).toFixed(1)+" mm":"미관측"]);
  row("trace-values",["왼쪽 / 오른쪽 접촉",[s.left[i],s.right[i]].map(v=>v==null?"미관측":v?"접촉":"비접촉").join(" / ")]);
  drawMap();drawHeight();
}
function surface(id) {
  const canvas=$(id), dpr=window.devicePixelRatio||1, w=canvas.clientWidth, h=canvas.clientHeight, ctx=canvas.getContext("2d");
  canvas.width=w*dpr;canvas.height=h*dpr;ctx.scale(dpr,dpr);ctx.font="11px system-ui";ctx.fillStyle="#535d60";
  return [ctx,w,h];
}
function path(ctx, line, color, width, dash=[]) {
  ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=width;ctx.setLineDash(dash);
  let pen=false;
  for(const p of line) { if(!p){pen=false;continue;} pen?ctx.lineTo(...p):ctx.moveTo(...p);pen=true; }
  ctx.stroke();ctx.setLineDash([]);
}
function drawMap() {
  const [ctx,w,h]=surface("trace-map"), scale=Math.min((w-20)/0.6,(h-20)/0.3);
  const at=p=>p&&[w/2+p[1]*scale,10+(p[0]-0.36)*scale], span=trace.transition.stages[trace.stage], post=trace.post;
  const [x,y]=at([post.center[0]-post.half,post.center[1]-post.half]);
  ctx.fillStyle="#913b21";ctx.fillRect(x,y,2*post.half*scale,2*post.half*scale);
  const tool=trace.samples.tool.map(at);
  path(ctx,tool,"#c7b5a5",2);
  if(span) path(ctx,tool.slice(span[0],span[1]+1),"#76563e",4);
  if(trace.proposal) path(ctx,trace.proposal.map(at),"#237878",3,[7,4]);
  const here=tool[+$("trace-sample").value], goal=at(trace.goal);
  ctx.strokeStyle="#333";ctx.lineWidth=1.5;
  ctx.strokeRect(goal[0]-5,goal[1]-5,10,10);
  if(here){ctx.beginPath();ctx.arc(here[0],here[1],5,0,7);ctx.stroke();}
}
function drawHeight() {
  const [ctx,w,h]=surface("trace-height"), s=trace.samples, t0=s.time[0], t1=s.time.at(-1);
  const x=i=>43+(w-60)*(s.time[i]-t0)/(t1-t0), y=z=>h-22-(h-40)*z/0.15, span=trace.transition.stages[trace.stage];
  if(span){ctx.fillStyle="#d0e3d7";ctx.fillRect(x(span[0]),8,x(span[1])-x(span[0]),h-30);ctx.fillStyle="#535d60";}
  for(const n of [0,50,100,150]) {ctx.fillText(n+"㎜",3,y(n/1000)+4);path(ctx,[[43,y(n/1000)],[w-17,y(n/1000)]],"#d9dcd6",1);}
  for(const [k,color] of [["tool","#76563e"],["part","#237878"]]) path(ctx,s[k].map((p,i)=>p&&[x(i),y(p[2])]),color,2);
  const cursor=x(+$("trace-sample").value);path(ctx,[[cursor,8],[cursor,h-22]],"#333",1);
  ctx.fillText(t0.toFixed(2)+" s",43,h-5);ctx.fillText(t1.toFixed(2)+" s",w-55,h-5);
}
async function showAlignment() {
  const serial=++alignRequest, [group,format,expected]=$("align-case").value.split("|");
  const d=await request("/api/lab/alignment?"+new URLSearchParams({group,format,expected,index:"0"}));
  if(serial!==alignRequest)return;
  const i=Math.floor(d.native.time.length/2), vec=(v,u)=>v?v.map(x=>+x.toFixed(4)).join(" / ")+" "+u:"미관측", u=d.units;
  text("align-status",(d.accepted?"사용 가능":"차단")+(d.reasons.length?" · "+d.reasons.join(", "):"")+(d.breaks.length?` · 끊긴 위치 ${d.breaks.slice(0,6).join(", ")}`:""));
  $("align-values").replaceChildren();
  const t=d.table, none="내보내지 않음";
  row("align-values",[`시각 · 표본 ${i}`,`${d.native.time[i]} ${u.time}`,t?t.time[i].toFixed(4)+" s":none,d.bounds?d.bounds.clock_ms.toFixed(2)+" ms":"—",d.limits.clock_s*1000+" ms"]);
  row("align-values",["물체 XYZ",vec(d.native.object[i],u.length),t?vec(t.object[i],"m"):none,d.bounds?d.bounds.position_mm.toFixed(2)+" mm":"—",d.limits.position_m*1000+" mm"]);
  row("align-values",["측정 마커 → 도구 XYZ",vec(d.native.marker[i],u.length),t?vec(t.tool[i],"m"):none,d.bounds?d.bounds.rotation_deg.toFixed(2)+"° (회전)":"—",d.limits.rotation_deg+"°"]);
  const what={frame:"좌표",mount:"센서 장착",clock:"시계"};
  text("align-evidence","교정 근거: "+d.calibration.map(c=>`${what[c.what]} ${c.evidence||"없음"} (${c.valid.map(v=>v==null?"?":v+" s").join("–")})`).join(" · ")+
    (d.channels.length?" · 채널: "+d.channels.map(c=>`${c.meaning} ${c.usable?"사용 가능":"사용 불가("+c.reason+")"}`).join(", "):""));
}
$("study-seed").onchange=()=>{studySeed();Promise.all([showPairs(),showTrace()]).catch(error);};
for(const id of ["pair-budget","pair-baseline"]) $(id).onchange=()=>showPairs().catch(error);
$("trace-id").onchange=()=>showTrace().catch(error);
$("trace-sample").oninput=traceSample;
$("align-case").onchange=()=>showAlignment().catch(error);
window.addEventListener("resize",()=>{if(trace&&!$("study").hidden)traceSample();});
