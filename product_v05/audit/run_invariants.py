"""Reproducible audit of the bc66ce2 Brown snapshot. Does not modify input records or raw sources.
Observed counterexamples are tests of the contract, not claims of attack resistance.
Run from repository: python product_v05/audit/run_invariants.py --raw ... --catalog ... --contact-raw ... --contact-normalized ... --out ...
"""
from __future__ import annotations
import argparse,collections,copy,itertools,json,os,pathlib,re,shutil,subprocess,sys,tempfile,warnings
import numpy as np
import pyarrow.parquet as pq
R=pathlib.Path(__file__).resolve().parents[2]
for d in ("product_v05","real_data","contact_v03","observability_v04"):
 sys.path.insert(0,str(R/d))
import core,qualification,convert,geometry,rangezip,protocol,contact
# contact.acquire shares a name with real_data.acquire; the path ordering selects contact_v03.
from test_integrity import unpack
from unittest.mock import patch

def record(out,id,desc,details):
 out.append(dict(id=id,description=desc,observed=details))
def denied(f):
 try:f()
 except Exception as e:return {"type":type(e).__name__,"message":re.sub(r"/tmp/tmp[^/]+/", "<temporary>/",str(e))}
 raise AssertionError("expected rejection")
def fixture(raw):
 s=next(x for x in qualification.registry()[0].values() if x["id"]=="omx_pick_place_300_train_003")
 b=(raw/s["file"]).read_bytes();assert core.sha(b)==s["sha256"]
 mod,_=qualification.converter();e=mod.nad(mod.read_nad_csv(b),s)
 with tempfile.TemporaryDirectory() as d:
  p=pathlib.Path(d);mod.write(e,mod.motion_candidates(e)[1],p)
  return json.loads((p/(s["id"]+".json")).read_bytes()),core.checked_npz((p/(s["id"]+".npz")).read_bytes())
def gate_enumeration(m,p,d):
 # One independent mutation for each atomic predicate. All 2^14 combinations.
 changes=[
  ("proof_version","p","version","wrong"),("artifact_binding","p","artifact_sha256","0"*64),
  ("registry_binding","p","registry_sha256","0"*64),("converter_binding","p","converter_sha256","0"*64),
  ("qualification","p","qualification","inspection_only"),("integrity","m","source_integrity","source_claim_only"),
  ("scope","m","scope","preview"),("dataset","m","dataset","other"),
  ("source_hash","p","source_sha256","0"*64),("source_id","p","source_id","wrong"),
  ("proof_split","p","source_split","test"),("origin_split","m","source_metadata",dict(m["source_metadata"],split="test")),
  ("rows","p","rows",p["rows"]+1),("role","p","role_status","unverified_declaration")]
 approved=0
 for bits in itertools.product((False,True),repeat=len(changes)):
  mm=dict(m);pp=dict(p)
  for flag,(_,where,k,v) in zip(bits,changes):
   if flag:(pp if where=="p" else mm)[k]=v
  got=core.effective(mm,d,pp)["qualification"]["qualification"]=="verified_replay"
  expected=not any(bits)
  assert got==expected,(bits,got)
  approved+=got
 # seven independently missing facts and all their combinations
 keys=geometry.capability_report({})["missing"]
 ready=0
 for bits in itertools.product((False,True),repeat=len(keys)):
  result=geometry.capability_report(dict(zip(keys,bits)))
  assert result["executable"] is False
  assert (result["status"]=="READY_FOR_OFFLINE_PHYSICAL_REUSE_TEST")==all(bits)
  ready+=result["status"]=="READY_FOR_OFFLINE_PHYSICAL_REUSE_TEST"
 return dict(replay_combinations=2**len(changes),replay_approved=approved,capability_combinations=2**len(keys),capability_ready_offline_only=ready,predicates=[x[0] for x in changes],capability_facts=keys)
def chart_oracle(a,k,g):
 mask=a[k+"__valid"][:,:g["display_width"]]
 ix=g["source_samples"]
 assert ix==sorted(set(ix)) and ix[0]==g["range_start"] and ix[-1]==g["range_end"]-1
 for j,i in enumerate(ix):
  for d in range(mask.shape[1]):
   assert (g["values"][j][d] is not None)==bool(mask[i,d])
   if j:assert g["break_before"][j][d] == (not all(mask[ix[j-1]:i+1,d]))
def audit_corpus(path):
 assert (path/"catalog.sqlite").is_file(), "existing catalog required"
 c=core.Catalog(path);rows=c.list();n=0;qualified=0;cells=0;masked=0;groups=collections.defaultdict(set);source_hashes=collections.defaultdict(set);scope=collections.Counter();checked=0;time_rows=0
 for m in rows:
  m,a=c.get(m["id"],True);n+=1;q=m["quality"];scope[m["scope"]]+=1
  time_rows+=len(a["time_s"])
  valid=sum(int(v.sum()) for k,v in a.items() if k.endswith("__valid"))
  missing=sum(int(v.size-v.sum()) for k,v in a.items() if k.endswith("__valid"))
  assert (valid,missing)==(q["valid_cells"],q["masked_cells"])
  assert q["physical_reuse"]=="BLOCKED"
  cells+=valid;masked+=missing;checked+=m["source_integrity"]=="source_bytes_checked"
  assert np.all(a["time_s"][1:]>a["time_s"][:-1]);assert np.all(a["source_row"][1:]>a["source_row"][:-1])
  if m["qualification"]["qualification"]=="verified_replay":
   qualified+=1;assert m["split"] in qualification.SPLITS and m["dataset"]=="NAD"
   assert m["split"]==qualification.registry()[0][m["source_sha256"]]["split"]
   source_hashes[m["source_sha256"]].add(m["split"])
  groups[m["recording_group"]].add(m["split"])
 assert all(len(s)==1 for s in source_hashes.values())
 return dict(records=n,qualified=qualified,source_checked=checked,time_rows=time_rows,valid_cells=cells,masked_cells=masked,scope=dict(scope),qualified_source_hashes=len(source_hashes),groups_with_multiple_splits=sum(len(x)>1 for x in groups.values()))
def main(args):
 findings=[];proofs={}
 with tempfile.TemporaryDirectory() as td:
  p=pathlib.Path(td)
  c=core.Catalog(p/"nad");j,arrays=fixture(args.raw);m,a=core.normalize_pair(j,arrays,source_root=args.raw);i,_=c.register(m,a,source_root=args.raw);mm,aa=c.get(i,True)
  proof=mm["qualification"];assert proof["qualification"]=="verified_replay"
  proofs["finite_gate_model"]=gate_enumeration(mm,proof,mm["artifact_sha256"])
  r=core.export(c,[i],p/"good.zip","command_supervision","arm_joint_position","command_joint_position");man,t,meta=unpack(p/"good.zip")
  assert t.num_rows==751==r["rows"];assert set(t["split"].to_pylist())=={"train"}
  # A real source, correct split but caller-supplied extra lineage claim is not replay compared.
  jj=copy.deepcopy(j);jj["source"]["certified_success"]=True
  cm,ca=core.normalize_pair(jj,arrays,source_root=args.raw);cc=core.Catalog(p/"extra")
  ii,_=cc.register(cm,ca,source_root=args.raw);extra=cc.get(ii)[0]
  assert extra["qualification"]["qualification"]=="verified_replay" and extra["source_metadata"]["certified_success"] is True
  record(findings,"C01","Replay evidence does not bind extra caller-declared source metadata to upstream truth",{"source":mm["source_episode"],"added_source_metadata":{"certified_success":True},"qualification":extra["qualification"]["qualification"],"physical_truth":extra["truth"]})
  # Listing/preview checks cached evidence but not the artifact itself; final export must still fail.
  path=c.root/"records"/(i+".npz");path.unlink()
  md,_=c.get(i);assert core.supervision_options([md])["eligible"]
  err=denied(lambda:core.export(c,[i],p/"missing.zip","command_supervision","arm_joint_position","command_joint_position"))
  assert not (p/"missing.zip").exists()
  record(findings,"C02","Missing record bytes still advertised eligible by preview and stats, final export blocked",{"preview_eligible":True,"replay_verified_stats":c.stats()["replay_verified"],"export_error":err})
  # No arbitrary file access: reproduce destructive legitimate output choice within disposable store.
  cc=core.Catalog(p/"overwrite");core.load_preview(cc,R/"product_v05/demo/previews.json");ii=cc.list()[0]["id"];dest=cc.root/"records"/(ii+".npz")
  before=core.file_sha(dest);core.export(cc,[ii],dest);after=core.file_sha(dest)
  err=denied(lambda:cc.get(ii,True));assert before!=after
  record(findings,"C03","Export can overwrite its immutable catalog record",{"path_class":"store/records/id.npz","changed":True,"subsequent_get_error":err})
  cc=core.Catalog(p/"synthetic");core.load_preview(cc,R/"product_v05/demo/previews.json");m,a=cc.get(cc.list()[0]["id"],True)
  # General validation allows 64-bit integer clocks that cannot survive Arrow float64.
  n=2;a2={k:v[:n].copy() for k,v in a.items()};m2=copy.deepcopy(m);m2["source_episode"]="clock_precision";m2["candidates"]=[]
  a2["time_s"]=np.array([2**53,2**53+1],np.int64);ii,_=cc.register(m2,a2);err=denied(lambda:core.export(cc,[ii],p/"clock.zip"))
  record(findings,"C04","Strict integer input clock passes registration but cannot be represented exactly in float64 export",{"input":[2**53,2**53+1],"error":err,"scope":"direct Catalog API"})
  # Source rows accepted outside Arrow signed int64.
  m3=copy.deepcopy(m2);m3["source_episode"]="uint_row";x={k:v.copy() for k,v in a2.items()};x["time_s"]=np.array([0.,1.]);x["source_row"]=np.array([2**63,2**63+1],np.uint64)
  ii,_=cc.register(m3,x);err=denied(lambda:core.export(cc,[ii],p/"uint.zip"))
  record(findings,"C05","Catalog accepts source row values that cannot be represented by export schema",{"source_rows":[2**63,2**63+1],"error":err})
  # General validation does not enforce candidate integer boundaries or strict non-executable flag.
  m4=copy.deepcopy(m2);m4["source_episode"]="candidate_semantics";m4["candidates"]=[{"start_sample":0.5,"end_sample":1,"validity":{"executable":1}}];x["source_row"]=np.array([2,3],np.int64)
  ii,_=cc.register(m4,x);r=core.export(cc,[ii],p/"candidate.zip");_,_,metas=unpack(p/"candidate.zip");assert metas[0]["candidates"][0]["validity"]["executable"]==1
  record(findings,"C06","Fractional candidate boundary and truthy non-boolean executable flag survive export",{"candidate":metas[0]["candidates"][0],"manifest_physical_reuse":r["physical_reuse"]})
  # A caller-provided provenance string is accepted by the lower-level API.
  m5=copy.deepcopy(m2);m5["source_episode"]="claimed_checked";m5["source_integrity"]="source_bytes_checked";ii,_=cc.register(m5,x);q=cc.get(ii)[0]
  assert q["source_integrity"]=="source_bytes_checked" and q["qualification"]["qualification"]=="inspection_only"
  record(findings,"C07","Direct register API can claim source_bytes_checked without source bytes",{"integrity":q["source_integrity"],"qualification":q["qualification"]["qualification"],"scope":"trusted local API, no supervision escalation"})
  # NAD converter normalizes a clock that was monotone in float64 but loses precision.
  inp=np.array([-1e16,0.,1.]);z=convert.strict_time(inp);assert not np.all(np.diff(z)>0)
  record(findings,"C08","v0.2 strict_time loses strict order when subtracting a remote time origin",{"input":inp.tolist(),"output":z.tolist(),"v05_gate":"rejects this normalized clock"})
  # Unknown roles stay inspection-only; type of fields/frame is not guaranteed.
  jx=copy.deepcopy(j);channel="arm_joint_position";jx["channels"][channel]["frame"]={"not":"a frame string"}
  ma,va=core.normalize_pair(jx,arrays);ii,_=cc.register(ma,va);err=denied(lambda:core.export(cc,[ii],p/"bad_frame.zip"))
  record(findings,"C09","Normalized pair with non-string frame registers but cannot export",{"channel":channel,"frame":jx["channels"][channel]["frame"],"error":err})
  if args.contact_normalized and args.contact_raw:
   sfile=sorted((args.contact_normalized/"segments").glob("*.json"))[0];jc=json.loads(sfile.read_bytes());ac=core.checked_npz(sfile.with_suffix(".npz").read_bytes())
   raw=args.contact_raw/"reassemble";original=core.file_sha(raw/jc["source"]["source_path"]);assert original==jc["source"]["source_sha256"]
   orig=float(ac["observation.force.base__value"][0,0]);tab=pq.read_table(raw/jc["source"]["source_path"],columns=["index","observation.force.base"]);idx=jc["source"]["source_global_rows"][0]
   matching=np.flatnonzero(tab["index"].to_numpy()==idx);assert len(matching)==1
   assert float(tab["observation.force.base"][int(matching[0])].as_py()[0])==orig
   ac["observation.force.base__value"][0,0]+=1
   jc["contact_truth"]="verified_contact";jc["candidates"][0]["source_global_rows"]=[-1,-1]
   mc,vc=core.normalize_pair(jc,ac,source_root=raw);ce=core.Catalog(p/"contact");ii,_=ce.register(mc,vc,source_root=raw);q,v=ce.get(ii,True)
   assert q["source_integrity"]=="source_bytes_checked" and q["qualification"]["qualification"]=="inspection_only"
   rr=core.export(ce,[ii],p/"contact.zip");_,_,ms=unpack(p/"contact.zip")
   record(findings,"C10","Actual REASSEMBLE original hash does not verify normalized values, contact truth or candidate lineage",{"segment":jc["source"]["id"],"source_sha256":original,"actual_original_value":orig,"changed_value":float(v["observation.force.base__value"][0,0]),"exported_contact_truth":ms[0]["truth"]["contact_truth"],"exported_candidate_source_rows":ms[0]["candidates"][0]["source_global_rows"],"integrity":q["source_integrity"],"qualification":q["qualification"]["qualification"],"physical_reuse":rr["physical_reuse"]})
  # Quaternion sign invariance at the boundary q[0,0] == 0.
  t=np.linspace(0,1,30);angle=np.linspace(0,.3,30);q=np.c_[np.zeros(30),np.cos(angle),np.sin(angle),np.zeros(30)]
  pos=np.c_[t,np.zeros((30,2))];f=np.zeros((30,3));torque=f.copy()
  A,B,_=contact.features(t,np.c_[pos,q],f,torque);A2,B2,_=contact.features(t,np.c_[pos,-q],f,torque)
  delta=float(np.max(np.abs(A-A2)));assert delta>0
  record(findings,"C11","Equivalent quaternion signs yield different v0.3 features when first component is zero",{"max_abs_A_difference":delta,"max_abs_B_difference":float(np.max(np.abs(B-B2))),"orientations":"q and -q"})
  # Gap allowed in 30-row fixed prefix despite same total duration; report as assumption, not violation of declared duration.
  tgap=np.r_[np.linspace(0,.05,15),np.linspace(.95,1,15)];_,_,cand=contact.features(tgap,np.c_[pos,q],f,torque)
  assert max(np.diff(tgap))>.89
  record(findings,"C12","Fixed-prefix duration check alone cannot establish temporally dense observation",{"max_gap_s":float(max(np.diff(tgap))),"duration_s":float(tgap[-1]-tgap[0]),"candidate_count":len(cand),"classification":"assumption, no declared max-gap guarantee"})
  # Approximate orthogonality accepts a scaled axis, for which transpose is not actual inverse.
  T=np.eye(4);T[0,0]=1.000004;geometry.validate(T);back=geometry.transform(geometry.inverse(T),geometry.transform(T,np.array([1.,0.,0.])))
  err=float(abs(back[0]-1));assert err>1e-8
  record(findings,"C13","Default relative tolerance in SE(3) validator accepts a non-rotation",{"R00":float(T[0,0]),"roundtrip_abs_error":err,"declared_atol":1e-8})
  # Numeric arithmetic outside manageable domain can produce nonfinite outputs from finite inputs.
  T=np.eye(4);T[0,3]=1e308
  with warnings.catch_warnings():
   warnings.simplefilter("ignore",RuntimeWarning);out=geometry.transform(T,[1e308,0.,0.])
  assert not np.isfinite(out).all()
  record(findings,"C14","Finite transform inputs do not guarantee finite transformed outputs",{"input_translation":1e308,"input_x":1e308,"output_x":"inf"})
  # Physical uncertainty does not compose into result; observable != suitable at any precision.
  g=geometry.FrameGraph()
  for parent,child in (("a","b"),("b","c")):g.add(geometry.Edge(parent,child,np.eye(4),"e"+child,"r","m","measured_calibration",0,1,1.,1.))
  z=g.resolve("a","c","r",.5);assert z["status"]=="OBSERVABLE" and "translation_error_bound_m" not in z
  record(findings,"C15","Frame path reports observability without composed uncertainty",{"per_edge_translation_bound_m":1.,"per_edge_rotation_bound_rad":1.,"hops":2,"status":z["status"],"result_fields":sorted(z),"classification":"missing precision contract; not action authorization"})
  # Range budget only accounts for successful reads. Fake malformed response returns n+1 bytes.
  class Response:
   status=206;headers={"Content-Range":"bytes 0-3/10"}
   def __enter__(self):return self
   def __exit__(self,*a):return False
   def read(self,n):physical[0]+=n;return b"x"*n
  rf=rangezip.RangeFile(size=10,cap=4);physical=[0]
  with patch.object(rf.https,"open",return_value=Response()):
   for _ in range(3):denied(lambda:rf.read(4))
  assert physical[0]==15 and rf.received==0
  record(findings,"C16","Range transfer budget is successful-byte accounting, not a hard received-byte budget on rejected responses",{"configured_cap_bytes":4,"mock_response_bytes":physical[0],"accounted_bytes":rf.received,"requests_accounted":rf.requests})
  # v0.1 JSON duplicate fields: JSON.parse last-value wins; no evidence of previous duplicate.
  js="const b=require("+json.dumps(str(R/"prototype/bridge.js"))+");let x=b.normalize('{\"ts_s\":0,\"held\":false,\"held\":true}', 'jsonl');console.log(JSON.stringify(x.samples[0]));"
  result=json.loads(subprocess.check_output(["node","-e",js],text=True));assert result["held"] is True
  record(findings,"C17","v0.1 duplicate JSON property is silently resolved last-wins",{"input":"held=false, held=true","observed_held":result["held"]})
  # Failed transaction after filesystem publication creates an orphan. Real SQLite trigger, no production file mutation.
  cf=core.Catalog(p/"txn");m0,a0=cc.get(cc.list()[0]["id"],True);m0["source_episode"]="transaction_failure"
  with cf.db() as db:db.execute("CREATE TRIGGER reject_insert BEFORE INSERT ON records BEGIN SELECT RAISE(ABORT, 'injected_failure'); END")
  err=denied(lambda:cf.register(m0,a0));orphans=list((cf.root/"records").glob("*.npz"))
  assert len(orphans)==1 and cf.stats()["records"]==0
  record(findings,"C18","SQLite transaction rollback does not roll back prior filesystem publication",{"injected_error":err,"orphan_npz_count":len(orphans),"catalog_rows":0})
  # Actual standalone v0.3 evaluation accepts a permutation of feature rows without any ID binding.
  if args.evaluate_permutation:
   assert args.contact_normalized
   comparisons={}
   for label in ("original","permuted"):
    dest=p/label;dest.mkdir()
    for f in ("records.json","reassemble_summary.json"):shutil.copy(args.contact_normalized/f,dest/f)
    with np.load(args.contact_normalized/"features.npz") as ar:
     av,bv=ar["A"],ar["B"]
    if label=="permuted":av,bv=np.roll(av,1,axis=0),np.roll(bv,1,axis=0)
    np.savez_compressed(dest/"features.npz",A=av,B=bv)
    subprocess.run([sys.executable,str(R/"contact_v03/evaluate.py"),str(dest)],check=True,stdout=subprocess.DEVNULL,env=dict(os.environ,OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1"))
    output=json.loads((dest/"evaluation.json").read_bytes())
    comparisons[label]={k:{f:v[f] for f in ("status","macro_balanced_accuracy","delta","fitted_models")} for k,v in output.items()}
   assert comparisons["original"]!=comparisons["permuted"]
   record(findings,"C19","Actual v0.3 feature rows may be permuted independently of IDs/labels and still evaluated as full input",{"records":len(av),"permutation":"one-row cyclic shift of A and B, IDs unchanged","results":comparisons})
  # Independent bounded chart oracle, all mask bit patterns on small stream.
  cc=core.Catalog(p/"chart");core.load_preview(cc,R/"product_v05/demo/previews.json");mc,ac=cc.get(cc.list()[0]["id"],True);k=next(iter(mc["channels"]));checks=0
  # 64 patterns on 6 rows; intentional synthetic examples
  for pat in itertools.product((False,True),repeat=6):
   aa={key:np.repeat(v[:1],6,axis=0) for key,v in ac.items()};aa["time_s"]=np.arange(6,dtype=float);aa["source_row"]=np.arange(6,dtype=np.int64)
   x=aa[k+"__value"];mask=aa[k+"__valid"];mask[:,0]=pat;x[:,0]=np.where(pat,np.arange(6),np.nan)
   mc["source_episode"]="chart_"+''.join(map(lambda b:str(int(b)),pat));mc["candidates"]=[]
   ii,_=cc.register(mc,aa);chart_oracle(aa,k,core.chart(cc,ii,k));checks+=1
  proofs["chart_exhaustive_small"]=dict(mask_patterns=checks,rows=6,axes=1)
 proofs["actual_corpus"]=audit_corpus(args.catalog)
 result={"base_commit":"bc66ce2ba2c16132694b28fe09e05e0e4e61705c","counterexamples":findings,"bounded_checks":proofs,"counterexample_count":len(findings),"physical_transfer":"NOT_PROVEN"}
 args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
 print(json.dumps({"counterexamples":[f["id"] for f in findings],"bounded_checks":proofs},ensure_ascii=False,indent=2))
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("--raw",type=pathlib.Path,required=True);p.add_argument("--catalog",type=pathlib.Path,required=True);p.add_argument("--contact-raw",type=pathlib.Path);p.add_argument("--contact-normalized",type=pathlib.Path);p.add_argument("--out",type=pathlib.Path,required=True);p.add_argument("--evaluate-permutation",action="store_true");main(p.parse_args())
