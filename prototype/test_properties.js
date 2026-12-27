"use strict";
const {test}=require("node:test"),A=require("node:assert/strict"),B=require("./bridge");
function rng(s){return ()=>((s=(Math.imul(s,1664525)+1013904223)>>>0)/2**32)}
const seq=n=>Array.from({length:n},(_,i)=>i);
const csv=rows=>["time_ms,object_x_mm,object_y_mm,object_z_mm,held,force_N,outcome",...rows.map(r=>r.join(","))].join("\n");
const run=(rows,fmt="csv")=>B.convert(fmt==="csv"?csv(rows):rows.map(([t,x,y,z,h,f,o])=>JSON.stringify({ts_s:t/1000,object_cm:x===""?null:[y/10,(500-x)/10,z/10],held:h===""?null:h==="1",force_mN:f===""?null:1000*f,result:o||null})).join("\n"),fmt);
test("P01 carry invariant across sampling rates and translations",()=>{
 for(let seed=1;seed<=120;seed++){
  let r=rng(seed),hz=[5,10,20,25,50,100,125,200][seed%8],d=20+Math.floor(r()*60),sgn=seed%2?1:-1,origin=Math.floor(r()*200)-100;
  let rows=seq(hz+1).map(i=>[1000*i/hz,origin+sgn*d*i/hz,0,0,"1",i%7?1:"",""]),cs=run(rows).abstraction.candidates;
  A.equal(cs.length,1,`seed=${seed}`);A.equal(cs[0].kind,"carry");A.equal(cs[0].startIndex,0);A.ok(Math.abs(cs[0].displacementM[0]*1000-sgn*d)<1.00000001);A.equal(cs[0].forceObservedAll,false);
 }
});
test("P02 missing pose/held, release and time gap reset carry window",()=>{
 for(let seed=1;seed<=100;seed++){
  let r=rng(seed),a=Math.floor(r()*500),step=.2+.2*r(),b=seed%4;
  let rows=seq(4).map(i=>[i*100,a+i*step,0,0,"1",1,""]);
  if(b===0)rows[2][1]="";if(b===1)rows[2][4]="";if(b===2)rows[2][4]="0";if(b===3){rows[2][0]+=600;rows[3][0]+=600}
  A.ok(run(rows).abstraction.candidates.every(c=>c.kind!=="carry"),`seed=${seed}`);
 }
});
test("P03 cross-format equivalence preserves masks and provenance",()=>{
 for(let seed=1;seed<=100;seed++){
  let r=rng(seed),n=3+seed%12,rows=seq(n).map(i=>[i*125,...seq(3).map(()=>Math.floor(r()*1000)-500),i%4===0?"":String(i%2),i%3===0?"":i%4,["","success","failure","intervention"][i%4]]);
  let a=run(rows),b=run(rows,"jsonl");
  for(let i=0;i<n;i++){
   let u=a.experience.samples[i],v=b.experience.samples[i];A.ok(Math.abs(u.timeS-v.timeS)<1e-10);
   u.objectPositionM.forEach((x,j)=>A.ok(Math.abs(x-v.objectPositionM[j])<1e-10));
   for(let k of ["held","forceN","outcome","observed"])A.deepEqual(u[k],v[k]);
   A.equal(u.provenance.sourceLine,i+2);A.equal(v.provenance.sourceLine,i+1);
  }
  A.deepEqual(a.abstraction.candidates.map(c=>[c.kind,c.startIndex,c.endIndex]),b.abstraction.candidates.map(c=>[c.kind,c.startIndex,c.endIndex]));
 }
});
test("P04 duplicate/reversed timestamps rejected at any position",()=>{
 for(let seed=1;seed<=120;seed++){let n=3+seed%20,rows=seq(n).map(i=>[i*50,i,0,0,"1",1,""]),pos=1+seed%(n-1);rows[pos][0]=rows[pos-1][0]-(seed%2?seed:0);A.throws(()=>run(rows),/strictly increase/)}
});
