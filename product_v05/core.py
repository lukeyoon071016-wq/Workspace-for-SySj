"""Brown Workbench: immutable episode catalog, mask-preserving exports, no robot actuation."""
from __future__ import annotations
import argparse,base64,collections,hashlib,io,json,os,pathlib,re,sqlite3,tempfile,zipfile
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
if __package__:
 from .qualification import PHYSICAL_UNITS, origin_split, proof_current, verify_nad, registry, converter
else:  # Existing standalone CLI and tests.
 from qualification import PHYSICAL_UNITS, origin_split, proof_current, verify_nad, registry, converter
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
if __package__:
 from . import contact_replay
else:
 import contact_replay

SCHEMA="brown.workbench.v0.5"
ROLES={"measured","command","derived","estimated","annotation","source_native","reserved","unavailable","observed_pose","measured_resampled","compensated_resampled","observed","source_derived_next_target","source_native_effort","source_native_action"}
FEATURE_ROLES={"measured","observed","observed_pose","measured_resampled","compensated_resampled"}
UNKNOWN_UNITS={"unknown","source_native_unknown","register_count","normalized_ratio","index","boolean01"}
HASH=re.compile(r"^[0-9a-f]{64}$")
MAX_NPZ=128*1024*1024
ROOT=pathlib.Path(__file__).resolve().parents[1]
def sha(b):return hashlib.sha256(b).hexdigest()
def file_sha(p):
 h=hashlib.sha256()
 with open(p,"rb") as f:
  for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
 return h.hexdigest()
def canonical(d):return json.dumps(d,sort_keys=True,separators=(",",":"),allow_nan=False,ensure_ascii=False)
def strict_json(raw):
 def unique(items):
  result={}
  for k,v in items:
   if k in result:raise ValueError("duplicate JSON key: "+k)
   result[k]=v
  return result
 return json.loads(raw,object_pairs_hook=unique)
def publish_new(tmp,dest):
 # Both paths on one filesystem. Windows rename, unlike POSIX, refuses an
 # existing destination. link+temporary cleanup provides the same guarantee.
 if os.name=="nt":os.rename(tmp,dest)
 else:os.link(tmp,dest)
def safe_path(root,rel):
 root=pathlib.Path(root).resolve();p=(root/rel).resolve()
 if not p.is_relative_to(root):raise ValueError("source path outside explicit dataset root")
 return p
def checked_npz(raw):
 if len(raw)>MAX_NPZ:raise ValueError("NPZ compressed size limit")
 with zipfile.ZipFile(io.BytesIO(raw)) as z:
  if sum(x.file_size for x in z.infolist())>MAX_NPZ:raise ValueError("NPZ expanded size limit")
  if len({x.filename for x in z.infolist()})!=len(z.infolist()):raise ValueError("duplicate NPZ entry")
 with np.load(io.BytesIO(raw),allow_pickle=False) as a:return {k:a[k] for k in a.files}
def encode_npz(a):
 b=io.BytesIO();np.savez_compressed(b,**a);return b.getvalue()
def exact_double(x):
 if x.dtype.kind not in "iuf":raise ValueError("real numeric data required")
 with np.errstate(over="ignore",invalid="ignore"):
  y=x.astype(np.float64,copy=False)
  if not np.array_equal(y.astype(x.dtype,copy=False),x,equal_nan=True):
   raise ValueError("lossy float64 conversion")
 return y
def normalize_pair(j,arrays,*,source_root=None,hash_cache=None,checked_by_adapter=False):
 schema=j.get("schema");c=j.get("channels")
 if not isinstance(c,dict) or not c:raise ValueError("missing channels")
 if schema=="brown-project.experience.v0.2":
  s=j["source"];source_hash=s.get("sha256");dataset="aloha" if s["robot"]=="aloha" else "NAD"
  robot=s["robot"];local=s.get("file");source_path=s.get("source_path") or local;eid=j["episode_id"];scope="episode"
  row=arrays["source_row"];lineage="csv_line" if dataset=="NAD" else "parquet_row";group=source_hash or eid
  revision=s.get("revision");license=s.get("license");label=None;task=s.get("task")
  truth={"object_state":"unknown","contact_truth":"unknown","physical_reuse":"blocked"}
 elif schema=="brown-project.contact-experience.v0.3":
  if any(j.get(k,"unknown")!="unknown" for k in ("contact_truth","object_pose","outcome")) or j.get("skill_transfer","unverified")!="unverified":
   raise ValueError("contact truth and physical effects must remain unknown")
  row=arrays["source_global_index"];lineage="source_global_index";s=j.get("source")
  if s:
   dataset="REASSEMBLE";robot="franka";scope="insertion_prefix";eid=s["id"];source_hash=s["source_sha256"];source_path=s["source_path"];local=source_path
   group="recording_name:"+str(s["recording_name"]);revision="37d242d3532fb17b6f749a26dad6d7aaacf810cd";license="CC BY 4.0";task=s["task"];label={"value":s["label"],"role":"source_segment_success_annotation","not_independent_effect":True};s=dict(s)
  else:
   dataset="Piper insertion";robot="piper";scope="episode";source_hash=j["source_sha256"];source_path=j["source_path"];local=source_path;eid=pathlib.PurePosixPath(source_path).stem;group=source_hash;revision="24c2b3f11b65cb4b247f59c84b7971a47860d32c";license="Apache-2.0";label=None;task="source-declared insertion";s={}
  truth={"object_state":"unknown","contact_truth":j.get("contact_truth","unknown"),"physical_reuse":"blocked"}
 else:raise ValueError("unsupported normalized schema")
 verified="source_claim_only"
 if source_hash is not None and not HASH.fullmatch(source_hash):raise ValueError("invalid source hash")
 if source_root is not None:
  if not source_hash or not local:raise ValueError("source reference absent")
  path=safe_path(source_root,local);cache=hash_cache if hash_cache is not None else {}
  if path not in cache:cache[path]=file_sha(path)
  if cache[path]!=source_hash:raise ValueError("source SHA-256 mismatch")
  verified="source_bytes_checked"
 if checked_by_adapter:verified="user_declared_raw"
 raw_time=np.asarray(arrays["time_s"])
 if not np.issubdtype(raw_time.dtype,np.number) or np.iscomplexobj(raw_time):raise ValueError("numeric time required")
 expected={"time_s","source_row" if schema.endswith("v0.2") else "source_global_index"}|{k+suffix for k in c for suffix in ("__value","__valid")}
 if "source_terminal" in arrays:expected.add("source_terminal")
 if set(arrays)!=expected:raise ValueError("unexpected or missing source arrays")
 if schema.endswith("v0.2") and (type(j["n"]) is not int or j["n"]!=len(row)):raise ValueError("source sample count mismatch")
 if scope=="insertion_prefix" and (len(row)==0 or [int(row[0]),int(row[-1])]!=s["source_global_rows"]):raise ValueError("source prefix bounds mismatch")
 data={"time_s":exact_double(raw_time),"source_row":np.asarray(row)}
 channels={}
 for k,meta in c.items():
  a=np.asarray(arrays[k+"__value"]);v=np.asarray(arrays[k+"__valid"])
  channels[k]=dict(role=meta["role"],unit=meta["unit"],frame=meta.get("frame"),fields=meta.get("fields"),width=a.shape[1] if a.ndim==2 else -1,source_semantics=meta)
  data[k+"__value"]=a;data[k+"__valid"]=v
 if "source_terminal" in arrays:
  terminal=np.asarray(arrays["source_terminal"])
  if terminal.dtype!=np.bool_ or terminal.shape!=(len(row),):raise ValueError("invalid source terminal")
  a=terminal[:,None]
  channels["source_terminal"]={"role":"annotation","unit":"boolean01","frame":None,"fields":["next.done"],"width":1}
  data["source_terminal__value"]=a.astype(float);data["source_terminal__valid"]=np.ones(a.shape,bool)
 meta=dict(schema=SCHEMA,source_schema=schema,dataset=dataset,robot=robot,source_episode=str(eid),scope=scope,source_sha256=source_hash,source_path=source_path,revision=revision,license=license,source_integrity=verified,lineage_kind=lineage,recording_group=dataset+":"+str(group),task=task,channels=channels,source_label=label,candidates=j.get("candidates",[]),truth=truth,source_metadata=s)
 return meta,data
def legacy(j):
 e=j["experience"];s=e["source"];samples=e["samples"]
 if e["schema"]!="physical-bridge.experience.v0.1":raise ValueError("not legacy Brown experience")
 meta=dict(schema=SCHEMA,source_schema=e["schema"],dataset="Illustrative v0.1",robot="unregistered",source_episode=str(s.get("file","legacy")),scope="legacy",source_sha256=s.get("sha256"),source_path=s.get("file","legacy"),revision=None,license=None,source_integrity="illustrative_or_user_declared",lineage_kind="source_line",recording_group="legacy:"+str(s.get("sha256") or s.get("file","legacy")),task=None,channels={},source_label=None,candidates=[],truth={"object_state":"unverified_fixture_example","contact_truth":"unknown","physical_reuse":"blocked"},source_metadata=s)
 data={"time_s":np.array([x["timeS"] for x in samples],float),"source_row":np.array([x["provenance"]["sourceLine"] for x in samples],np.int64)}
 for k,w,role,unit in (("toolPositionM",3,"source_native","m"),("objectPositionM",3,"source_native","m"),("held",1,"annotation","boolean01"),("forceN",1,"source_native","N")):
  a=np.full((len(samples),w),np.nan)
  for i,x in enumerate(samples):
   if x["observed"].get(k) and x.get(k) is not None:a[i]=x[k]
  data[k+"__value"]=a;data[k+"__valid"]=np.isfinite(a);meta["channels"][k]=dict(role=role,unit=unit,frame="illustrative_fixture_cell",fields=None,width=w)
 meta["source_metadata"]=dict(s,outcome_annotations=[x.get("outcome") for x in samples])
 return meta,data
def validate(m,a):
 if m.get("schema")!=SCHEMA:raise ValueError("canonical schema")
 if any(not isinstance(m.get(k),str) or not m[k] for k in ("source_schema","scope","dataset","robot","source_episode")):raise ValueError("invalid record identity")
 if m.get("task") is not None and not isinstance(m["task"],str):raise ValueError("invalid task")
 if m.get("source_schema")==contact_replay.SCHEMA and m.get("truth")!={"object_state":"unknown","contact_truth":"unknown","physical_reuse":"blocked"}:
  raise ValueError("unsubstantiated contact truth")
 if not isinstance(m.get("source_integrity"),str) or not isinstance(m.get("recording_group"),str):raise ValueError("missing lineage")
 if m.get("source_sha256") is not None and not HASH.fullmatch(m["source_sha256"]):raise ValueError("bad source digest")
 t=np.asarray(a["time_s"]);r=np.asarray(a["source_row"])
 if not np.issubdtype(t.dtype,np.number) or np.iscomplexobj(t) or t.ndim!=1 or not len(t) or len(t)>1000000 or not np.isfinite(t).all() or np.any(t[1:]<=t[:-1]):raise ValueError("invalid ordered time axis")
 if r.shape!=t.shape or not np.issubdtype(r.dtype,np.integer) or np.any(r[1:]<=r[:-1]) or np.any(r<0):raise ValueError("invalid source rows")
 t=exact_double(t)
 if not np.isfinite(float(t[-1])-float(t[0])):raise ValueError("invalid time axis duration")
 if int(r[-1])>2**63-1:raise ValueError("source row exceeds int64")
 if not m["channels"]:raise ValueError("no channels")
 allowed={"time_s","source_row"};quality={};n=len(t)
 for k,c in m["channels"].items():
  if not isinstance(k,str) or not k or len(k)>160 or c.get("role") not in ROLES or type(c.get("width")) is not int or not 1<=c["width"]<=1024 or not isinstance(c.get("unit"),str):raise ValueError("unregistered channel")
  v=np.asarray(a[k+"__value"]);mask=np.asarray(a[k+"__valid"]);allowed.update({k+"__value",k+"__valid"})
  if v.shape!=(n,c["width"]) or mask.shape!=v.shape or mask.dtype!=np.bool_ or not np.issubdtype(v.dtype,np.number) or np.iscomplexobj(v):raise ValueError("shape/type/mask mismatch: "+k)
  if not np.array_equal(np.isfinite(v),mask) or np.isinf(v).any():raise ValueError("invalid value/mask semantics: "+k)
  exact_double(v)
  if c.get("frame") is not None and not isinstance(c["frame"],str):raise ValueError("invalid channel frame")
  if c["role"] in ("reserved","unavailable") and mask.any():raise ValueError("reserved data marked valid")
  fields=c.get("fields")
  if fields is not None and (not isinstance(fields,list) or len(fields)!=c["width"] or not all(isinstance(x,str) and x for x in fields)):raise ValueError("field width or type mismatch")
  quality[k]={"valid":int(mask.sum()),"masked":int(mask.size-mask.sum()),"width":c["width"],"role":c["role"],"unit":c["unit"],"frame":c.get("frame"),"unknown_unit":c["unit"] not in PHYSICAL_UNITS}
 if set(a)!=allowed:raise ValueError("undeclared arrays")
 if not isinstance(m.get("candidates",[]),list):raise ValueError("invalid candidates")
 for c in m.get("candidates",[]):
  if not isinstance(c,dict) or any(type(c.get(k)) is not int for k in ("start_sample","end_sample")):raise ValueError("integer candidate bounds required")
  if not 0<=c.get("start_sample",-1)<=c.get("end_sample",-1)<n:raise ValueError("candidate outside samples")
  validity=c.get("validity",{})
  if not isinstance(validity,dict) or validity.get("executable",False) is not False or c.get("executable",False) is not False:raise ValueError("candidate marked executable")
  lo,hi=c["start_sample"],c["end_sample"]
  for k in ("source_rows","source_global_rows"):
   if k in c and (not isinstance(c[k],list) or any(type(x) is not int for x in c[k]) or c[k]!=[int(r[lo]),int(r[hi])]):raise ValueError("candidate row lineage mismatch")
  for k,val in (("start_s",t[lo]),("end_s",t[hi]),("duration_s",t[hi]-t[lo])):
   if k in c and (type(c[k]) not in (float,int) or not np.isclose(c[k],val,rtol=0,atol=1e-9)):raise ValueError("candidate time mismatch")
  if c.get("contact_truth","unknown")!="unknown" or validity.get("contact_state","unknown")!="unknown":raise ValueError("unsubstantiated contact candidate")
 return {"samples":n,"duration_s":float(t[-1]-t[0]),"valid_cells":sum(c["valid"] for c in quality.values()),"masked_cells":sum(c["masked"] for c in quality.values()),"unknown_unit_channels":sum(c["unknown_unit"] for c in quality.values()),"channels":quality,"candidates":len(m.get("candidates",[])),"physical_reuse":"BLOCKED"}
def sig(m):
 d={"dataset":m["dataset"],"robot":m["robot"],"scope":m["scope"],"source_schema":m["source_schema"],"channels":{k:{f:v.get(f) for f in ("role","unit","frame","width","fields")} for k,v in m["channels"].items()}}
 return sha(canonical(d).encode())[:20]
def partition(m):
 # Only a known upstream partition is meaningful by default; never manufacture train.
 return origin_split(m)
DISPLAY_FIELDS={"qualification","source_split","split_policy","evidence_level","archive_status","contact_replay","archive_sha256"}
def effective(m,digest,proof=None):
 m=dict(m)
 m["source_split"]=m["split"]=partition(m)
 m["split_policy"]="pinned_source_preserved_v1" if m["split"]!="unassigned" else "unassigned_inspection_only"
 m["signature"]=sig(m)
 ok=(proof_current(proof,digest) and m["source_integrity"]=="source_bytes_checked" and m["scope"]=="episode" and m["dataset"]=="NAD" and m["split"]!="unassigned"
     and proof.get("source_sha256")==m.get("source_sha256") and proof.get("source_id")==m.get("source_episode")
     and proof.get("source_split")==m["split"] and proof.get("rows")==m["quality"]["samples"] and proof.get("role_status")=="verified_mapping")
 m["qualification"]=proof if ok else {"qualification":"inspection_only","role_status":"unverified_declaration","limit":"no current pinned-source replay evidence"}
 contact=m["source_schema"]==contact_replay.SCHEMA and m["scope"]!="preview"
 contact_ok=bool(contact and proof and proof.get("version")==contact_replay.version() and proof.get("artifact_sha256")==digest)
 if contact:
  m["contact_replay"]="matched" if contact_ok else "quarantined"
  if not contact_ok:m["source_integrity"]="source_claim_only"
 m["evidence_level"]="NORMALIZED_REPLAY_VERIFIED" if ok or contact_ok else "BYTES_CHECKED" if m["source_integrity"]=="source_bytes_checked" else "CLAIMED"
 return m
def artifact_digest(m,a):
 basis={k:v for k,v in m.items() if k not in ({"source_integrity","id","quality","artifact_sha256","signature","split"}|DISPLAY_FIELDS)}
 h=hashlib.sha256(canonical(basis).encode())
 for k in sorted(a):
  v=np.ascontiguousarray(a[k]);h.update(canonical([k,str(v.dtype),list(v.shape)]).encode());h.update(v.tobytes())
 return h.hexdigest()
class Catalog:
 def __init__(self,root):
  self.root=pathlib.Path(root);self.root.mkdir(parents=True,exist_ok=True);(self.root/"records").mkdir(exist_ok=True)
  with self.db() as db:
   db.execute("CREATE TABLE IF NOT EXISTS records (id TEXT PRIMARY KEY, digest TEXT NOT NULL, metadata TEXT NOT NULL)")
   db.execute("CREATE TABLE IF NOT EXISTS replay_evidence (id TEXT PRIMARY KEY, digest TEXT NOT NULL, evidence TEXT NOT NULL, FOREIGN KEY(id) REFERENCES records(id))")
   # Reconcile an interrupted publication under the same writer lock as register.
   db.execute("BEGIN IMMEDIATE")
   ids={row[0] for row in db.execute("SELECT id FROM records")}
   self.recovered=[]
   for path in (self.root/"records").iterdir():
    orphan=re.fullmatch("[0-9a-f]{32}\\.npz",path.name) and path.stem not in ids
    if orphan or re.fullmatch(r"\.brown-[\w-]+\.pending",path.name):
     if not path.is_file() or path.is_symlink():continue
     directory=self.root/"recovery";directory.mkdir(exist_ok=True)
     dest=pathlib.Path(tempfile.mkdtemp(dir=directory))/path.name
     path.rename(dest);self.recovered.append(dest)
 @contextmanager
 def db(self):
  conn=sqlite3.connect(self.root/"catalog.sqlite",timeout=30)
  try:
   with conn:yield conn
  finally:conn.close()
 def register(self,m,a,*,source_root=None):
  if m.get("source_integrity") not in ("preview_excerpt","user_declared_raw","illustrative_or_user_declared","source_claim_only"):
   m=dict(m,source_integrity="source_claim_only")
  return self._register(m,a,source_root=source_root)
 def _register(self,m,a,*,source_root=None,contact_cache=None):
  # Never trust a caller-supplied qualification; evidence is generated here.
  m={k:v for k,v in m.items() if k not in DISPLAY_FIELDS};q=validate(m,a)
  identity={k:m.get(k) for k in ("dataset","robot","source_schema","source_episode","scope","source_sha256","recording_group")}
  identity["row_bounds"]=[int(a["source_row"][0]),int(a["source_row"][-1])]
  i=sha(canonical(identity).encode())[:32];d=artifact_digest(m,a)
  proof=verify_nad(m,a,source_root,d)
  if m["source_schema"]==contact_replay.SCHEMA and m["scope"]!="preview" and source_root is not None:
   contact_replay.replay(m,a,source_root,{} if contact_cache is None else contact_cache,normalize_pair)
   proof={"version":contact_replay.version(),"artifact_sha256":d,"qualification":"contact_inspection_only"}
  if proof:m["source_integrity"]="source_bytes_checked"
  m.update(id=i,artifact_sha256=d,signature=sig(m),split=partition(m),quality=q)
  p=self.root/"records"/(i+".npz")
  with self.db() as db:
   db.execute("BEGIN IMMEDIATE");old=db.execute("SELECT digest,metadata FROM records WHERE id=?",(i,)).fetchone()
   if old:
    if old[0]!=d:raise ValueError("identity conflict; existing record preserved")
    if not p.is_file():raise ValueError("catalog record bytes missing")
    payload=p.read_bytes();stored=checked_npz(payload);old_meta=json.loads(old[1]);validate(old_meta,stored)
    if artifact_digest(old_meta,stored)!=d:raise ValueError("existing record digest mismatch")
    if proof or (m["source_integrity"]=="source_bytes_checked" and old_meta["source_integrity"]!="source_bytes_checked"):
     m["archive_sha256"]=sha(payload)
     db.execute("UPDATE records SET metadata=? WHERE id=?",(canonical(m),i))
    if proof:db.execute("INSERT OR REPLACE INTO replay_evidence VALUES(?,?,?)",(i,d,canonical(proof)))
    return i,False
   payload=encode_npz(a)
   m["archive_sha256"]=sha(payload)
   db.execute("INSERT INTO records VALUES(?,?,?)",(i,d,canonical(m)))
   if proof:db.execute("INSERT INTO replay_evidence VALUES(?,?,?)",(i,d,canonical(proof)))
   f=tempfile.NamedTemporaryFile(dir=p.parent,prefix=".brown-",suffix=".pending",delete=False)
   tmp=pathlib.Path(f.name)
   try:
    with f:
     f.write(payload);f.flush();os.fsync(f.fileno())
    # Atomic create, never replace a file from a prior failed transaction.
    publish_new(tmp,p)
    try:db.commit()
    except BaseException:
     if db.in_transaction:p.unlink(missing_ok=True)
     raise
   finally:
    if tmp.exists():tmp.unlink()
  return i,True
 def _view(self,m,d,p):
  path=self.root/"records"/(m["id"]+".npz")
  try:
   status="missing" if not path.is_file() else "legacy" if not m.get("archive_sha256") else "ok" if file_sha(path)==m["archive_sha256"] else "corrupt"
  except OSError:status="unreadable"
  proof=json.loads(p) if p and status=="ok" else None
  result=effective(m,d,proof)
  result["archive_status"]=status
  return result
 def list(self):
  with self.db() as db:
   rows=db.execute("SELECT r.metadata,r.digest,e.evidence FROM records r LEFT JOIN replay_evidence e ON r.id=e.id AND r.digest=e.digest ORDER BY r.id").fetchall()
  return [self._view(json.loads(m),d,p) for m,d,p in rows]
 def page(self,search,filters,page,limit):
  fields=("dataset","robot","scope","signature")
  where=[];args=[]
  for key in fields:
   if filters.get(key):
    where.append(f"json_extract(r.metadata,'$.{key}')=?");args.append(filters[key])
  if search:
   expression=" || ' ' || ".join(f"coalesce(json_extract(r.metadata,'$.{key}'),'')" for key in ("source_episode","task","dataset","robot"))
   where.append(f"instr(lower({expression}),?)>0");args.append(search.lower())
  condition=(" WHERE "+" AND ".join(where)) if where else ""
  with self.db() as db:
   db.execute("BEGIN")
   total=db.execute("SELECT count(*) FROM records r"+condition,args).fetchone()[0]
   query="""SELECT r.metadata,r.digest,e.evidence FROM records r
            LEFT JOIN replay_evidence e ON r.id=e.id AND r.digest=e.digest"""
   rows=db.execute(query+condition+" ORDER BY r.id LIMIT ? OFFSET ?",[*args,limit,page*limit])
   items=[short(self._view(json.loads(m),d,p)) for m,d,p in rows]
   choices={k:[r[0] for r in db.execute(f"SELECT DISTINCT json_extract(metadata,'$.{k}') FROM records ORDER BY 1")] for k in fields[:3]}
  return dict(total=total,page=page,limit=limit,items=items,filters=choices)
 def get(self,i,arrays=False):
  if not re.fullmatch("[0-9a-f]{32}",i):raise ValueError("bad record id")
  with self.db() as db:row=db.execute("SELECT r.metadata,r.digest,e.evidence FROM records r LEFT JOIN replay_evidence e ON r.id=e.id AND r.digest=e.digest WHERE r.id=?",(i,)).fetchone()
  if row is None:raise KeyError(i)
  m=json.loads(row[0]);a=None
  if m["id"]!=i or m["artifact_sha256"]!=row[1] or sig(m)!=m["signature"]:raise ValueError("catalog metadata mismatch")
  if arrays:
   a=checked_npz((self.root/"records"/(i+".npz")).read_bytes());m["quality"]=validate(m,a)
   if artifact_digest(m,a)!=row[1]:raise ValueError("canonical record hash mismatch")
  return self._view(m,row[1],row[2]),a
 def ingest_dir(self,path,source_root=None):
  path=pathlib.Path(path);new=0;old=0;failed=[];cache={};contact_cache={}
  if not path.is_dir():return {"added":0,"existing":0,"failed":[{"file":str(path),"error":"normalized input directory missing"}]}
  auxiliary={"summary.json","records.json","reassemble_summary.json","piper_summary.json","source_manifest.json","manifest.json"}
  json_paths={p.stem:p for p in path.glob("*.json") if p.name not in auxiliary}
  npz_paths={p.stem:p for p in path.glob("*.npz") if p.name!="features.npz"}
  for name in sorted(set(json_paths)^set(npz_paths)):
   failed.append({"file":name,"error":"unpaired JSON/NPZ record"})
  if not json_paths and not npz_paths:failed.append({"file":str(path),"error":"no normalized record pairs"})
  # Full converter manifests make missing *both* files detectable. A manually
  # selected subset without manifest is still allowed and is not called complete.
  try:
   summary=path/"summary.json"
   if summary.is_file():
    d=json.loads(summary.read_text(encoding="utf-8"))
    required={str(e["episode_id"]) for e in d["episodes"]}
    for name in sorted(required-(set(json_paths)&set(npz_paths))):failed.append({"file":name,"error":"required by converter summary but missing pair"})
    for x in d.get("failures",[]):failed.append({"file":str(x.get("id","upstream")),"error":"upstream conversion failure: "+str(x.get("error"))})
   elif path.name=="segments" and (path.parent/"records.json").is_file():
    required={str(e["id"]).replace(":","_") for e in json.loads((path.parent/"records.json").read_text(encoding="utf-8"))}
    for name in sorted(required-(set(json_paths)&set(npz_paths))):failed.append({"file":name,"error":"required by segment manifest but missing pair"})
   elif path.name=="piper" and (path.parent/"piper_summary.json").is_file():
    d=json.loads((path.parent/"piper_summary.json").read_text(encoding="utf-8"))
    if len(set(json_paths)&set(npz_paths))!=d["expected_episodes"]:failed.append({"file":str(path),"error":"Piper episode count differs from converter summary"})
    for x in d.get("failures",[]):failed.append({"file":str(x.get("path","upstream")),"error":"upstream conversion failure: "+str(x.get("error"))})
  except (ValueError,KeyError,TypeError,OSError) as e:failed.append({"file":str(path),"error":"invalid converter inventory: "+str(e)})
  for name in sorted(set(json_paths)&set(npz_paths)):
   p=json_paths[name]
   try:
    j=strict_json(p.read_bytes());a=checked_npz(p.with_suffix(".npz").read_bytes());m,a=normalize_pair(j,a,source_root=source_root,hash_cache=cache)
    _,added=self._register(m,a,source_root=source_root,contact_cache=contact_cache);new+=int(added);old+=int(not added)
   except Exception as e:failed.append({"file":p.name,"error":str(e)})
  return {"added":new,"existing":old,"failed":failed}
 def stats(self,rows=None):
  if rows is None:
   # Do not materialize every transition and channel description just to
   # count samples. Keep full NAD identity/split metadata for the replay gate.
   with self.db() as db:
    records=db.execute("""SELECT json_remove(r.metadata,'$.candidates','$.channels','$.quality.channels'),
                          r.digest,e.evidence FROM records r LEFT JOIN replay_evidence e
                          ON r.id=e.id AND r.digest=e.digest""").fetchall()
   def counts(record):
    raw,d,p=record
    return self._view(dict(json.loads(raw),channels={}),d,p)
   if len(records)<64:rows=list(map(counts,records))
   else:
    with ThreadPoolExecutor(max_workers=4) as pool:rows=list(pool.map(counts,records))
  scope=collections.Counter(m["scope"] for m in rows);robots=collections.Counter(m["robot"] for m in rows)
  return {"records":len(rows),"robots":dict(robots),"scopes":dict(scope),"synchronous_rows":sum(m["quality"]["samples"] for m in rows if m["scope"] in ("episode","insertion_prefix")),"native_rows":sum(m["quality"]["samples"] for m in rows if m["scope"]=="native_stream"),"preview_rows":sum(m["quality"]["samples"] for m in rows if m["scope"] in ("preview","legacy")),"source_checked":sum(m["source_integrity"]=="source_bytes_checked" for m in rows),"replay_verified":sum(m["qualification"]["qualification"]=="verified_replay" for m in rows),"masked_cells":sum(m["quality"]["masked_cells"] for m in rows),"valid_cells":sum(m["quality"]["valid_cells"] for m in rows),"candidates":sum(m["quality"]["candidates"] for m in rows),"physical_reuse":"BLOCKED"}
 def audit(self,metas=None):
  p=self.root/"observability.json"
  if not p.exists():return {"status":"UNKNOWN","reason":"No v0.4 observation audit imported","executable":False}
  report=json.loads(p.read_bytes())
  if metas is not None:
   covered=set(report.get("recording_groups",[]))
   if any(m["recording_group"] not in covered or m["source_integrity"]!="source_bytes_checked" for m in metas):
    return {"status":"UNKNOWN","reason":"selection outside verified report scope","executable":False}
  return report
 def set_audit(self,p):
  d=json.loads(pathlib.Path(p).read_text(encoding="utf-8"));g=d.get("geometry",d);cap=g.get("capability",{})
  # Imported evidence is descriptive only, never a deployment authorization.
  r={"status":"BLOCKED","source_report_sha256":file_sha(p),"source_report_name":pathlib.Path(p).name,"capability":cap,"coverage":g.get("coverage"),"H2":g.get("diagnostic",{}).get("status"),"H3":d.get("H3"),"executable":False}
  r["recording_groups"]=["REASSEMBLE:recording_name:"+name for name in sorted(g.get("frame_queries",{}))]
  (self.root/"observability.json").write_text(canonical(r),encoding="utf-8");return r
def ingest_native(catalog,manifest):
 import h5py
 p=pathlib.Path(manifest);d=json.loads(p.read_text(encoding="utf-8"));res={"added":0,"existing":0,"failed":[]}
 if not d["entries"]:raise ValueError("empty native manifest")
 for s in d["entries"]:
  if s["status"]!="acquired":res["failed"].append({"file":s["name"],"error":"unavailable"});continue
  try:
   fpath=safe_path(p.parent,s["local_file"])
   if file_sha(fpath)!=s["sha256"]:raise ValueError("native file hash mismatch")
   with h5py.File(fpath,"r") as f:
    for key in f["robot_state"]:
     try:
      x=np.asarray(f["robot_state"][key],float);t=np.asarray(f["timestamps"][key],float)
      if len(t)<2 or x.ndim!=2 or len(x)!=len(t):raise ValueError("native stream shape")
      mask=np.isfinite(x);x=np.where(mask,x,np.nan)
      role="measured" if key.startswith("measured_") else "compensated_resampled" if key.startswith("compensated_") else "source_native"
      # A native compensated stream is neither resampled nor a direct measurement.
      if role=="compensated_resampled":role="derived"
      m=dict(schema=SCHEMA,source_schema="REASSEMBLE original HDF5",dataset="REASSEMBLE native",robot="franka",source_episode=fpath.stem+":"+key,scope="native_stream",source_sha256=s["sha256"],source_path=s["name"],revision="TU Wien DOI 10.48436/0ewrv-8cb44 v1.0.0",license="CC BY 4.0",source_integrity="source_bytes_checked",lineage_kind="native_stream_index",recording_group="REASSEMBLE:recording_name:"+fpath.stem,task=None,channels={key:dict(role=role,unit="source_native_unknown",width=x.shape[1],fields=None,frame="native_unregistered")},source_label=None,candidates=[],truth={"physical_reuse":"blocked","contact_truth":"unknown","synchronization":"unverified"},source_metadata={"source_time_origin":float(t[0]),"clock":"stream_native","stream":key,"recording":fpath.stem})
      a={"time_s":t-t[0],"source_row":np.arange(len(t),dtype=np.int64),key+"__value":x,key+"__valid":mask}
      _,added=catalog._register(m,a);res["added"]+=int(added);res["existing"]+=int(not added)
     except Exception as ex:res["failed"].append({"file":s["name"]+":"+key,"error":str(ex)})
  except Exception as ex:res["failed"].append({"file":s["name"],"error":str(ex)})
 return res
def raw_csv(catalog,raw,robot,kind,filename):
 # v0.2 NAD converter is reused, not reimplemented. Uploaded file is not upstream authenticated.
 if robot not in ("omx","so101","franka") or kind not in ("payload","measured","missing") or (kind!="payload" and robot!="omx"):raise ValueError("unsupported NAD adapter selection")
 mod,_=converter()
 psha=sha(raw);known=registry()[0].get(psha)
 if known and (known["robot"]!=robot or known["kind"]!=kind):raise ValueError("uploaded bytes match pinned source with different robot/force semantics")
 s=dict(id="upload_"+psha[:16],robot=robot,task="user_declared",kind=kind,sha256=psha,file=pathlib.Path(filename).name,source_path=pathlib.Path(filename).name,license=None,revision=None)
 df=mod.read_nad_csv(raw);e=mod.nad(df,s)
 _,cand=mod.motion_candidates(e)
 with tempfile.TemporaryDirectory() as td:
  p=pathlib.Path(td);mod.write(e,cand,p);j=json.loads((p/(e["episode_id"]+".json")).read_text(encoding="utf-8"));a=checked_npz((p/(e["episode_id"]+".npz")).read_bytes());m,a=normalize_pair(j,a,checked_by_adapter=True)
 return catalog.register(m,a)
def load_preview(catalog,path):
 data=json.loads(pathlib.Path(path).read_text(encoding="utf-8"));r=[]
 for item in data:
  m=item["metadata"];a={}
  if m.get("scope")!="preview" or m.get("source_integrity")!="preview_excerpt":raise ValueError("preview records only")
  for k,v in item["arrays"].items():
   a[k]=np.array(v,dtype=bool if k.endswith("__valid") else np.int64 if k=="source_row" else float)
  r.append(catalog.register(m,a))
 return r
def short(m):
 return {k:m[k] for k in ("id","dataset","robot","scope","source_episode","source_integrity","signature","split","task","quality","qualification")}
def chart(catalog,i,channel=None,start=0,end=None):
 m,a=catalog.get(i,True);k=channel if channel is not None else next(iter(m["channels"]))
 if k not in m["channels"]:raise ValueError("unknown channel")
 n=len(a["time_s"]);end=n if end is None else int(end);start=int(start)
 if not 0<=start<end<=n:raise ValueError("invalid chart source sample range")
 width=min(a[k+"__value"].shape[1],6)
 values=a[k+"__value"];mask=a[k+"__valid"]
 # For each physical source-index bucket preserve both extrema and an invalid
 # representative for every visible axis. Gap breaks inspect all intervening rows.
 if end-start<=300:ix=np.arange(start,end)
 else:
  selected={start,end-1}
  for bucket in np.array_split(np.arange(start,end),min(100,end-start)):
   if not len(bucket):continue
   selected.update((int(bucket[0]),int(bucket[-1])))
   for j in range(width):
    good=bucket[mask[bucket,j]];bad=bucket[~mask[bucket,j]]
    if len(good):
     vv=values[good,j];selected.update((int(good[np.argmin(vv)]),int(good[np.argmax(vv)])))
    if len(bad):selected.add(int(bad[0]))
  ix=np.array(sorted(selected),dtype=np.int64)
 v=values[ix,:width];valid=mask[ix,:width]
 breaks=np.ones(valid.shape,bool)
 for pos in range(1,len(ix)):breaks[pos]=~mask[ix[pos-1]:ix[pos]+1,:width].all(axis=0)
 return {"channel":k,"unit":m["channels"][k]["unit"],"time_s":a["time_s"][ix].tolist(),
         "values":[[float(x) if good else None for x,good in zip(row,vm)] for row,vm in zip(v,valid)],
         "break_before":breaks.tolist(),"source_samples":ix.tolist(),"source_rows":a["source_row"][ix].tolist(),
         "range_start":start,"range_end":end,"sample_count":end-start,"total_samples":n,
         "masked_cells":int((~mask[start:end]).sum()),"display_width":width,"total_width":values.shape[1],
         "display_sampling":"bucket extrema and missing representatives; gaps never bridged; analytical source unchanged"}

EXPERIENCE_ARROW=pa.schema([("record_id",pa.string()),("recording_group",pa.string()),("dataset",pa.string()),("robot",pa.string()),("scope",pa.string()),("split",pa.string()),("source_row",pa.int64()),("time_s",pa.float64()),("channel",pa.string()),("role",pa.string()),("declared_role",pa.string()),("role_status",pa.string()),("unit",pa.string()),("frame",pa.string()),("values",pa.list_(pa.float64())),("valid",pa.list_(pa.bool_()))])
SUPERVISION_ARROW=pa.schema([("record_id",pa.string()),("recording_group",pa.string()),("split",pa.string()),("source_row",pa.int64()),("time_s",pa.float64()),("observation",pa.list_(pa.float64())),("target",pa.list_(pa.float64()))])
def supervision_options(metas):
 if not metas:return {"eligible":False,"reason":"no records","features":[],"targets":[]}
 if len({m["signature"] for m in metas})!=1:return {"eligible":False,"reason":"mixed domain/schema/channel signature","features":[],"targets":[]}
 if any(m["qualification"]["qualification"]!="verified_replay" or m["split"]=="unassigned" for m in metas):
  return {"eligible":False,"reason":"current pinned-source replay and original split required","features":[],"targets":[]}
 c=metas[0]["channels"]
 features=[k for k,v in c.items() if v["role"] in FEATURE_ROLES and v["unit"] in PHYSICAL_UNITS]
 targets=[k for k,v in c.items() if v["role"]=="command" and v["unit"] in PHYSICAL_UNITS]
 return {"eligible":bool(features and targets),"reason":"verified mapping" if features and targets else "no eligible observed feature and recorded command","features":features,"targets":targets}

def export(catalog,ids,out,mode="experience",feature=None,target=None):
 if mode not in ("experience","command_supervision"):raise ValueError("unsupported export mode")
 ids=list(dict.fromkeys(ids))
 if not ids:raise ValueError("select at least one record")
 out=pathlib.Path(out)
 root=catalog.root.resolve()
 dest=out.resolve()
 if dest.is_relative_to((root/"records").resolve()) or (dest.parent==root and (dest.name.lower().startswith("catalog.sqlite") or dest.name.lower()=="observability.json")):
  raise ValueError("export would overwrite catalog data")
 out.parent.mkdir(parents=True,exist_ok=True)
 metas=[catalog.get(i)[0] for i in ids]
 if any(m.get("contact_replay")=="quarantined" for m in metas):raise ValueError("contact data quarantined: re-ingest with --raw and pinned source")
 if any(m["archive_status"] in ("missing","corrupt","unreadable") for m in metas):raise ValueError("canonical record hash mismatch or archive unavailable")
 if mode=="command_supervision":
  opts=supervision_options(metas)
  if not opts["eligible"]:raise ValueError("supervision denied: "+opts["reason"])
  if feature not in opts["features"] or target not in opts["targets"]:raise ValueError("explicit observed feature and recorded command target with verified physical units required")
 schema=EXPERIENCE_ARROW if mode=="experience" else SUPERVISION_ARROW
 count=0;dropped=0;cells=0;masked=0;rows_per_split=collections.Counter();exported_ids=set()
 with tempfile.TemporaryDirectory(dir=out.parent) as td:
  p=pathlib.Path(td);datafile=p/"data.parquet"
  with pq.ParquetWriter(datafile,schema,compression="zstd") as writer,open(p/"records.jsonl","w",encoding="utf-8",newline="\n") as metadata:
   for i in ids:
    m,a=catalog.get(i,True);n=len(a["time_s"])
    if m.get("contact_replay")=="quarantined":raise ValueError("contact replay no longer valid")
    if mode=="command_supervision":
     opts=supervision_options([m])
     if not opts["eligible"] or feature not in opts["features"] or target not in opts["targets"]:raise ValueError("supervision qualification changed during export")
    metadata.write(canonical(m)+"\n")
    if mode=="experience":
     for k,c in m["channels"].items():
      values=a[k+"__value"];valid=a[k+"__valid"]
      # Chunk long native streams; Arrow nulls explicitly represent missing vector components.
      for start in range(0,n,4096):
       end=min(n,start+4096);l=end-start;v=values[start:end];mask=valid[start:end]
       vals=np.where(mask,v,np.nan).astype(float)
       py=[[float(x) if good else None for x,good in zip(row,vr)] for row,vr in zip(vals,mask)]
       tbl=pa.Table.from_pydict({"record_id":[i]*l,"recording_group":[m["recording_group"]]*l,"dataset":[m["dataset"]]*l,"robot":[m["robot"]]*l,"scope":[m["scope"]]*l,"split":[m["split"]]*l,"source_row":a["source_row"][start:end].tolist(),"time_s":a["time_s"][start:end].tolist(),"channel":[k]*l,"role":[c["role"] if m["qualification"]["role_status"]=="verified_mapping" else "unverified"]*l,"declared_role":[c["role"]]*l,"role_status":[m["qualification"]["role_status"]]*l,"unit":[c["unit"]]*l,"frame":[c.get("frame")]*l,"values":py,"valid":mask.tolist()},schema=schema)
       writer.write_table(tbl);count+=l;cells+=mask.size;masked+=int((~mask).sum());rows_per_split[m["split"]]+=l;exported_ids.add(i)
    else:
     v=a[feature+"__value"];y=a[target+"__value"];mask=a[feature+"__valid"].all(axis=1)&a[target+"__valid"].all(axis=1);l=int(mask.sum());dropped+=n-l
     if l:
      tbl=pa.Table.from_pydict({"record_id":[i]*l,"recording_group":[m["recording_group"]]*l,"split":[m["split"]]*l,"source_row":a["source_row"][mask].tolist(),"time_s":a["time_s"][mask].tolist(),"observation":v[mask].astype(float).tolist(),"target":y[mask].astype(float).tolist()},schema=schema)
      writer.write_table(tbl);count+=l;rows_per_split[m["split"]]+=l;exported_ids.add(i)
  if count==0:raise ValueError("no eligible rows")
  manifest={"schema":"brown.export.v0.5.1","mode":mode,"record_count":len(ids),"records_with_rows":len(exported_ids),"rows":count,"rows_per_split":dict(rows_per_split),"masked_scalar_cells":masked if mode=="experience" else None,"scalar_cells":cells if mode=="experience" else None,"excluded_rows":dropped,"feature":feature,"target":target,"target_semantics":"recorded simultaneous command, not verified action timing or executable policy" if mode=="command_supervision" else "source labels in records.jsonl only; no implied command policy","physical_reuse":"BLOCKED","data_sha256":file_sha(datafile),"metadata_sha256":file_sha(p/"records.jsonl"),"format":"Brown Arrow/Parquet; not LeRobot/RLDS compatibility certified","scope_note":"Native clocks separate; declared roles/units are not verified measurements. Only current NAD replay verification + original split qualifies for command supervision.","split_policy":"pinned_source_preserved_v1; unknown partitions unassigned","replay_verified_records":sum(m["qualification"]["qualification"]=="verified_replay" for m in metas)}
  manifest.update(missing_splits=sorted({"train","validation","test"}-set(rows_per_split)),
                  unassigned_records=sum(m["split"]=="unassigned" for m in metas),
                  group_key="recording_group",recording_groups=len({m["recording_group"] for m in metas}),
                  independence="Object, batch and device-instance independence unverified")
  (p/"manifest.json").write_text(canonical(manifest),encoding="utf-8")
  (p/"observability.json").write_text(canonical(catalog.audit(metas)),encoding="utf-8")
  tmp=p/"bundle.zip"
  with zipfile.ZipFile(tmp,"w",compression=zipfile.ZIP_DEFLATED) as z:
   for n in ("data.parquet","records.jsonl","manifest.json","observability.json"):z.write(p/n,n)
  try:publish_new(tmp,out)
  except FileExistsError:raise ValueError("export path already exists; choose a new filename") from None
 return manifest
