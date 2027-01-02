"use strict";
const $=id=>document.getElementById(id), fmt=n=>Number(n).toLocaleString("ko-KR");
const STATE={page:0,limit:40,total:0,selected:new Set(),current:null,meta:null,items:[],exportIds:[],request:0,filterKey:null,detailRequest:0,chartRequest:0};
const robotNames={omx:"OpenManipulator-X",so101:"SO-101",franka:"Franka Panda",aloha:"ALOHA",piper:"AgileX Piper",unregistered:"미등록"};
const scopes={episode:"전체 기록",insertion_prefix:"삽입 앞부분",native_stream:"독립 센서 스트림",preview:"예시 발췌",legacy:"예시 규격"};
const integrity={source_bytes_checked:"원본 해시 확인",source_claim_only:"원본 해시 주장",user_declared_raw:"사용자 선언",illustrative_or_user_declared:"예시 / 사용자 선언",preview_excerpt:"공개 데이터 발췌"};
const isQualified=m=>m?.qualification?.qualification==="verified_replay";
const col=["#76563e","#437c7c","#6983a2","#b88a45","#9b6b9c","#7c8a50"];
function el(tag,text,cl){const x=document.createElement(tag);if(text!==undefined)x.textContent=text;if(cl)x.className=cl;return x}
function toast(t){const e=$("toast");e.textContent=t;e.hidden=false;clearTimeout(toast.tm);toast.tm=setTimeout(()=>e.hidden=true,4500)}
async function api(url,options){const r=await fetch(url,options);if(!r.ok){let d;try{d=await r.json()}catch{}throw Error(d?.error||"요청 실패 ("+r.status+")")}return r.json()}
function fillSelect(e,opts,def,keep){let old=keep?e.value:"";e.replaceChildren();for(const [v,s] of opts){const o=el("option",s);o.value=v;e.append(o)}if(opts.some(o=>o[0]===old))e.value=old;else if(def!==undefined)e.value=def}
async function stats(){const d=await api("/api/stats"),s=d.stats;$("metric-records").textContent=fmt(s.records);$("metric-robots").textContent=Object.keys(s.robots).length+"개 기종 · 예시 포함 가능";$("metric-rows").textContent=fmt(s.synchronous_rows);$("metric-native").textContent="독립 스트림 "+fmt(s.native_rows)+"행 · 예시 "+fmt(s.preview_rows)+"행";$("metric-verified").textContent=fmt(s.source_checked);$("metric-replay").textContent="재변환 검증 "+fmt(s.replay_verified)+"개";$("metric-masked").textContent=fmt(s.masked_cells);if(d.audit.coverage){$("global-gate").querySelector("small").textContent="보정 스냅샷 "+fmt(d.audit.coverage.matched_valid)+"개 연결 · 공통 좌표계 미검증"}}
function stateSelection(){const n=STATE.selected.size;$("selected-count").textContent=fmt(n)+"개 선택";$("export-selected").disabled=!n;$("select-group").disabled=!STATE.meta;$("clear-selected").disabled=!n}
function renderRows(){const list=$("record-list");list.replaceChildren();if(!STATE.items.length){list.append(el("p","일치하는 기록이 없습니다.", "empty"));return}for(const m of STATE.items){const row=el("div",undefined,"record"+(m.id===STATE.current?" active":""));const cb=el("input");cb.type="checkbox";cb.checked=STATE.selected.has(m.id);cb.setAttribute("aria-label",m.source_episode+" 선택");cb.addEventListener("change",()=>{if(cb.checked)STATE.selected.add(m.id);else STATE.selected.delete(m.id);stateSelection()});const btn=el("button",undefined,"record-main");btn.append(el("span",m.source_episode,"record-name"),el("span",(robotNames[m.robot]||m.robot)+" · "+fmt(m.quality.samples)+"행 · "+m.dataset,"record-sub"));btn.addEventListener("click",()=>selectRecord(m.id));row.append(cb,btn,el("span",scopes[m.scope]||m.scope,"record-type"));list.append(row)}stateSelection()}
function filters(){return {q:$("search").value,robot:$("robot-filter").value,scope:$("scope-filter").value}}
function clearDetail(){STATE.current=null;STATE.meta=null;STATE.detailRequest++;STATE.chartRequest++;window.lastChart=null;$("empty-state").hidden=false;$("detail-content").hidden=true;stateSelection()}
function resetFilters(){
 clearTimeout(window.searchTimer);STATE.request++;STATE.page=0;STATE.selected.clear();
 $("previous").disabled=$("next").disabled=true;
 clearDetail();STATE.items=[];renderRows()
}
async function refresh(selectFirst=true){
 const generation=++STATE.request;const snapshot=filters(),key=JSON.stringify(snapshot);if(key!==STATE.filterKey){STATE.filterKey=key;STATE.selected.clear();clearDetail()}const params=new URLSearchParams({...snapshot,page:STATE.page,limit:STATE.limit});const d=await api("/api/catalog?"+params);if(generation!==STATE.request)return;
 STATE.items=d.items;STATE.total=d.total;fillSelect($("robot-filter"),[["","모든 로봇"],...d.filters.robot.map(r=>[r,robotNames[r]||r])],"",true);fillSelect($("scope-filter"),[["","모든 유형"],...d.filters.scope.map(r=>[r,scopes[r]||r])],"",true);
 $("record-count").textContent=fmt(d.total)+"개 기록";$("page-label").textContent=(STATE.page+1)+" / "+Math.max(1,Math.ceil(d.total/STATE.limit));$("previous").disabled=STATE.page===0;$("next").disabled=(STATE.page+1)*STATE.limit>=d.total;
 if(!d.items.some(m=>m.id===STATE.current))clearDetail();
 renderRows();if(!STATE.current&&d.items.length)await selectRecord(d.items.find(m=>m.scope!=="native_stream")?.id||d.items[0].id);
}
async function selectRecord(id){
 STATE.current=id;STATE.meta=null;const req=++STATE.detailRequest;STATE.chartRequest++;window.lastChart=null;$("detail-content").hidden=true;renderRows();const m=await api("/api/episode?id="+encodeURIComponent(id));if(STATE.current!==id||req!==STATE.detailRequest)return;STATE.meta=m;$("empty-state").hidden=true;$("detail-content").hidden=false;
 $("detail-device").textContent=(robotNames[m.robot]||m.robot)+" / "+m.dataset;$("detail-name").textContent=m.source_episode;$("detail-scope").textContent=scopes[m.scope]||m.scope;$("detail-integrity").textContent=integrity[m.source_integrity]||m.source_integrity;$("detail-integrity").classList.toggle("verified",isQualified(m));$("detail-integrity").textContent+=(isQualified(m)?" / 재변환 검증":" / 열람 전용");
 $("detail-samples").textContent=fmt(m.quality.samples);$("detail-duration").textContent=m.quality.duration_s.toFixed(2)+" s";$("detail-channels").textContent=fmt(Object.keys(m.channels).length);$("detail-candidates").textContent=fmt(m.quality.candidates);
 const body=$("channel-table");body.replaceChildren();for(const [k,c] of Object.entries(m.quality.channels)){const tr=el("tr");tr.append(el("td",k),el("td",(isQualified(m)?c.role:"미검증: "+c.role)+" · "+c.unit),el("td",fmt(c.valid)),el("td",fmt(c.masked),c.masked?"mask":""));body.append(tr)}
 const cand=$("candidate-table");cand.replaceChildren();$("candidate-section").hidden=!m.candidates.length;$("candidate-count").textContent=fmt(m.candidates.length)+" / "+fmt(m.quality.candidates)+"개 표시";
 for(const c of m.candidates){const tr=el("tr"),delta=c.delta||{},summary=Object.entries(delta).map(([k,v])=>k+": "+(typeof v==="number"?v.toPrecision(4):String(v))).join(" · ");tr.append(el("td",c.start_sample+"–"+c.end_sample),el("td",c.kind||c.status||"candidate"),el("td",summary||"물체 효과 미관측"));cand.append(tr)}
 $("quality-summary").textContent=fmt(m.quality.masked_cells)+"개 셀 마스킹";fillSelect($("channel"),Object.keys(m.channels).map(k=>[k,k]));const dl=$("source-details");dl.replaceChildren();
 const details=[["원본 경로",m.source_path||"없음"],["SHA-256",m.source_sha256||"미확인"],["원본 규격",m.source_schema],["라이선스",m.license||"미확인"],["데이터 그룹",m.recording_group],["원본 분할",m.source_split||"unassigned"],["학습 적격성",isQualified(m)?"재변환 검증 (매핑 검증, 물리적 실행 미인증)":"열람 전용"],["결과 라벨",m.source_label?String(m.source_label.value)+" (원본 주석)":"미관측"]];
 details.unshift(["증거 수준",m.evidence_level||"CLAIMED"],["저장 파일",m.archive_status||"미확인"]);
 if(m.contact_replay==="matched")$("detail-integrity").textContent="접촉 자료 재변환 일치 / 열람 전용";
 if(m.contact_replay==="quarantined")$("detail-integrity").textContent="격리 · CLI에서 원본을 지정해 다시 가져오십시오";
 if(["missing","corrupt","unreadable"].includes(m.archive_status))$("detail-integrity").textContent="저장 파일 누락 또는 손상 · 내보내기 차단";
 for(const [k,v] of details){dl.append(el("dt",k),el("dd",String(v)))}$("blocked-note").textContent="물리적 기술 전이: BLOCKED · 접촉 상태, 물체 변화 및 실행 가능성은 독립 검증되지 않았습니다.";
 if(["missing","corrupt","unreadable"].includes(m.archive_status)){$("chart-caption").textContent="저장 파일을 확인하십시오";const canvas=$("signal-chart");canvas.getContext("2d").clearRect(0,0,canvas.width,canvas.height);$("chart-legend").replaceChildren();stateSelection();return}
 $("chart-start").value=0;$("chart-end").value=m.quality.samples;stateSelection();await updateChart();
}
async function updateChart(){
 if(!STATE.current||!STATE.meta)return;
 const id=STATE.current,k=$("channel").value,req=++STATE.chartRequest;
 const p=new URLSearchParams({id,channel:k,start:$("chart-start").value,end:$("chart-end").value});
 window.lastChart=null;$("signal-chart").width=300;$("chart-legend").replaceChildren();
 const caption=$("chart-caption");caption.textContent="";delete caption.dataset.channel;delete caption.dataset.masked;
 const d=await api("/api/chart?"+p);
 if(req===STATE.chartRequest&&id===STATE.current&&k===$("channel").value)draw(d);
}
function draw(d){
 const canvas=$("signal-chart"),r=canvas.getBoundingClientRect(),w=Math.max(300,Math.round(r.width)),h=230;canvas.width=w*devicePixelRatio;canvas.height=h*devicePixelRatio;
 const ctx=canvas.getContext("2d");ctx.scale(devicePixelRatio,devicePixelRatio);ctx.clearRect(0,0,w,h);const left=55,right=15,top=12,bottom=34;
 const all=d.values.flat().filter(v=>v!==null);let lo=all.length?Math.min(...all):0,hi=all.length?Math.max(...all):1;if(hi===lo){lo-=.1;hi+=.1}const t0=d.time_s[0]||0,t1=d.time_s.at(-1)||1;const X=t=>left+(t-t0)/Math.max(t1-t0,1e-9)*(w-left-right),Y=y=>top+(hi-y)/(hi-lo)*(h-top-bottom);
 ctx.font="11px sans-serif";ctx.textAlign="right";ctx.fillStyle="#7d807f";ctx.strokeStyle="#e4e1da";
 for(let j=0;j<=4;j++){const y=lo+(hi-lo)*j/4;ctx.beginPath();ctx.moveTo(left,Y(y));ctx.lineTo(w-right,Y(y));ctx.stroke();ctx.fillText(Number(y.toPrecision(4)).toString(),left-6,Y(y)+3)}
 ctx.textAlign="center";for(let j=0;j<=4;j++){const t=t0+(t1-t0)*j/4;ctx.fillText(t.toFixed(2)+"s",X(t),h-12)}
 for(let k=0;k<d.display_width;k++){ctx.strokeStyle=col[k];ctx.lineWidth=1.6;ctx.beginPath();let active=false;for(let i=0;i<d.time_s.length;i++){let v=d.values[i][k];if(v===null){active=false;continue}if(active&&!d.break_before[i][k])ctx.lineTo(X(d.time_s[i]),Y(v));else{const x=X(d.time_s[i]),y=Y(v);ctx.moveTo(x,y);ctx.lineTo(x+.6,y);ctx.moveTo(x,y);active=true}}ctx.stroke()}
 if(!all.length){ctx.fillStyle="#76563e";ctx.textAlign="center";ctx.fillText("유효한 관측 값 없음",w/2,h/2)}
 $("chart-caption").dataset.channel=d.channel;$("chart-caption").dataset.masked=String(d.masked_cells);$("chart-caption").textContent=d.unit+" · "+d.display_width+"/"+d.total_width+"축 · 원본 범위 "+fmt(d.sample_count)+"행 · 마스크 "+fmt(d.masked_cells)+"셀";const legend=$("chart-legend");legend.replaceChildren();for(let k=0;k<d.display_width;k++)legend.append(el("span","● 축 "+(k+1),"series-"+k));window.lastChart=d;
}
function base64File(file){return file.arrayBuffer().then(b=>{const a=new Uint8Array(b);let s="";for(let i=0;i<a.length;i+=32768)s+=String.fromCharCode(...a.subarray(i,i+32768));return btoa(s)})}
$("import-button").addEventListener("click",()=>{$("import-status").textContent="";$("import-dialog").showModal()});
$("import-kind").addEventListener("change",()=>{$("nad-options").hidden=$("import-kind").value!=="nad_csv";$("array-file-label").hidden=$("import-kind").value!=="normalized_pair";$("import-file").accept=$("import-kind").value==="nad_csv"?".csv":".json"});
$("do-import").addEventListener("click",async()=>{const b=$("do-import");b.disabled=true;try{const f=$("import-file").files[0],kind=$("import-kind").value;if(!f)throw Error("파일을 선택하세요.");if(f.size>25*1024*1024)throw Error("파일당 25MB 이하만 브라우저에서 가져올 수 있습니다.");$("import-status").textContent="검사 중…";const d={kind,data:await base64File(f),filename:f.name,robot:$("import-robot").value,force_kind:$("import-force").value};if(kind==="normalized_pair"){const a=$("import-arrays").files[0];if(!a)throw Error("NPZ 파일을 선택하세요.");d.arrays=await base64File(a)}const r=await api("/api/import",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(d)});$("import-dialog").close();toast(r.added?"가져오기 완료":"기존 기록과 동일");resetFilters();$("robot-filter").value="";$("scope-filter").value="";$("search").value="";await stats();await refresh(false);await selectRecord(r.id)}catch(e){$("import-status").textContent=e.message}finally{b.disabled=false}});
async function openExport(ids){
 if(!ids.length||ids.some(id=>!id))return;
 const generation=STATE.request,detail=STATE.detailRequest;
 const p=await api("/api/export-preview",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({ids})});
 if(generation!==STATE.request||detail!==STATE.detailRequest)return;
 STATE.exportIds=p.records.map(r=>r.id);
 const visible=new Set(STATE.items.map(x=>x.id)),outside=STATE.exportIds.filter(id=>!visible.has(id)).length;
 $("export-info").textContent=`${fmt(p.records.length)}개 기록 · 현재 페이지 밖 ${fmt(outside)}개`;
 const list=$("export-record-list");list.replaceChildren();for(const r of p.records)list.append(el("li",r.name+" · "+r.split));
 $("export-status").textContent=p.supervision.eligible?"":"학습용 승인 불가: "+p.supervision.reason;
 fillSelect($("export-feature"),p.supervision.features.map(k=>[k,k]));fillSelect($("export-target"),p.supervision.targets.map(k=>[k,k]));
 $("export-mode").value="experience";$("export-mode").options[1].disabled=!p.supervision.eligible;$("command-options").hidden=true;$("export-dialog").showModal()
}
$("export-mode").addEventListener("change",()=>{$("command-options").hidden=$("export-mode").value!=="command_supervision"});
$("export-single").addEventListener("click",()=>openExport([STATE.current]).catch(e=>toast(e.message)));$("export-selected").addEventListener("click",()=>openExport([...STATE.selected]).catch(e=>toast(e.message)));
$("do-export").addEventListener("click",async()=>{const b=$("do-export");b.disabled=true;$("export-status").textContent="내보내는 중…";try{const r=await fetch("/api/export",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({ids:STATE.exportIds,mode:$("export-mode").value,feature:$("export-feature").value,target:$("export-target").value})});if(!r.ok)throw Error((await r.json()).error);const blob=await r.blob(),u=URL.createObjectURL(blob),a=el("a");a.href=u;a.download="brown-export.zip";a.click();setTimeout(()=>URL.revokeObjectURL(u),3000);$("export-dialog").close();toast("ZIP 내보내기 완료 · "+fmt(r.headers.get("X-Brown-Rows"))+"행")}catch(e){$("export-status").textContent=e.message}finally{b.disabled=false}});
$("select-group").addEventListener("click",async()=>{try{
 const sig=STATE.meta?.signature;if(!sig)return;const generation=STATE.request,snapshot=filters(),found=[];let p=0,n=0;
 do{const params=new URLSearchParams({...snapshot,signature:sig,limit:100,page:p});const d=await api("/api/catalog?"+params);if(generation!==STATE.request)return;if(d.total>500)throw Error("검색 내 동일 규격 500개 초과: CLI를 사용하세요.");for(const m of d.items)found.push(m.id);n=d.total;p++}while(p*100<n);
 if(generation!==STATE.request||STATE.meta?.signature!==sig)return;
 STATE.selected=new Set(found);renderRows();toast(fmt(n)+"개 현재 검색의 동일 규격 기록 선택")
}catch(e){toast(e.message)}});
$("clear-selected").addEventListener("click",()=>{STATE.selected.clear();renderRows();stateSelection()});
$("chart-apply").addEventListener("click",()=>updateChart().catch(e=>toast(e.message)));
$("channel").addEventListener("change",()=>updateChart().catch(e=>toast(e.message)));
$("previous").addEventListener("click",()=>{STATE.page--;refresh(false).catch(e=>toast(e.message))});$("next").addEventListener("click",()=>{STATE.page++;refresh(false).catch(e=>toast(e.message))});
for(const id of ["robot-filter","scope-filter"])$(id).addEventListener("change",()=>{resetFilters();refresh(false).catch(e=>toast(e.message))});$("search").addEventListener("input",()=>{clearTimeout(window.searchTimer);resetFilters();window.searchTimer=setTimeout(()=>{refresh(false).catch(e=>toast(e.message))},180)});
$("refresh-button").addEventListener("click",()=>Promise.all([stats(),refresh(false)]).catch(e=>toast(e.message)));
window.addEventListener("resize",()=>{if(window.lastChart)draw(window.lastChart)});
(async()=>{try{await stats();await refresh()}catch(e){toast(e.message)}})();
