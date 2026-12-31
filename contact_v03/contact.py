"""Typed observation conversion & early physical-transition candidates.
No outcome/task identifiers enter features. No inferred contact/skill success.
"""
import argparse, collections, hashlib, io, json, pathlib
import numpy as np
import pandas as pd
if __package__:
    from .acquire import REPOS, specs
else:
    from acquire import REPOS, specs

SCHEMA="brown-project.contact-experience.v0.3"
REASSEMBLE_FPS=30
# Quality bound on the derivative's frame timestamps only, not native sensor timing.
MAX_GAP_S=1.5/REASSEMBLE_FPS
POSE="observation.state.ee_pose"
FORCE="observation.force.base"
TORQUE="observation.torque.base"
OBS={POSE:(7,"observed_pose","source_native_unknown"),
     "observation.force":(3,"measured_resampled","source_native_unknown"),
     "observation.torque":(3,"measured_resampled","source_native_unknown"),
     FORCE:(3,"compensated_resampled","source_native_unknown"),
     TORQUE:(3,"compensated_resampled","source_native_unknown"),
     "observation.state.joint_position":(7,"observed","source_native_unknown"),
     "observation.state.gripper_position":(2,"observed","source_native_unknown"),
     "observation.state":(36,"source_native","source_native_unknown"),
     "action":(9,"source_derived_next_target","source_native_unknown")}
PIPER={"observation.state":(14,"source_native","source_native_unknown"),
       "observation.effort":(14,"source_native_effort","source_native_unknown"),
       "action":(14,"source_native_action","source_native_unknown")}
BAD={"2025-01-11-14-45-48","2025-01-11-15-27-19","2025-01-11-15-35-08","2025-01-13-11-16-17","2025-01-13-11-18-57"}
INDEX=["index","episode_index","frame_index","timestamp","task_index"]
def verify_file(raw,s,remote):
    p=raw/s["local_path"];b=p.read_bytes();h=hashlib.sha256(b).hexdigest()
    if h!=s["sha256"] or len(b)!=s["bytes"]:raise ValueError("manifest hash/bytes mismatch")
    if len(b)!=remote["size"]:raise ValueError("upstream size mismatch")
    if "lfs" in remote:
        if h!=remote["lfs"]["sha256"]:raise ValueError("upstream LFS sha mismatch")
    elif hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()!=remote["blobId"]:raise ValueError("upstream Git blob mismatch")
    return p
def manifest(raw,key):
    repo,rev,_=REPOS[key]
    api=json.loads((raw/(repo.replace("/","_")+"_api.json")).read_text())
    if api["sha"]!=rev:raise ValueError("API revision differs")
    rem={x["rfilename"]:x for x in api["siblings"]}
    rows=json.loads((raw/(key+"_manifest.json")).read_text())
    if key=="reassemble" and (raw/"splits_manifest.json").exists() and not any(r["path"]=="meta/splits.json" for r in rows):
        rows.append(json.loads((raw/"splits_manifest.json").read_text()))
    files={};fail=[]
    for r in rows:
        if r["status"]!="acquired":fail.append({"path":r["path"],"error":r["error"]});continue
        try:files[r["path"]]=(verify_file(raw,r,rem[r["path"]]),r["sha256"])
        except Exception as e:fail.append({"path":r["path"],"error":str(e)})
    return files,fail,rows
def matrix(df,key,width):
    a=np.stack(df[key].to_numpy()).astype(float)
    if a.shape!=(len(df),width):raise ValueError(f"{key}: {a.shape}")
    return np.where(np.isfinite(a),a,np.nan)
def clock(t,f,i):
    t=np.asarray(t,float);f=np.asarray(f);i=np.asarray(i)
    if not (np.isfinite(t).all() and np.all(np.diff(t)>0) and np.all(np.diff(f)==1) and np.all(np.diff(i)==1)):raise ValueError("invalid clock or row order")
def scalar(x):
    a=np.asarray(x)
    if a.ndim==0:return a.item()
    if a.size==1:return a.reshape(-1)[0].item()
    raise ValueError("ambiguous scalar")
def norm_rows(v):return np.linalg.norm(v,axis=1)
def stat(x):
    x=np.asarray(x,float)
    if x.ndim==1:x=x[:,None]
    if not np.isfinite(x).all():raise ValueError("nonfinite feature")
    return np.concatenate([x.mean(axis=0),x.std(axis=0),x.min(axis=0),x.max(axis=0)]+[c.mean(axis=0) for c in np.array_split(x,5)])
def quaternion(q):
    q=np.asarray(q,float)
    n=norm_rows(q)
    if not np.isfinite(n).all() or np.any(n<1e-6) or np.any(np.abs(n-1)>.05):raise ValueError("quaternion invalid")
    z=q/n[:,None]
    # Canonicalize each sample first. At an exact 180-degree tie (dot == 0)
    # the first nonzero component stays positive, including when w == 0.
    first=z[np.arange(len(z)),np.argmax(z!=0,axis=1)]
    z[first<0]*=-1
    for j in range(1,len(z)):
        if z[j]@z[j-1]<0:z[j]*=-1
    z[z==0]=0.
    return z
def features(t,pose,force,torque):
    """Fixed 30-row REASSEMBLE derivative window; no metadata, outcome, action."""
    t=np.asarray(t,float)
    if t.shape!=(30,) or pose.shape!=(30,7) or force.shape!=(30,3) or torque.shape!=(30,3):raise ValueError("prefix shape")
    if not (np.isfinite(t).all() and np.isfinite(pose).all() and np.isfinite(force).all() and np.isfinite(torque).all()):raise ValueError("nonfinite prefix")
    dt=np.diff(t)
    if np.any(dt<=0) or not .85<=t[-1]-t[0]<=1.15:raise ValueError("prefix duration")
    if np.any(dt>MAX_GAP_S):raise ValueError("prefix timestamp gap exceeds 50 ms")
    pos=pose[:,:3];q=quaternion(pose[:,3:])
    # A has identical underlying sensors but ordinary axis-wise summaries.
    A=stat(np.column_stack([pos-pos[0],q-q[0],force,torque]))
    travel=norm_rows(np.diff(pos,axis=0));net=norm_rows(pos-pos[0]);ang=2*np.arccos(np.clip(np.abs(np.sum(q[1:]*q[:-1],axis=1)),0,1))
    fm=norm_rows(force);tm=norm_rows(torque)
    fd=norm_rows(force-force[0]);td=norm_rows(torque-torque[0]);speed=travel/dt
    threshold=max(1e-8,3*np.median(np.abs(fd[:5]-np.median(fd[:5]))))
    move_threshold=max(1e-8,.15*np.quantile(speed,.9)) # native length unit not explicitly declared
    states=((fd[1:]>=threshold).astype(int)*2+(speed>=move_threshold).astype(int))
    # 0: quiet/dwell, 1: quiet/move, 2: changed-force/dwell, 3: changed-force/move.
    candidates=[];start=0
    for end in range(1,len(states)+1):
        if end==len(states) or states[end]!=states[start]:
            candidates.append(dict(start_sample=start,end_sample=end,state=int(states[start]),duration_s=float(t[end]-t[start]),status="sensor_change_candidate",contact_truth="unknown",object_effect="unknown",
                pre_observation={"force_norm_native":float(fm[start]),"torque_norm_native":float(tm[start]),"pose_xyz_native":pos[start].tolist()},
                post_observation={"force_norm_native":float(fm[end]),"torque_norm_native":float(tm[end]),"pose_xyz_native":pos[end].tolist()},
                delta={"net_displacement_native":float(np.linalg.norm(pos[end]-pos[start])),"path_length_native":float(travel[start:end].sum()),"orientation_change_rad":float(2*np.arccos(np.clip(abs(q[start]@q[end]),0,1))),"force_norm_change_native":float(fm[end]-fm[start]),"torque_norm_change_native":float(tm[end]-tm[start])},
                validity={"source_frame":"native_unregistered","linear_and_wrench_units":"source_native_unknown","contact_state":"unknown","executable":False}))
            start=end
    extra=[float(travel.sum()),float(net[-1]),float(net[-1]/max(travel.sum(),1e-12)),float(ang.sum()),float(len(candidates)-1)]
    for k in range(4):
        durations=[c["duration_s"] for c in candidates if c["state"]==k]
        extra.extend([len(durations),sum(durations),max(durations,default=0.)])
    B=np.r_[A,stat(np.column_stack([net,fm,tm,fd,td])),stat(np.column_stack([speed,ang/dt])),extra]
    return A,B,candidates
def family(task):
    for f in ("round peg","square peg","gear"):
        if f in task.lower():return f
    return task
def jsondump(p,d):p.write_text(json.dumps(d,indent=2,allow_nan=False))

def _reassemble_pins():
    """Trust the reviewed registry shipped with this converter, never a cache's manifest."""
    rows=json.loads(pathlib.Path(__file__).with_name("source_manifest.json").read_bytes())
    required={s["path"] for s in specs() if s["dataset"]=="reassemble"}
    repo,rev,_=REPOS["reassemble"]
    pins={}
    for row in rows:
        if row["dataset"]!="reassemble":continue
        path=row["path"]
        if path in pins or row["repo"]!=repo or row["revision"]!=rev or row["status"]!="acquired":
            raise ValueError("invalid REASSEMBLE source registry")
        pins[path]={k:row[k] for k in ("revision","sha256","bytes")}
    if set(pins)!=required:raise ValueError("incomplete REASSEMBLE source registry")
    return pins

class ReassembleSource:
    """Verified reads from a REASSEMBLE derivative directory; one pass per instance."""
    def __init__(self,root):
        self.root=pathlib.Path(root).resolve()
        self.pins=_reassemble_pins()
        self.shards=sorted(p for p in self.pins if p.startswith("data/"))
        self.info=json.loads(self.read("meta/info.json"))
        if self.info.get("fps")!=REASSEMBLE_FPS:raise ValueError("expected REASSEMBLE 30 Hz derivative")
        self.counts=collections.Counter()
        self.rejected=collections.Counter()
        self.valid=collections.Counter()
        self.invalid=collections.Counter()

    def read(self,path):
        pin=self.pins[path]
        p=(self.root/path).resolve()
        if not p.is_relative_to(self.root) or not p.is_file() or p.stat().st_size!=pin["bytes"]:
            raise ValueError("missing or invalid pinned REASSEMBLE file: "+path)
        b=p.read_bytes()
        if len(b)!=pin["bytes"] or hashlib.sha256(b).hexdigest()!=pin["sha256"]:
            raise ValueError("pinned REASSEMBLE SHA-256 mismatch: "+path)
        return b

    def parquet(self,path,columns=None):
        # Parse precisely the bytes just verified, without reopening a mutable path.
        return pd.read_parquet(io.BytesIO(self.read(path)),columns=columns)

    def complete(self):
        return (self.counts["recordings_parsed"]==self.info["total_episodes"] and
                self.counts["frames_parsed"]==self.info["total_frames"])

    def replay(self,shard=None):
        if shard is not None:
            if shard not in self.shards:raise ValueError("unknown REASSEMBLE shard")
            yield from _segments(self,[shard])
        else:
            self.read("README.md")
            yield from _segments(self,self.shards)
            if not self.complete():raise ValueError("incomplete REASSEMBLE recording inventory")

def _segments(source,paths,*,census=False):
 tasks=source.parquet("meta/tasks.parquet");mapping={int(x.task_index):str(i) for i,x in tasks.iterrows()}
 episodes=source.parquet("meta/episodes/chunk-000/file-000.parquet");expected={int(x.episode_index):(int(x.length),int(x.dataset_from_index),int(x.dataset_to_index)) for _,x in episodes.iterrows()}
 names=json.loads(source.read("meta/splits.json"))
 summary=source.counts;rejected=source.rejected;seen=set()
 for path in paths:
    sha=source.pins[path]["sha256"]
    df=source.parquet(path,columns=list(OBS)+INDEX+["segment.index","segment.success"])
    summary["frames_parsed"]+=len(df)
    if census:
        for key,(w,role,unit) in OBS.items():
            a=matrix(df,key,w);source.valid[key]+=int(np.isfinite(a).sum());source.invalid[key]+=int(np.isnan(a).sum())
    for eid,g in df.groupby("episode_index",sort=False):
        eid=int(eid)
        if eid in seen:raise ValueError("recording spans shards; requires explicit stitch")
        seen.add(eid)
        clock(g.timestamp,g.frame_index,g["index"])
        want=expected[eid]
        if len(g)!=want[0] or int(g["index"].iloc[0])!=want[1] or int(g["index"].iloc[-1])+1!=want[2] or int(g.frame_index.iloc[0])!=0:raise ValueError("episode count/provenance mismatch")
        name=names[str(eid)]["recording"]
        seg=g["segment.index"].map(scalar).to_numpy();bound=np.r_[0,np.flatnonzero(seg[1:]!=seg[:-1])+1,len(seg)]
        segseen=set()
        for l,r in zip(bound[:-1],bound[1:]):
            z=g.iloc[l:r];sid=int(seg[l])
            if sid<0:summary["unannotated_blocks"]+=1;continue
            if sid in segseen:raise ValueError("fragmented segment")
            segseen.add(sid)
            summary["annotated_segments"]+=1
            if z.task_index.nunique()!=1:rejected["ambiguous_task"]+=1;continue
            task=mapping[int(z.task_index.iloc[0])]
            if not task.lower().startswith("insert "):continue
            summary["insertion_segments"]+=1
            if name in BAD:rejected["known_source_issue_recording"]+=1;continue
            if len(z)<30:rejected["shorter_than_30_rows"]+=1;continue
            # Outcome is separate and never passed to features(). Exact same first 30 rows for all.
            y=z["segment.success"].map(scalar).to_numpy()
            if len(set(y.tolist()))!=1 or y[0] not in (True,False):rejected["ambiguous_outcome"]+=1;continue
            zz=z.iloc[:30];t=zz.timestamp.to_numpy(float)
            try:
                A,B,c=features(t,matrix(zz,POSE,7),matrix(zz,FORCE,3),matrix(zz,TORQUE,3))
            except ValueError as exc:rejected[str(exc)]+=1;continue
            record=dict(id=f"{eid}:{sid}",recording=eid,recording_name=name,task=task,family=family(task),label=int(y[0]),source_path=path,source_sha256=sha,source_global_rows=[int(zz["index"].iloc[0]),int(zz["index"].iloc[-1])],source_segment_rows=[int(z["index"].iloc[0]),int(z["index"].iloc[-1])],recorded_time_s=float(t[-1]-t[0]),candidate_count=len(c))
            for a in c:
                a["source_global_rows"]=[int(zz["index"].iloc[a["start_sample"]]),int(zz["index"].iloc[a["end_sample"]])]
            # Full typed 30-row example, with measured and compensated channels separate.
            arr={"time_s":t-t[0],"source_global_index":zz["index"].to_numpy(np.int64)}
            chans={}
            for key,(w,role,unit) in OBS.items():
                av=matrix(zz,key,w);arr[key+"__value"]=av;arr[key+"__valid"]=np.isfinite(av);chans[key]={"role":role,"unit":unit,"width":w,"frame":"source_native_unregistered","resampled":True}
            segment=dict(schema=SCHEMA,source=record,channels=chans,candidates=c,contact_truth="unknown",object_pose="unknown",skill_transfer="unverified")
            summary["eligible_insertions"]+=1;summary["candidates"]+=len(c)
            yield segment,arr,A,B
    if census:print(path,"frames",len(df),"insertions accepted",summary["eligible_insertions"],flush=True)
 summary["recordings_parsed"]=len(seen)

def replay_reassemble(root,*,shard=None):
    """Yield (segment JSON, arrays, A, B) from pinned files under <raw>/reassemble.

    A single registry-relative shard needs just that file and the four metadata files.
    Exhaust the full iterator to check the recording and frame totals. No output writes.
    """
    yield from ReassembleSource(root).replay(shard)

def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def feature_binding(records,A,B):
    """Bind ordered source records (including labels) and both tensors outside X."""
    if not isinstance(records,list) or not records or any(
            not isinstance(r,dict) or not isinstance(r.get("id"),str) for r in records):
        raise ValueError("invalid segment inventory")
    if len({r["id"] for r in records})!=len(records):
        raise ValueError("empty or duplicate segment inventory")
    for x in (A,B):
        if x.dtype!=np.float64 or x.ndim!=2 or len(x)!=len(records) or not np.isfinite(x).all():
            raise ValueError("invalid feature dtype, shape, count or values")
    transform=pathlib.Path(__file__).read_text(encoding="utf-8").encode()
    context=dict(version="brown.reassemble.prefix.v1",
                 registry_sha256=hashlib.sha256(canonical(_reassemble_pins())).hexdigest(),
                 transform_sha256=hashlib.sha256(transform).hexdigest())
    rows=[]
    for i,r in enumerate(records):
        h=hashlib.sha256(canonical([context,i,r]))
        for key,x in (("A",A[i]),("B",B[i])):
            h.update(canonical([key,x.dtype.str,x.shape]))
            h.update(x.tobytes())
        rows.append(dict(id=r["id"],sha256=h.hexdigest()))
    return dict(context,rows=rows)

def reassemble(raw,out):
 files,fail,rows=manifest(raw,"reassemble")
 source=ReassembleSource(raw/"reassemble")
 meta=source.info;summary=source.counts
 paths=[p for p in source.shards if p in files]
 if any(p.startswith("meta/") and p not in files for p in source.pins):raise RuntimeError("metadata integrity missing")
 features_out=[];records=[]
 outmkdir=out/"segments";outmkdir.mkdir(parents=True,exist_ok=True)
 for segment,arr,A,B in _segments(source,paths,census=True):
    record=segment["source"];ident=record["id"].replace(":","_")
    np.savez_compressed(outmkdir/(ident+".npz"),**arr)
    jsondump(outmkdir/(ident+".json"),segment)
    records.append(record);features_out.append((A,B))
 if not records:raise ValueError("no eligible real insertion records")
 summary["full_source"]=int(source.complete() and set(files)==set(source.pins) and not fail)
 A,B=map(np.stack,zip(*features_out))
 np.savez_compressed(out/"features.npz",A=A,B=B)
 jsondump(out/"records.json",records)
 return dict(counts=dict(summary),rejected=dict(source.rejected),valid_scalar_cells=dict(source.valid),masked_scalar_cells=dict(source.invalid),acquired_files=len(files),failures=fail,expected_episodes=meta["total_episodes"],expected_frames=meta["total_frames"],source_license="CC BY 4.0",source_revision=REPOS["reassemble"][1],manifest=rows,feature_binding=feature_binding(records,A,B))
def piper(raw,out):
 files,fail,rows=manifest(raw,"piper");summary=collections.Counter();valid=collections.Counter();missing=collections.Counter()
 if "meta/info.json" not in files:return dict(failures=fail+["no info"],acquired_files=len(files),manifest=rows)
 meta=json.loads(files["meta/info.json"][0].read_text())
 d=out/"piper";d.mkdir(exist_ok=True)
 for path,(p,sha) in sorted(files.items()):
    if not path.startswith("data/"):continue
    try:
        df=pd.read_parquet(p,columns=list(PIPER)+INDEX+["next.done"])
        clock(df.timestamp,df.frame_index,df["index"])
        if df.episode_index.nunique()!=1:raise ValueError("mixed recording")
        eid=int(df.episode_index.iloc[0]);arr={"time_s":df.timestamp.to_numpy(float)-float(df.timestamp.iloc[0]),"source_global_index":df["index"].to_numpy(np.int64),"source_terminal":df["next.done"].to_numpy(bool)}
        channels={}
        for key,(w,role,unit) in PIPER.items():
            a=matrix(df,key,w);arr[key+"__value"]=a;arr[key+"__valid"]=np.isfinite(a)
            valid[key]+=int(np.isfinite(a).sum());missing[key]+=int(np.isnan(a).sum())
            channels[key]=dict(width=w,role=role,unit=unit,frame="source_native_unregistered")
        np.savez_compressed(d/f"{eid}.npz",**arr);jsondump(d/f"{eid}.json",dict(schema=SCHEMA,source_path=path,source_sha256=sha,channels=channels,outcome="unknown",contact_truth="unknown",skill_transfer="unverified"))
        summary["episodes"]+=1;summary["frames"]+=len(df)
    except Exception as exc:fail.append(dict(path=path,error=str(exc)))
 return dict(counts=dict(summary),acquired_files=len(files),valid_scalar_cells=dict(valid),masked_scalar_cells=dict(missing),failures=fail,expected_episodes=meta["total_episodes"],expected_frames=meta["total_frames"],manifest=rows)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("raw",type=pathlib.Path);p.add_argument("out",type=pathlib.Path)
    p.add_argument("--dataset",choices=["reassemble","piper"],required=True)
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    r=(reassemble if a.dataset=="reassemble" else piper)(a.raw,a.out)
    jsondump(a.out/(a.dataset+"_summary.json"),r)
    print({k:v for k,v in r.items() if k not in ("manifest","valid_scalar_cells","masked_scalar_cells","feature_binding")})
