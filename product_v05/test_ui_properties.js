const fs=require("node:fs"),vm=require("node:vm"),path=require("node:path"),assert=require("node:assert/strict"),{test}=require("node:test");
const source=fs.readFileSync(path.join(__dirname,"static/app.js"),"utf8");
const tick=()=>new Promise(resolve=>setImmediate(resolve));
class Element {
  constructor(tag="node"){
    this.tag=tag;this.value="";this.textContent="";this.hidden=false;this.disabled=false;this.children=[];this.dataset={};this.listeners={};this.classList={toggle(){}};
    this.ctx={strokeStyle:"",paths:[],beginPath(){this.path=[]},moveTo(x,y){this.path.push(["M",x,y])},lineTo(x,y){this.path.push(["L",x,y])},stroke(){this.paths.push({style:this.strokeStyle,path:this.path.slice()})},scale(){},clearRect(){this.paths=[]},fillText(){}};
  }
  replaceChildren(...xs){this.children=xs} append(...xs){this.children.push(...xs)}
  setAttribute(k,v){this[k]=v} addEventListener(name,fn){this.listeners[name]=fn}
  querySelector(){return new Element()} get options(){return this.children}
  showModal(){this.open=true} close(){this.open=false} getBoundingClientRect(){return {width:480}} getContext(){return this.ctx}
}
const response=data=>({ok:true,json:async()=>data});
async function harness(){
  const nodes=new Map(),requests=[];
  const el=id=>{if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id)};
  const doc={getElementById:el,createElement:t=>new Element(t)};
  el("export-mode").children=[new Element("option"),new Element("option")];
  const env=vm.createContext({document:doc,window:{addEventListener(){}},URLSearchParams,devicePixelRatio:1,setTimeout:()=>0,clearTimeout(){},fetch:(url,options)=>new Promise(resolve=>requests.push({url,options,resolve})),console});
  vm.runInContext(source+"\n;globalThis.PROBE={STATE,refresh,selectRecord,resetFilters,updateChart,openExport,draw};",env);
  const next=()=>{assert.ok(requests.length,"expected request");return requests.shift()};
  const reply=(r,data)=>r.resolve(response(data));
  reply(next(),{stats:{records:0,robots:{},synchronous_rows:0,native_rows:0,preview_rows:0,source_checked:0,replay_verified:0,masked_cells:0},audit:{}});
  await tick();reply(next(),page([]));await tick();
  const {STATE,...api}=env.PROBE;return {S:STATE,api,el,requests,next,reply};
}
function page(items,total=items.length){return {items,total,filters:{robot:["omx","franka","piper"],scope:["preview","episode"]}}}
const item=(id,sig="s")=>({id,source_episode:"episode_"+id,robot:"omx",dataset:"NAD",scope:"preview",signature:sig,quality:{samples:3}});
function meta(m){const ch={role:"measured",unit:"rad",valid:3,masked:0};return {...m,source_integrity:"preview_excerpt",qualification:{qualification:"inspection_only"},quality:{samples:3,duration_s:.2,candidates:0,masked_cells:0,channels:{a:ch,b:ch}},channels:{a:ch,b:ch},candidates:[]};}
const graph=k=>({channel:k,unit:"rad",display_width:1,total_width:1,values:[[0],[1],[2]],time_s:[0,1,2],break_before:[[true],[false],[false]],masked_cells:0,sample_count:3});
const ids=s=>Array.from(s);
test("P30 stale catalog/detail/chart responses cannot overwrite latest state",async()=>{
  for(let seed=0;seed<24;seed++){
    const h=await harness(),a=item("a"+seed),b=item("b"+seed);
    h.S.selected.add(a.id);h.S.meta=meta(a);h.S.current=a.id;h.el("search").value="first";h.api.resetFilters();
    assert.equal(h.S.current,null);assert.equal(h.S.meta,null);assert.equal(h.S.selected.size,0);assert.equal(h.el("export-selected").disabled,true);
    const first=h.api.refresh(),rf=h.next();h.el("search").value="second";h.api.resetFilters();const second=h.api.refresh(),rs=h.next();
    if(seed%2){h.reply(rf,page([a]));await tick();assert.equal(h.S.items.length,0);await first;h.reply(rs,page([]));await second}
    else{h.reply(rs,page([]));await second;h.reply(rf,page([a]));await tick();assert.equal(h.S.items.length,0);await first}
    assert.equal(h.S.items.length,0);assert.equal(h.S.current,null);assert.equal(h.el("detail-content").hidden,true);assert.equal(h.el("export-selected").disabled,true);
    const pa=h.api.selectRecord(a.id),ra=h.next(),pb=h.api.selectRecord(b.id),rb=h.next();
    h.reply(ra,meta(a));await pa;h.reply(rb,meta(b));await tick();h.reply(h.next(),graph("a"));await pb;assert.equal(h.S.meta.id,b.id);
    h.el("channel").value="a";const ca=h.api.updateChart(),qa=h.next();h.el("channel").value="b";const cb=h.api.updateChart(),qb=h.next();
    if(seed%2){h.reply(qa,graph("a"));await ca;h.reply(qb,graph("b"));await cb}
    else{h.reply(qb,graph("b"));await cb;h.reply(qa,graph("a"));await ca}
    assert.equal(h.el("chart-caption").dataset.channel,"b");
  }
});
test("P31 group selection retains filters across pages and cancels on reset",async()=>{
  for(let seed=0;seed<18;seed++){
    const h=await harness(),m=item("anchor"+seed,"fixed");h.S.meta=meta(m);h.S.current=m.id;
    h.el("search").value="needle"+seed;h.el("robot-filter").value="omx";h.el("scope-filter").value="preview";
    const select=h.el("select-group").listeners.click(),req=h.next();
    const q=new URL(req.url,"http://localhost").searchParams;
    for(const [k,v] of Object.entries({q:"needle"+seed,robot:"omx",scope:"preview",signature:"fixed",limit:"100",page:"0"}))assert.equal(q.get(k),v);
    const first=Array.from({length:100},(_,i)=>item("p"+i));h.reply(req,page(first,101));await tick();const next=h.next();
    assert.equal(new URL(next.url,"http://localhost").searchParams.get("page"),"1");
    if(seed%2){h.api.resetFilters();h.reply(next,page([item("p100")],101));await select;assert.equal(h.S.selected.size,0)}
    else{h.reply(next,page([item("p100")],101));await select;assert.deepEqual(ids(h.S.selected),[...first.map(x=>x.id),"p100"])}
  }
});
test("P32 export preview retains IDs and eligibility, reset invalidates requests",async()=>{
  for(let seed=0;seed<24;seed++){
    const h=await harness(),selected=Array.from({length:1+seed%7},(_,i)=>"id"+i);const p=h.api.openExport(selected),req=h.next();assert.deepEqual(JSON.parse(req.options.body).ids,selected);
    const qualified=seed%3===0,records=selected.map(id=>({id,name:"name_"+id,split:"unassigned"}));
    if(seed%4===0)h.api.resetFilters();
    h.reply(req,{records,supervision:{eligible:qualified,reason:"testreason",features:["a"],targets:["b"]}});await p;
    if(seed%4===0){assert.notEqual(h.el("export-dialog").open,true);continue}
    assert.deepEqual(ids(h.S.exportIds),selected);assert.equal(h.el("export-dialog").open,true);assert.equal(h.el("export-mode").options[1].disabled,!qualified);assert.equal(h.el("export-record-list").children.length,selected.length);
  }
});
test("P33 canvas never joins across masked gaps",async()=>{
  for(let seed=0;seed<64;seed++){
    const h=await harness(),bits=Array.from({length:6},(_,i)=>Boolean(seed&(1<<i)));
    const d={...graph("a"),values:bits.map((_,i)=>[i]),time_s:bits.map((_,i)=>i),break_before:bits.map((v,i)=>[i===0||v]),sample_count:40};h.api.draw(d);
    const s=h.el("signal-chart").ctx.paths.find(x=>x.style==="#76563e");assert.ok(s);
    const lines=s.path.filter((x,i)=>x[0]==="L"&&i&&Math.abs(x[1]-s.path[i-1][1])>1);assert.equal(lines.length,bits.slice(1).filter(v=>!v).length);
  }
});
