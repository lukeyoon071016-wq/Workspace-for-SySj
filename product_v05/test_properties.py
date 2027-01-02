"""Property regressions; synthetic pinned fixtures are test-only, not physical evidence."""
import copy,csv,io,itertools,json,os,pathlib,random,socket,subprocess,sys,tempfile,time,unittest,urllib.request,zipfile
from unittest.mock import patch
import numpy as np
import pyarrow.parquet as pq
import core,qualification
ROOT=pathlib.Path(__file__).resolve().parents[1];F="arm_joint_position";T="command_joint_position"
def unpack(p):
 with zipfile.ZipFile(p) as z:
  m=json.loads(z.read("manifest.json"));b=z.read("data.parquet");j=z.read("records.jsonl");assert core.sha(b)==m["data_sha256"] and core.sha(j)==m["metadata_sha256"]
  return m,pq.read_table(io.BytesIO(b)),[json.loads(s) for s in j.splitlines()]
def copies(a):return {k:v.copy() for k,v in a.items()}
def nad_source(root,seed):
 r=random.Random(seed);robot=("omx","so101","franka")[seed%3];kind=("payload","measured","missing")[seed//3%3] if robot=="omx" else "payload";w={"omx":5,"so101":6,"franka":7}[robot];num=lambda p:[p+str(i+1) for i in range(w)]
 cols=["timestamp"]+num("pos")+num("vel")
 if robot=="franka":cols+=sum([num(x) for x in ("cmd_pos","vel_d","tau_d","tau","tau_ext","motor_pos","motor_vel")],[])+["gripper_width","lifting"]+["torque_ext_"+x for x in "xyz"]
 else:
  cols+=sum([num(x) for x in ("goal_pos","current","temp","volts","pwm" if robot=="omx" else "load")],[])
  if robot=="omx":cols+=["aperture","goal_aperture"]+["force_gripper_"+x for x in "xyz"]
 cols+=["force_"+x for x in "xyz"];b=io.StringIO(newline="");wr=csv.writer(b);wr.writerow(cols)
 for i in range(10+seed%13):
  vals=[round(seed+i*.025,6)]+[round(r.uniform(-2,3),6) for _ in cols[1:]]
  if i%4==0:vals[cols.index("force_x")]=-999
  if i%5==1:vals[cols.index("pos1")]=""
  if i%7==0:vals[cols.index("goal_pos1" if robot!="franka" else "cmd_pos1")]=""
  wr.writerow(vals)
 raw=b.getvalue().encode();name=f"generated_{seed}.csv";(root/name).write_bytes(raw)
 return dict(id=name[:-4],robot=robot,kind=kind,task="generated",mass_g=100+seed,split=("train","validation","test")[seed//3%3],source_path=name,file=name,revision="synthetic-test-only",license="test-fixture",sha256=core.sha(raw),status="acquired")
def fixture(raw,s):
 mod,_=qualification.converter();e=mod.nad(mod.read_nad_csv(raw/s["file"]),s)
 with tempfile.TemporaryDirectory() as td:
  p=pathlib.Path(td);mod.write(e,mod.motion_candidates(e)[1],p);return json.loads((p/(s["id"]+".json")).read_bytes()),core.checked_npz((p/(s["id"]+".npz")).read_bytes())
def mutations(j,a,seed):
 r=random.Random(seed)
 for name in ("command","row","unit_typo","unit_blank","truncate","time","mask","fields","role","split","candidate","frame","dtype","source_id","source_sha","episode"):
  d=copy.deepcopy(j);v=copies(a);x=v[T+"__value"];valid=np.argwhere(v[T+"__valid"]);i,k=valid[r.randrange(len(valid))]
  if name=="command":x[i,k]+=.125
  elif name=="row":v["source_row"]+=r.randrange(1,100)
  elif name=="unit_typo":d["channels"][T]["unit"]="rda"
  elif name=="unit_blank":d["channels"][T]["unit"]=""
  elif name=="truncate":v={k:x[:2].copy() for k,x in v.items()};d["n"]=2;d["candidates"]=[]
  elif name=="time":v["time_s"]+=.25
  elif name=="mask":v[T+"__valid"][i,k]=False;x[i,k]=np.nan
  elif name=="fields":d["channels"][T]["fields"].reverse()
  elif name=="role":d["channels"][T]["role"]="measured"
  elif name=="split":d["source"]["split"]="test" if d["source"]["split"]!="test" else "train"
  elif name=="candidate":d["candidates"]=[] if d["candidates"] else [{"start_sample":0,"end_sample":1}]
  elif name=="frame":d["channels"][T]["frame"]="wrong-frame"
  elif name=="dtype":v[T+"__value"]=x.astype(np.float32)
  elif name=="source_id":d["source"]["id"]+="x"
  elif name=="source_sha":d["source"]["sha256"]="0"*64
  else:d["episode_id"]+="wrong"
  yield name,d,v
class ReplayProperties(unittest.TestCase):
 def test_missing_archive_and_unregistered_metadata(self):
  j,a=fixture(self.raw,self.specs[0]);m,a=core.normalize_pair(j,a)
  bad=copy.deepcopy(m);bad["source_metadata"]["certified_success"]=True
  with self.assertRaises(ValueError):self.c.register(bad,a,source_root=self.raw)
  i,_=self.c.register(m,a,source_root=self.raw)
  self.assertEqual(self.c.stats()["replay_verified"],1)
  (self.c.root/"records"/(i+".npz")).unlink()
  self.assertFalse(core.supervision_options([self.c.get(i)[0]])["eligible"])
  self.assertEqual(self.c.stats()["replay_verified"],0)
  self.assertEqual(self.c.page("",{},0,1)["items"][0]["qualification"]["qualification"],"inspection_only")
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory();cls.raw=pathlib.Path(cls.tmp.name)/"raw";cls.raw.mkdir();cls.specs=[nad_source(cls.raw,i) for i in range(18)];p=cls.raw/"registry.json";p.write_text(json.dumps(cls.specs));cls.patcher=patch.object(qualification,"REGISTRY",p);cls.patcher.start();qualification.registry.cache_clear();cls.addClassCleanup(cls.tmp.cleanup);cls.addClassCleanup(qualification.registry.cache_clear);cls.addClassCleanup(cls.patcher.stop)
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.p=pathlib.Path(self.tmp.name);self.c=core.Catalog(self.p/"db")
 def test_P17_replay_corrupt_fields_rejected_across_robots_splits_masks(self):
  for seed,s in enumerate(self.specs):
   j,a=fixture(self.raw,s);m,v=core.normalize_pair(j,a,source_root=self.raw);i,_=self.c.register(m,v,source_root=self.raw);self.assertEqual(self.c.get(i)[0]["split"],s["split"]);p=self.p/f"ok-{seed}.zip";core.export(self.c,[i],p,"command_supervision",F,T);man,t,_=unpack(p)
   rows=list(csv.DictReader(io.StringIO((self.raw/s["file"]).read_text())));ff=j["channels"][F]["fields"];tf=j["channels"][T]["fields"];ok=[r for r in rows if all(r[k]!="" for k in ff+tf)]
   self.assertEqual(man["rows"]+man["excluded_rows"],len(rows));self.assertEqual(t["source_row"].to_pylist(),[k+2 for k,r in enumerate(rows) if all(r[f]!="" for f in ff+tf)]);np.testing.assert_allclose(t["observation"].to_pylist(),[[float(r[k]) for k in ff] for r in ok],rtol=1e-12,atol=1e-12);np.testing.assert_allclose(t["target"].to_pylist(),[[float(r[k]) for k in tf] for r in ok],rtol=1e-12,atol=1e-12);self.assertEqual(set(t["split"].to_pylist()),{s["split"]})
   for name,jj,av in mutations(j,a,seed):
    with self.subTest(seed=seed,robot=s["robot"],mutation=name):
     dst=self.p/"blocked.zip";dst.write_bytes(b"previous");bad=core.Catalog(self.p/f"bad_{seed}_{name}")
     with self.assertRaises(ValueError):
      m,v=core.normalize_pair(jj,av,source_root=self.raw);ii,_=bad.register(m,v,source_root=self.raw);core.export(bad,[ii],dst,"command_supervision",F,T)
     self.assertEqual(dst.read_bytes(),b"previous");self.assertEqual(bad.stats()["replay_verified"],0)
 def test_P18_replay_gate_every_combination(self):
  j,a=fixture(self.raw,self.specs[0]);m,a=core.normalize_pair(j,a,source_root=self.raw);i,_=self.c.register(m,a,source_root=self.raw);m,_=self.c.get(i,True);p=m["qualification"];d=m["artifact_sha256"]
  changes=[("p","version","bad"),("p","artifact_sha256","0"*64),("p","registry_sha256","0"*64),("p","converter_sha256","0"*64),("p","qualification","inspection_only"),("m","source_integrity","source_claim_only"),("m","scope","preview"),("m","dataset","other"),("p","source_sha256","0"*64),("p","source_id","wrong"),("p","source_split","test"),("m","source_metadata",dict(m["source_metadata"],split="test")),("p","rows",p["rows"]+1),("p","role_status","unverified_declaration")]
  for bits in itertools.product((False,True),repeat=14):
   mm=dict(m);pp=dict(p)
   for flag,(where,k,v) in zip(bits,changes):
    if flag:(pp if where=="p" else mm)[k]=v
   self.assertEqual(core.effective(mm,d,pp)["qualification"]["qualification"]=="verified_replay",not any(bits),str(bits))
 def test_P19_evidence_lifecycle(self):
  for s in self.specs[::2]:
   j,a=fixture(self.raw,s);m,v=core.normalize_pair(j,a,source_root=self.raw);m["qualification"]={"qualification":"verified_replay","role_status":"verified_mapping"};i,_=self.c.register(m,v);self.assertEqual(self.c.get(i)[0]["qualification"]["qualification"],"inspection_only");self.assertEqual(self.c.register(m,v,source_root=self.raw),(i,False));q=self.c.get(i)[0];self.assertEqual(q["qualification"]["qualification"],"verified_replay")
   for k in ("version","artifact_sha256","registry_sha256","converter_sha256","source_id","role_status"):
    e=dict(q["qualification"],**{k:"wrong"})
    with self.c.db() as db:db.execute("UPDATE replay_evidence SET evidence=? WHERE id=?",(core.canonical(e),i))
    self.assertEqual(self.c.get(i)[0]["qualification"]["qualification"],"inspection_only")
    with self.assertRaises(ValueError):core.export(self.c,[i],self.p/"expired.zip","command_supervision",F,T)
    self.c.register(m,v,source_root=self.raw)
   x=copies(v);z=x[T+"__value"];z[tuple(np.argwhere(np.isfinite(z))[0])]+=.125;f=self.c.root/"records"/(i+".npz");before=f.read_bytes();f.write_bytes(core.encode_npz(x))
   with self.assertRaises(ValueError):core.export(self.c,[i],self.p/"bad.zip","command_supervision",F,T)
   f.write_bytes(before);self.assertTrue(core.supervision_options([self.c.get(i,True)[0]])["eligible"])
 def test_P20_user_roles_and_unknown_hash(self):
  for s in self.specs[::3]:
   raw=(self.raw/s["file"]).read_bytes();robot=s["robot"];kind=s["kind"]
   for wrong in {"payload","measured","missing"}-{kind}:
    with self.assertRaises(ValueError):core.raw_csv(self.c,raw,robot,wrong,"raw.csv")
   i,_=core.raw_csv(self.c,raw,robot,kind,"raw.csv");self.assertEqual(self.c.get(i)[0]["qualification"]["qualification"],"inspection_only")
   p=self.p/f"experience-{i}.zip";core.export(self.c,[i],p);_,t,_=unpack(p);self.assertEqual(set(t["role"].to_pylist()),{"unverified"});self.assertEqual(set(t["role_status"].to_pylist()),{"unverified_declaration"})
   with self.assertRaises(ValueError):core.export(self.c,[i],self.p/"deny.zip","command_supervision",F,T)
   j,a=fixture(self.raw,s);name="unknown_"+s["file"];new=raw+b"\n";j["source"].update(file=name,source_path=name,sha256=core.sha(new));(self.raw/name).write_bytes(new);m,v=core.normalize_pair(j,a,source_root=self.raw);i,_=self.c.register(m,v,source_root=self.raw);self.assertEqual(self.c.get(i)[0]["split"],"unassigned");self.assertFalse(core.supervision_options([self.c.get(i)[0]])["eligible"])
 def test_P21_mixed_or_unqualified_batch(self):
  ms=[]
  for s in self.specs[:9]:
   j,a=fixture(self.raw,s);m,v=core.normalize_pair(j,a,source_root=self.raw);i,_=self.c.register(m,v,source_root=self.raw);ms.append(self.c.get(i)[0])
  core.load_preview(self.c,ROOT/"product_v05/demo/previews.json");prev=[m for m in self.c.list() if m["scope"]=="preview"];p=self.p/"out.zip";p.write_bytes(b"prior")
  for a,b in list(itertools.combinations(ms,2))+list(itertools.product(ms,prev)):
   if a["signature"]!=b["signature"] or b["scope"]=="preview":
    with self.assertRaises(ValueError):core.export(self.c,[a["id"],b["id"]],p,"command_supervision",F,T)
    self.assertEqual(p.read_bytes(),b"prior")
def generated(seed,n=None,w=None):
 r=np.random.default_rng(seed);n=n or int(r.integers(3,30));w=w or int(r.integers(1,8));mask=r.random((n,w))>.25;v=r.normal(size=(n,w));v[~mask]=np.nan
 m=dict(schema=core.SCHEMA,source_schema="generated-fixture",dataset="property-fixture",robot=("omx","franka","piper")[seed%3],scope="preview",source_episode=f"fixture_{seed:03d}",source_sha256=None,source_path=None,source_integrity="preview_excerpt",lineage_kind="synthetic_row",recording_group=f"group_{seed%5}",task=f"task_{seed%4}",channels={"observed":dict(role="measured",unit="rad",frame="fixture",fields=list(map(str,range(w))),width=w)},source_label=None,candidates=[],truth={"physical_reuse":"blocked"},source_metadata={})
 return m,{"time_s":np.cumsum(r.uniform(.01,.2,n)),"source_row":np.cumsum(r.integers(1,4,n)).astype(np.int64),"observed__value":v,"observed__valid":mask}
class CatalogProperties(unittest.TestCase):
 def test_storage_boundaries(self):
  import sqlite3
  m,a=generated(0);m["source_integrity"]="source_bytes_checked"
  with self.c.db() as db:db.execute("CREATE TRIGGER fail BEFORE INSERT ON records BEGIN SELECT RAISE(ABORT,'fail'); END")
  with self.assertRaises(sqlite3.IntegrityError):self.c.register(m,a)
  self.assertFalse(list((self.c.root/"records").iterdir()))
  with self.c.db() as db:db.execute("DROP TRIGGER fail")
  i,_=self.c.register(m,a)
  self.assertEqual(self.c.stats()["source_checked"],0)
  for path in ("records/"+i+".npz","catalog.sqlite","observability.json"):
   with self.assertRaises(ValueError):core.export(self.c,[i],self.c.root/path)
  self.c.get(i,True)
 def test_export_schema(self):
  for case in ("time","row","frame","fraction","flag"):
   m,a=generated(0,2)
   if case=="time":a["time_s"]=np.array([2**53,2**53+1])
   if case=="row":a["source_row"]=np.array([2**63,2**63+1],dtype=np.uint64)
   if case=="frame":m["channels"]["observed"]["frame"]=3
   if case=="fraction":m["candidates"]=[dict(start_sample=.5,end_sample=1)]
   if case=="flag":m["candidates"]=[dict(start_sample=0,end_sample=1,validity=dict(executable="true"))]
   with self.subTest(case=case),self.assertRaises(ValueError):self.c.register(m,a)
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=pathlib.Path(self.tmp.name);self.c=core.Catalog(self.root/"한글")
 def test_P22_invalid_shape_mask_clock_arrays(self):
  for seed in range(64):
   m,a=generated(seed);n=len(a["time_s"]);i=1+seed%(n-1);self.assertEqual(core.validate(m,a)["samples"],n)
   for op in ("duplicate_t","unsigned_t","unsigned_row","mask","inf","width","extra","missing","reserved"):
    mm=copy.deepcopy(m);v=copies(a)
    if op=="duplicate_t":v["time_s"][i]=v["time_s"][i-1]
    elif op=="unsigned_t":v["time_s"]=np.arange(n,dtype=np.uint64)[::-1]
    elif op=="unsigned_row":v["source_row"]=np.arange(n,dtype=np.uint64)[::-1]
    elif op=="mask":v["observed__valid"][0,0]^=True
    elif op=="inf":v["observed__value"][0,0]=np.inf
    elif op=="width":mm["channels"]["observed"]["width"]+=1
    elif op=="extra":v["extra"]=np.arange(n)
    elif op=="missing":del v["observed__valid"]
    else:mm["channels"]["observed"]["role"]="reserved";v["observed__value"][0,0]=0;v["observed__valid"][0,0]=True
    with self.subTest(seed=seed,op=op),self.assertRaises((ValueError,KeyError)):core.validate(mm,v)
 def test_P23_identity_conflict_and_corruption(self):
  for seed in range(32):
   m,a=generated(seed);i,added=self.c.register(m,a);self.assertTrue(added);p=self.c.root/"records"/(i+".npz");before=p.read_bytes();self.assertEqual(self.c.register(m,copies(a)),(i,False));self.assertEqual(p.read_bytes(),before)
   with self.assertRaises(ValueError):self.c.register(dict(m,task="changed"),a)
   self.assertEqual(p.read_bytes(),before);_,v=self.c.get(i,True)
   for k in a:np.testing.assert_array_equal(a[k],v[k])
   p.write_bytes(b"invalid NPZ")
   with self.assertRaises(Exception):self.c.get(i,True)
   with self.assertRaises(Exception):self.c.register(m,a)
   p.write_bytes(before)
 def test_P24_chart_extrema_gaps_and_ranges(self):
  for seed in range(48):
   r=np.random.default_rng(seed);n=int(r.integers(301,950));w=1+seed%8;m,a=generated(seed,n,w);v=a["observed__value"];mask=a["observed__valid"];v[n//2,0]=1000;v[n//3,0]=-1000;mask[n//2,0]=mask[n//3,0]=True;i,_=self.c.register(m,a)
   for start,end in ((0,n),(int(r.integers(0,10)),n-int(r.integers(0,10))),(n//2-4,n//2+6)):
    with self.subTest(seed=seed,start=start,end=end):
     d=core.chart(self.c,i,"observed",start,end);ix=d["source_samples"];self.assertEqual(ix,sorted(set(ix)));self.assertEqual([ix[0],ix[-1]],[start,end-1]);self.assertEqual(d["masked_cells"],int((~mask[start:end]).sum()))
     for k,pos in enumerate(ix):
      self.assertEqual(d["source_rows"][k],int(a["source_row"][pos]))
      for j in range(min(w,6)):
       self.assertEqual(d["values"][k][j],v[pos,j] if mask[pos,j] else None)
       if k:self.assertEqual(d["break_before"][k][j],not mask[ix[k-1]:pos+1,j].all())
     if end-start<=300:self.assertEqual(ix,list(range(start,end)))
     else:
      chosen=set(ix)
      for b in np.array_split(np.arange(start,end),100):
       for j in range(min(w,6)):
        good=b[mask[b,j]];bad=b[~mask[b,j]]
        if len(good):self.assertIn(int(good[np.argmin(v[good,j])]),chosen);self.assertIn(int(good[np.argmax(v[good,j])]),chosen)
        if len(bad):self.assertTrue(chosen.intersection(map(int,bad)))
 def test_P25_exact_filtered_pages(self):
  for seed in range(51):self.c.register(*generated(seed))
  records=self.c.list();r=random.Random(12)
  for seed in range(80):
   q=r.choice(["","fixture_0","TASK_2","%","missing"]);s=r.choice(records);f={k:s[k] for k in ("robot","dataset","scope","signature") if r.randrange(2)}
   want=[m["id"] for m in records if all(m[k]==v for k,v in f.items()) and q.lower() in " ".join(str(m.get(k) or "") for k in ("source_episode","task","dataset","robot")).lower()]
   size=r.randrange(1,18);got=[]
   for p in range(len(want)//size+2):
    d=self.c.page(q,f,p,size);self.assertEqual(d["total"],len(want));got.extend(m["id"] for m in d["items"])
   self.assertEqual(got,want)
 def test_P26_experience_export_nulls_and_role(self):
  for seed in range(18):
   m,a=generated(seed);i,_=self.c.register(m,a);p=self.root/f"x-{seed}.zip";ref=core.export(self.c,[i,i],p);d,t,meta=unpack(p);self.assertEqual(d,ref);self.assertEqual(d["record_count"],1);self.assertEqual(d["rows_per_split"],{"unassigned":len(a["time_s"])});self.assertEqual(d["masked_scalar_cells"],int((~a["observed__valid"]).sum()))
   for k,row in enumerate(t.to_pylist()):
    self.assertEqual(row["role"],"unverified");self.assertEqual(row["declared_role"],"measured");self.assertEqual(row["valid"],a["observed__valid"][k].tolist());self.assertEqual(row["values"],[float(v) if ok else None for v,ok in zip(a["observed__value"][k],a["observed__valid"][k])])
   self.assertEqual(meta[0]["qualification"]["qualification"],"inspection_only")
 def test_P27_audit_scope(self):
  p=self.root/"audit.json";p.write_text(json.dumps({"frame_queries":{f"r{i}":"UNKNOWN" for i in range(6)}}));self.c.set_audit(p);r=random.Random(16)
  for seed in range(100):
   ms=[dict(recording_group="REASSEMBLE:recording_name:r"+str(r.randrange(8)),source_integrity=r.choice(["source_bytes_checked","source_claim_only"])) for _ in range(r.randrange(1,10))];good=all(x["recording_group"][-1] in "012345" and x["source_integrity"]=="source_bytes_checked" for x in ms);self.assertEqual(self.c.audit(ms)["status"],"BLOCKED" if good else "UNKNOWN");self.assertFalse(self.c.audit(ms)["executable"])
 def test_P28_missing_pairs_and_inventory(self):
  for seed in range(24):
   r=random.Random(seed);p=self.root/f"set{seed}";p.mkdir();required=[f"rec_{i}" for i in range(2+r.randrange(8))]
   for name in required:
    s=r.randrange(3)
    if s==0:(p/(name+".json")).write_text("{}")
    elif s==1:(p/(name+".npz")).write_bytes(b"?")
   (p/"summary.json").write_text(json.dumps({"episodes":[{"episode_id":x} for x in required],"failures":[{"id":"upstream","error":"injected"}]}));got=self.c.ingest_dir(p);self.assertEqual(got["added"],0);self.assertLessEqual(set(required+["upstream"]),{x["file"] for x in got["failed"]})
  self.assertTrue(self.c.ingest_dir(self.root/"missing")["failed"])
 def test_P29_connection_close(self):
  for seed in range(24):
   i,_=self.c.register(*generated(seed));self.c.get(i,True);self.c.stats();self.c.page("fixture",{},0,1);db=self.c.root/"catalog.sqlite";p=db.with_suffix(".renamed");db.rename(p);p.rename(db);self.assertEqual(self.c.get(i)[0]["id"],i)
class IOProperties(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.p=pathlib.Path(self.tmp.name)
 def test_P34_source_root_and_digest(self):
  for seed in range(20):
   raw=self.p/f"source{seed}";raw.mkdir();s=nad_source(raw,seed);j,a=fixture(raw,s);self.assertEqual(core.normalize_pair(j,a,source_root=raw)[0]["source_integrity"],"source_bytes_checked");p=raw/s["file"];b=p.read_bytes();p.write_bytes(b+b"\n")
   with self.assertRaises(ValueError):core.normalize_pair(j,a,source_root=raw)
   p.write_bytes(b);(self.p/s["file"]).write_bytes(b);x=copy.deepcopy(j);x["source"]["file"]="../"+s["file"]
   with self.assertRaises(ValueError):core.normalize_pair(x,a,source_root=raw)
 def test_P35_http_selection_and_local_origin(self):
  import threading,urllib.error
  from http.server import ThreadingHTTPServer
  from server import handler
  c=core.Catalog(self.p/"http");ids=[c.register(*generated(i))[0] for i in range(12)];server=ThreadingHTTPServer(("127.0.0.1",0),handler(c));th=threading.Thread(target=server.serve_forever,daemon=True);th.start();self.addCleanup(th.join,3);self.addCleanup(server.server_close);self.addCleanup(server.shutdown);url=f"http://127.0.0.1:{server.server_port}"
  def post(path,d,headers={}):
   q=urllib.request.Request(url+path,data=json.dumps(d).encode(),headers={"Content-Type":"application/json",**headers})
   with urllib.request.urlopen(q,timeout=10) as r:return r.read()
  for seed in range(15):
   r=random.Random(seed);chosen=r.sample(ids,r.randint(1,6));d={"ids":chosen+chosen[:1]};preview=json.loads(post("/api/export-preview",d));self.assertEqual([x["id"] for x in preview["records"]],chosen);self.assertFalse(preview["supervision"]["eligible"]);p=self.p/"dl.zip";p.write_bytes(post("/api/export",d));m,t,meta=unpack(p);self.assertEqual(m["record_count"],len(chosen));self.assertEqual(set(t["record_id"].to_pylist()),set(chosen));self.assertEqual([x["id"] for x in meta],chosen)
   with self.assertRaises(urllib.error.HTTPError) as e:post("/api/export",dict(d,mode="command_supervision",feature="observed",target="observed"))
   self.assertEqual(e.exception.code,400)
   for h in ({"Origin":f"https://remote{seed}.invalid"},{"Host":f"remote{seed}.invalid"}):
    with self.assertRaises(urllib.error.HTTPError) as e:post("/api/export-preview",d,h)
    self.assertEqual(e.exception.code,403)
 def test_P36_redirect_encoding_and_unicode_store(self):
  for i,(enc,name) in enumerate((("cp949","한글 공간"),("ascii","長い名前"),("utf-8","한국 日本"))):
   with socket.socket() as s:s.bind(("127.0.0.1",0));port=s.getsockname()[1]
   with open(self.p/f"server_{i}.log","wb") as log:
    proc=subprocess.Popen([sys.executable,str(ROOT/"product_v05/cli.py"),"--store",str(self.p/name),"serve","--demo","--port",str(port)],env=dict(os.environ,PYTHONIOENCODING=enc),stdout=log,stderr=log)
    try:
     for _ in range(100):
      if proc.poll() is not None:self.fail("server exited")
      try:
       with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/stats",timeout=.2) as r:self.assertEqual(json.load(r)["stats"]["records"],5)
       break
      except OSError:time.sleep(.05)
     else:self.fail("startup timeout")
    finally:proc.terminate();proc.wait(timeout=10)
