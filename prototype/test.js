const assert = require("node:assert/strict");
const {test} = require("node:test");
const crypto = require("node:crypto");
const b = require("./bridge.js");
const c = (s,f="csv",extras={})=>b.convert(s,f,{sourceFile:"test",...extras});
test("C17: duplicate JSON properties including aliases and nested fields",()=>{
  for(const key of ["held","h\\u0065ld","\\u0068eld"]){
    for(const wrap of [x=>x,x=>`"extra":[{${x}}]`]){
      const text=`{"ts_s":0,${wrap(`"held":false,"${key}":true`)}}`;
      assert.throws(()=>b.normalize(text,"jsonl"),/Source line 1: Duplicate JSON key/);
    }
  }
  b.normalize(JSON.stringify({ts_s:0,held:true,note:'"held": {}',a:[{x:1},{x:2}]}),"jsonl");
});
test("carry survives 10/100 Hz sampling; gaps and missing poses reset the window",()=>{
  const header="time_ms,object_x_mm,object_y_mm,object_z_mm,held";
  for(const hz of [10,100]){
    const rows=Array.from({length:hz+1},(_,i)=>`${1000*i/hz},${20*i/hz},0,0,1`);
    const result=c([header,...rows].join("\n")).abstraction.candidates;
    assert.equal(result.length,1);
    assert.equal(result[0].kind,"carry");
    assert.deepEqual(result[0].displacementM,[0.02,0,0]);
  }
  for(const last of ["1000,1.2,0,0,1","150,,0,0,1\n200,1.2,0,0,1"]){
    assert.equal(c(`${header}\n0,0,0,0,1\n100,0.6,0,0,1\n${last}`).abstraction.candidates.length,0);
  }
});
test("two synthetic schemas produce identical common observations and candidates",()=>{
  const a=c(b.example("csv")),z=c(b.example("jsonl"),"jsonl");
  assert.deepEqual(b.projection(a),b.projection(z));
  assert.deepEqual(a.abstraction.candidates.map(x=>x.kind),["acquire","carry","release"]);
  assert.deepEqual(a.abstraction.candidates[1].displacementM,[0.1,0,0]);
  assert.equal(a.abstraction.candidates[1].forceObservedAll,false);
});
test("missing force is null, observed zero is retained, source outcomes retained",()=>{
  const a=c(b.example("csv"));
  assert.equal(a.experience.samples[5].forceN,null);
  assert.equal(a.experience.samples[5].observed.forceN,false);
  assert.equal(a.experience.samples[0].forceN,0);
  assert.equal(a.experience.samples[0].observed.forceN,true);
  assert.equal(a.experience.samples[6].outcome,"success");
  assert.equal(a.experience.quality.missingCounts.forceN,1);
});
test("labels require direct held observation; tool motion alone never becomes an action",()=>{
  const r=c("time_ms,tool_x_mm,tool_y_mm,tool_z_mm\n0,0,0,0\n100,100,0,0");
  assert.equal(r.abstraction.candidates.length,0);
  assert.equal(r.abstraction.skippedIntervals.unknown,1);
});
test("held state alone cannot imply carry with unobserved object pose",()=>{
  const r=c("time_ms,held,tool_x_mm,tool_y_mm,tool_z_mm\n0,1,0,0,0\n100,1,100,0,0");
  assert.equal(r.abstraction.candidates.length,0);
  assert.equal(r.abstraction.skippedIntervals.unknown,1);
});
test("partial position stays null, never zero-filled",()=>{
  const r=c("time_ms,object_x_mm,object_y_mm,object_z_mm\n0,10,,0");
  assert.equal(r.experience.samples[0].objectPositionM,null);
});
test("duplicate and reversed timestamps rejected (not silently sorted)",()=>{
  for(const t of [0,-1]) assert.throws(()=>c("time_ms\n0\n"+t),/strictly increase/);
});
test("numeric corruption, malformed JSON/CSV and wrong adapter rejected",()=>{
  for(const s of ["NaN","Infinity","1x","0x10"]) assert.throws(()=>c("time_ms\n"+s),/Invalid numeric/);
  assert.throws(()=>c("time_ms,held\n0"),/column count/);
  assert.throws(()=>c("time_ms,held\n0,maybe"),/Invalid held/);
  assert.throws(()=>c("time_ms\n\"2"),/Unterminated/);
  assert.throws(()=>c(b.example("jsonl")),/Required CSV header|Malformed CSV/);
  assert.throws(()=>c("{","jsonl"),/Source line/);
  assert.throws(()=>c('{"ts_s":0,"tcp_cm":[1,2]}',"jsonl"),/Invalid 3-vector/);
  assert.throws(()=>c("time_ms,force_N\n0,-1"),/Negative force/);
});
test("gaps are flagged and skipped",()=>{
  const r=c("time_ms,held\n0,0\n1000,1");
  assert.equal(r.abstraction.candidates.length,0);
  assert.equal(r.experience.quality.gapsOverHalfSecond.length,1);
});
test("intervention and failure retained, not treated as success",()=>{
  const r=c("time_ms,held,outcome\n0,0,intervention\n100,1,failure");
  assert.deepEqual(r.experience.samples.map(x=>x.outcome),["intervention","failure"]);
  assert.equal(r.abstraction.candidates[0].status,"observed_transition_candidate_not_verified_skill");
});
test("provenance source identity and line numbers retained",()=>{
  const input="time_ms\n\n0\n100\n";
  const sha=crypto.createHash("sha256").update(input).digest("hex");
  const r=c(input,"csv",{sourceSha256:sha});
  assert.equal(r.experience.source.sha256,sha);
  assert.deepEqual(r.experience.samples.map(x=>x.provenance.sourceLine),[3,4]);
});
test("100 different exact A/B synthetic positions: signed axis, translation, unit conversion",()=>{
  let seed=127;
  const rand=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed%1000-500;};
  for(let i=0;i<100;i++){
    const [x,y,z]=[rand(),rand(),rand()];
    const a=c("time_ms,object_x_mm,object_y_mm,object_z_mm\n0,"+[x,y,z].join(","));
    const d=c(JSON.stringify({ts_s:1,object_cm:[y/10,(500-x)/10,z/10]}),"jsonl");
    // Exact zero vs cancellation: allow tight numerical error, not semantic differences.
    for(let j=0;j<3;j++) assert.ok(Math.abs(a.experience.samples[0].objectPositionM[j]-d.experience.samples[0].objectPositionM[j])<1e-12);
  }
});
test("no input mutation and deterministic results",()=>{
  const text=b.example("csv");
  assert.deepEqual(c(text),c(text));
  assert.equal(text,b.example("csv"));
});
