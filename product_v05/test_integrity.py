"""v0.5.1 counterexamples and independent actual-source checks.

Set BROWN_RAW to the original pinned v0.2 files and BROWN_V02_ACTUAL to
a freshly ingested catalog. The raw-data tests intentionally skip when absent.
"""
import copy,csv,io,json,os,pathlib,socket,subprocess,sys,tempfile,time,unittest,urllib.request,zipfile
from collections import Counter
import numpy as np
import pyarrow.parquet as pq
from core import Catalog,chart,checked_npz,export,load_preview,normalize_pair,raw_csv,sha
from qualification import converter,registry

ROOT=pathlib.Path(__file__).resolve().parents[1]
RAW=os.environ.get("BROWN_RAW")
ACTUAL=os.environ.get("BROWN_V02_ACTUAL") or os.environ.get("BROWN_ACTUAL")
DEMO=ROOT/"product_v05"/"demo"/"previews.json"
ID="omx_pick_place_300_train_003"
FEATURE="arm_joint_position";TARGET="command_joint_position"
def pinned(eid):return next(s for s in registry()[0].values() if s["id"]==eid)
def fixture(eid=ID):
 mod,_=converter();s=pinned(eid);raw=(pathlib.Path(RAW)/s["file"]).read_bytes()
 assert sha(raw)==s["sha256"]
 e=mod.nad(mod.read_nad_csv(raw),s)
 with tempfile.TemporaryDirectory() as td:
  p=pathlib.Path(td);mod.write(e,mod.motion_candidates(e)[1],p)
  j=json.loads((p/(eid+".json")).read_text(encoding="utf-8"));a=checked_npz((p/(eid+".npz")).read_bytes())
 return j,a,raw
def unpack(path):
 with zipfile.ZipFile(path) as z:
  man=json.loads(z.read("manifest.json"));b=z.read("data.parquet");assert sha(b)==man["data_sha256"]
  return man,pq.read_table(io.BytesIO(b)),[json.loads(x) for x in z.read("records.jsonl").splitlines()]
def variants(j,a):
 """Five exact reviewer counterexamples plus five additional attacks."""
 for name in ("command_offset","row_offset","unit_typo","unit_blank","truncate","time_offset","valid_mask","field_order","role_change","source_split","candidate_change"):
  jj=copy.deepcopy(j);aa={k:v.copy() for k,v in a.items()}
  if name=="command_offset":aa[TARGET+"__value"][0,0]+=.25
  elif name=="row_offset":aa["source_row"]+=1000
  elif name in ("unit_typo","unit_blank"):jj["channels"][TARGET]["unit"]="rda" if name=="unit_typo" else ""
  elif name=="truncate":aa={k:v[:2].copy() for k,v in aa.items()};jj["n"]=2;jj["candidates"]=[]
  elif name=="time_offset":aa["time_s"]+=1
  elif name=="valid_mask":aa[TARGET+"__valid"][0,0]=False;aa[TARGET+"__value"][0,0]=np.nan
  elif name=="field_order":jj["channels"][TARGET]["fields"].reverse()
  elif name=="role_change":jj["channels"]["payload_weight_label"]["role"]="measured"
  elif name=="source_split":jj["source"]["split"]="test"
  elif name=="candidate_change":jj["candidates"]=[]
  yield name,jj,aa
class LocalTests(unittest.TestCase):
 def setUp(self):
  self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup);self.p=pathlib.Path(self.t.name);self.c=Catalog(self.p/"db")
 def test_missing_input_and_pairs_fail(self):
  self.assertTrue(self.c.ingest_dir(self.p/"no")["failed"])
  p=self.p/"records";p.mkdir();(p/"only.json").write_text("{}");(p/"other.npz").write_bytes(b"x")
  d=self.c.ingest_dir(p);self.assertEqual(len(d["failed"]),2)
  (p/"summary.json").write_text(json.dumps({"episodes":[{"episode_id":"absent_both"}],"failures":[]}))
  d=self.c.ingest_dir(p);self.assertTrue(any(x["file"]=="absent_both" for x in d["failed"]))
 def test_unsigned_reversed_time_is_invalid(self):
  load_preview(self.c,DEMO)
  m,a=self.c.get(self.c.list()[0]["id"],True)
  a["time_s"]=np.arange(len(a["time_s"]),dtype=np.uint64)[::-1]
  with self.assertRaisesRegex(ValueError,"time axis"):self.c.register(m,a)
 def test_audit_limited_to_verified_recording_groups(self):
  report=self.p/"관측 보고서.json"
  report.write_text(json.dumps({"frame_queries":{"one":"UNKNOWN"}}),encoding="utf-8")
  self.c.set_audit(report)
  m=dict(recording_group="REASSEMBLE:recording_name:one",source_integrity="source_bytes_checked")
  self.assertEqual(self.c.audit([m])["status"],"BLOCKED")
  self.assertEqual(self.c.audit([m,dict(m,recording_group="other")])["status"],"UNKNOWN")
  self.assertEqual(self.c.audit([dict(m,source_integrity="source_claim_only")])["status"],"UNKNOWN")
  load_preview(self.c,DEMO)
  dest=self.p/"preview.zip";man=export(self.c,[self.c.list()[0]["id"]],dest)
  self.assertEqual(man["missing_splits"],["test","train","validation"])
  with zipfile.ZipFile(dest) as z:
   self.assertEqual(json.loads(z.read("observability.json"))["status"],"UNKNOWN")
   self.assertNotIn(b"\r",z.read("records.jsonl"))
 def test_filtered_pages_match_catalog_without_reloading_all_records(self):
  load_preview(self.c,DEMO);records=self.c.list()
  pages=[self.c.page("",{},i,2) for i in range(3)]
  self.assertEqual([r["id"] for p in pages for r in p["items"]],[r["id"] for r in records])
  self.assertTrue(all(p["total"]==5 for p in pages))
  item=records[0]
  self.assertEqual(self.c.page(item["source_episode"].upper(),{"signature":item["signature"]},0,2)["total"],1)
  self.assertEqual(self.c.page("%",{},0,2)["total"],0)
 def test_csv_physical_line_spans(self):
  mod,_=converter()
  df=mod.read_nad_csv(b'timestamp,x\n0,"hello\nworld"\n\n1,2\n')
  np.testing.assert_array_equal(df.attrs["source_line_start"],[2,5]);np.testing.assert_array_equal(df.attrs["source_line_end"],[3,5])
  with self.assertRaises(ValueError):mod.read_nad_csv(b'timestamp,x\n0,1,2\n')
 def test_untrusted_proof_cannot_promote_preview(self):
  load_preview(self.c,DEMO);m,a=self.c.get(self.c.list()[0]["id"],True)
  m["qualification"]={"qualification":"verified_replay","role_status":"verified_mapping"}
  i,_=self.c.register(m,a);m,_=self.c.get(i)
  self.assertEqual(m["qualification"]["qualification"],"inspection_only")
  self.assertEqual(m["split"],"unassigned")
 def test_connection_file_is_releasable(self):
  self.c.list();self.c.stats()
  db=self.c.root/"catalog.sqlite";dst=db.with_suffix(".moved");db.rename(dst);dst.rename(db)
 def test_server_starts_with_cp949_redirect(self):
  with socket.socket() as sock:sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
  with open(self.p/"서버.log","wb") as log:
   p=subprocess.Popen([sys.executable,str(ROOT/"product_v05"/"cli.py"),"--store",str(self.p/"한글작업공간"),"serve","--port",str(port),"--demo"],env=dict(os.environ,PYTHONIOENCODING="cp949"),stdout=log,stderr=log)
   try:
    for _ in range(60):
     if p.poll() is not None:raise AssertionError("server exited")
     try:
      with urllib.request.urlopen("http://127.0.0.1:"+str(port)+"/api/stats",timeout=.3) as r:self.assertEqual(json.load(r)["stats"]["records"],5)
      break
     except (OSError,urllib.error.URLError):time.sleep(.1)
    else:self.fail("server startup timed out")
   finally:p.terminate();p.wait(timeout=10)
 def test_chart_preserves_hidden_gap_and_peak(self):
  # Deliberate synthetic visualization fixture, not empirical robot result.
  load_preview(self.c,DEMO);m,a=self.c.get(next(x["id"] for x in self.c.list() if x["robot"]=="omx"),True)
  n=751;new={"time_s":np.arange(n)/100,"source_row":np.arange(2,n+2,dtype=np.int64)}
  for k,c in m["channels"].items():
   v=np.repeat(a[k+"__value"][:1],n,axis=0);new[k+"__value"]=v;new[k+"__valid"]=np.isfinite(v)
  k=FEATURE;old=set(np.unique(np.linspace(0,n-1,300,dtype=int)));omitted=next(i for i in range(1,n-1) if i not in old);peak=next(i for i in range(omitted+1,n-1) if i not in old)
  new[k+"__value"][:,0]=0;new[k+"__valid"][:,0]=True;new[k+"__value"][omitted,0]=np.nan;new[k+"__valid"][omitted,0]=False;new[k+"__value"][peak,0]=999
  m["source_episode"]="chart_fixture";i,_=self.c.register(m,new);d=chart(self.c,i,k);self.assertEqual(d["masked_cells"],1);self.assertIn(omitted,d["source_samples"]);self.assertIn(peak,d["source_samples"]);self.assertEqual(d["values"][d["source_samples"].index(peak)][0],999)
  self.assertIsNone(d["values"][d["source_samples"].index(omitted)][0]);self.assertTrue(d["break_before"][d["source_samples"].index(omitted)+1][0]);z=chart(self.c,i,k,start=omitted,end=peak+1)
  self.assertEqual(z["source_samples"],list(range(omitted,peak+1)))
  with self.assertRaises(ValueError):chart(self.c,i,k,start=100,end=2)
 @unittest.skipUnless(RAW,"pinned actual source unavailable")
 def test_no_role_promotion_by_wrong_declaration(self):
  j,a,raw=fixture()
  with self.assertRaisesRegex(ValueError,"different robot/force semantics"):raw_csv(self.c,raw,"omx","measured","input.csv")
  # Unknown bytes: the declaration stays inspectable but cannot become measured truth.
  other=raw+b"\n";i,_=raw_csv(self.c,other,"omx","measured","input.csv");m,_=self.c.get(i,True)
  self.assertEqual(m["qualification"]["qualification"],"inspection_only")
  p=self.p/"inspection.zip";export(self.c,[i],p);_,t,_=unpack(p);rows=t.filter(__import__("pyarrow").compute.equal(t["channel"],"tool_force"))
  self.assertEqual(set(rows["role"].to_pylist()),{"unverified"});self.assertEqual(set(rows["declared_role"].to_pylist()),{"measured"})
  with self.assertRaises(ValueError):export(self.c,[i],p,"command_supervision",FEATURE,TARGET)
 @unittest.skipUnless(RAW,"pinned actual source unavailable")
 def test_verified_original_and_counterexamples(self):
  j,a,raw=fixture();m,v=normalize_pair(j,a,source_root=RAW);i,_=self.c.register(m,v,source_root=RAW)
  m,v=self.c.get(i,True);self.assertEqual(m["qualification"]["qualification"],"verified_replay")
  p=self.p/"ok.zip";r=export(self.c,[i],p,"command_supervision",FEATURE,TARGET);self.assertEqual(r["rows"],751)
  _,tab,meta=unpack(p);self.assertEqual(tab["source_row"][0].as_py(),2)
  # Independent csv module (not approved converter) validates actual target values.
  original=list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
  for k,fields in (("observation",["pos"+str(x) for x in range(1,5)]),("target",["goal_pos"+str(x) for x in range(1,6)])):
   expected=np.array([[float(r[f]) for f in fields] for r in original])
   np.testing.assert_allclose(np.array(tab[k].to_pylist()),expected,rtol=1e-12,atol=1e-12)
  report={}
  for name,jj,aa in variants(j,a):
   c=Catalog(self.p/name)
   with self.subTest(name=name):
    with self.assertRaises(ValueError) as err:
     m,v=normalize_pair(jj,aa,source_root=RAW);i,_=c.register(m,v,source_root=RAW);export(c,[i],self.p/(name+".zip"),"command_supervision",FEATURE,TARGET)
    report[name]=str(err.exception)
    self.assertFalse((self.p/(name+".zip")).exists())
  print("REGRESSION_COUNTEREXAMPLES",json.dumps(report,ensure_ascii=False,sort_keys=True))
 @unittest.skipUnless(RAW,"pinned actual source unavailable")
 def test_replay_evidence_expiry_and_artifact_corruption(self):
  j,a,_=fixture();m,v=normalize_pair(j,a,source_root=RAW);i,_=self.c.register(m,v,source_root=RAW)
  with self.c.db() as db:
   p=json.loads(db.execute("SELECT evidence FROM replay_evidence WHERE id=?",(i,)).fetchone()[0]);p["version"]="obsolete";db.execute("UPDATE replay_evidence SET evidence=? WHERE id=?",(json.dumps(p),i))
  with self.assertRaises(ValueError):export(self.c,[i],self.p/"expired.zip","command_supervision",FEATURE,TARGET)
  self.c.register(m,v,source_root=RAW)
  from core import encode_npz
  v[TARGET+"__value"][0,0]+=.01;(self.c.root/"records"/(i+".npz")).write_bytes(encode_npz(v))
  with self.assertRaisesRegex(ValueError,"canonical record hash mismatch"):export(self.c,[i],self.p/"corrupt.zip","command_supervision",FEATURE,TARGET)
  self.assertFalse((self.p/"corrupt.zip").exists())
 @unittest.skipUnless(RAW,"pinned actual source unavailable")
 def test_existing_v05_not_grandfathered_and_reingest_upgrades(self):
  j,a,_=fixture("omx_pick_place_300_test_001")
  m,v=normalize_pair(j,a,source_root=RAW);i,_=self.c.register(m,v) # old path: bytes checked but no replay proof
  with self.c.db() as db:
   old=json.loads(db.execute("SELECT metadata FROM records WHERE id=?",(i,)).fetchone()[0]);old["split"]="train";db.execute("UPDATE records SET metadata=? WHERE id=?",(json.dumps(old),i))
  m,_=self.c.get(i,True);self.assertEqual(m["split"],"test");self.assertEqual(m["qualification"]["qualification"],"inspection_only")
  with self.assertRaises(ValueError):export(self.c,[i],self.p/"bad.zip","command_supervision",FEATURE,TARGET)
  # Even a forged caller-provided "verified" metadata field cannot help.
  m["qualification"]={"qualification":"verified_replay","role_status":"verified_mapping"};self.c.register(m,v)
  self.assertEqual(self.c.get(i)[0]["qualification"]["qualification"],"inspection_only")
  m,v=normalize_pair(j,a,source_root=RAW);ii,added=self.c.register(m,v,source_root=RAW);self.assertEqual(i,ii);self.assertFalse(added)
  self.assertEqual(self.c.get(i)[0]["qualification"]["qualification"],"verified_replay")
  r=export(self.c,[i],self.p/"ok.zip","command_supervision",FEATURE,TARGET);self.assertEqual(set(r["rows_per_split"]),{"test"})
 @unittest.skipUnless(RAW,"pinned actual source unavailable")
 def test_unknown_source_with_matching_hash_does_not_qualify(self):
  j,a,raw=fixture();raw+=b"\n";p=self.p/"raw";p.mkdir();j["source"]["sha256"]=sha(raw);(p/j["source"]["file"]).write_bytes(raw)
  m,v=normalize_pair(j,a,source_root=p);i,_=self.c.register(m,v,source_root=p)
  self.assertEqual(self.c.get(i)[0]["qualification"]["qualification"],"inspection_only")
  self.assertEqual(self.c.get(i)[0]["split"],"unassigned")
  with self.assertRaises(ValueError):export(self.c,[i],self.p/"bad.zip","command_supervision",FEATURE,TARGET)
@unittest.skipUnless(ACTUAL and RAW,"actual NAD and ALOHA pilot unavailable")
class CorpusTests(unittest.TestCase):
 def test_all_source_splits_and_independent_force_masks(self):
  c=Catalog(ACTUAL);rows=[m for m in c.list() if m["source_schema"]=="brown-project.experience.v0.2" and m["scope"]=="episode"];s=c.stats(rows);self.assertEqual((s["records"],s["source_checked"],s["replay_verified"],s["synchronous_rows"]),(178,178,128,130839))
  counts=Counter();moves=Counter();groups={}
  for m in rows:
   m,a=c.get(m["id"],True);sp=pinned(m["source_metadata"]["id"]);self.assertEqual(m["split"],sp["split"])
   groups.setdefault(m["recording_group"],set()).add(m["split"]);old=int(sha(m["recording_group"].encode())[:8],16)%10;old="test" if old==0 else "validation" if old==1 else "train";moves[(sp["split"],old,m["split"])]+=1
   if m["robot"]=="aloha":self.assertEqual(m["qualification"]["qualification"],"inspection_only");continue
   self.assertEqual(m["qualification"]["qualification"],"verified_replay")
   raw=(pathlib.Path(RAW)/sp["file"]).read_bytes();self.assertEqual(sha(raw),sp["sha256"]);rows=list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
   key={"payload":"payload_weight_label","measured":"tool_force","missing":"unavailable_force"}[sp["kind"]]
   vals=np.array([[float(r["force_"+k]) for k in "xyz"] for r in rows]);valid=np.isfinite(vals)&(vals!=-999)
   if sp["kind"]=="missing":valid[:]=False
   np.testing.assert_array_equal(a[key+"__valid"],valid)
   np.testing.assert_allclose(a[key+"__value"][valid],vals[valid],rtol=1e-12,atol=1e-12)
   counts["force_cells"]+=valid.size;counts["invalid"]+=(~valid).sum()
   if m["robot"]=="omx":
    q=a["reserved_gripper_force__valid"];self.assertFalse(q.any());counts["force_cells"]+=q.size;counts["invalid"]+=q.size
  self.assertTrue(all(len(v)==1 for v in groups.values()));self.assertEqual(int(counts["force_cells"]),444708);self.assertEqual(int(counts["invalid"]),371839)
  print("CORPUS_SPLITS",json.dumps({"|".join(k):v for k,v in sorted(moves.items())}))
  print("INDEPENDENT_MASKS",json.dumps({k:int(v) for k,v in counts.items()}))
 def test_real_omx_full_export(self):
  c=Catalog(ACTUAL);ms=[m for m in c.list() if m["robot"]=="omx" and m["source_metadata"]["kind"]=="payload"]
  self.assertEqual(len(ms),60)
  with tempfile.TemporaryDirectory() as td:
   p=pathlib.Path(td)/"full.zip";r=export(c,[m["id"] for m in ms],p,"command_supervision",FEATURE,TARGET)
   man,t,meta=unpack(p);self.assertEqual(r["rows"],49725);self.assertEqual(r["rows"],t.num_rows)
   for row in meta:self.assertEqual(row["split"],row["source_metadata"]["split"])
   for row in t.select(["record_id","split"]).to_pylist():self.assertEqual(row["split"],next(m["split"] for m in meta if m["id"]==row["record_id"]))
   print("FULL_OMX_EXPORT",json.dumps(man,sort_keys=True))
if __name__=="__main__":unittest.main()
