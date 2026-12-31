"""Brown v0.2: explicit typed channels. Observations != commands != labels != estimates."""
import argparse, csv, hashlib, io, json, pathlib
from collections import Counter
import numpy as np
import pandas as pd

SCHEMA="brown-project.experience.v0.2"
ROLES={"measured","command","derived","estimated","annotation","source_native","reserved","unavailable"}
ARM_N={"omx":4,"so101":5,"franka":7}
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def strict_time(t):
    raw=np.asarray(t)
    if raw.dtype.kind not in "iuf" or raw.ndim!=1 or not len(raw):raise ValueError("missing or non-numeric clock")
    with np.errstate(over="ignore",invalid="ignore"):
        t=raw.astype(np.float64,copy=False)
        if not np.isfinite(t).all() or not np.array_equal(t.astype(raw.dtype,copy=False),raw):
            raise ValueError("nonfinite or inexact clock")
        elapsed=t-t[0]
    if not np.isfinite(elapsed).all() or np.any(elapsed[1:]<=elapsed[:-1]):
        raise ValueError("duplicate, reversed or unrepresentable elapsed clock")
    return elapsed
def matrix(df,cols):
    missing=set(cols)-set(df.columns)
    if missing:raise ValueError("required columns missing: "+str(sorted(missing)))
    return df[cols].to_numpy(dtype=float)
def layout(rows):return {"schema":SCHEMA,"n":len(rows),"source_row":np.asarray(rows,dtype=np.int64),"channels":{},"unknown_object_state":["pose","held","contact_geometry","task_success"]}
def add(e,name,values,fields,role,unit,frame=None,scale=1.0,sentinel=None,valid_override=None):
    if role not in ROLES:raise ValueError("unsupported role")
    a=np.asarray(values,dtype=float)
    if a.ndim==1:a=a[:,None]
    if a.ndim!=2 or a.shape!=(e["n"],len(fields)):raise ValueError(name+" shape mismatch")
    valid=np.isfinite(a)
    if sentinel is not None:valid &= a!=sentinel
    if valid_override is not None:valid &= valid_override
    if role in {"reserved","unavailable"}:valid[:]=False
    v=np.where(valid,a*scale,np.nan)
    if not np.isfinite(v[valid]).all():raise ValueError("scale overflow")
    e["channels"][name]={"v":v,"valid":valid,"role":role,"unit":unit,"frame":frame,"fields":list(fields),"scale":scale,"sentinel":sentinel}
def read_nad_csv(raw):
    """CSV values plus physical record line spans; empty lines are not records.
    Reject malformed rows rather than silently shifting row provenance."""
    text=raw.decode("utf-8-sig") if isinstance(raw,bytes) else pathlib.Path(raw).read_bytes().decode("utf-8-sig")
    reader=csv.reader(io.StringIO(text,newline=""),strict=True)
    starts=[];ends=[];header=None;prev=0
    for row in reader:
        start=prev+1;end=reader.line_num;prev=end
        if not row or (len(row)==1 and not row[0].strip()):continue
        if header is None:
            header=row
            if len(set(header))!=len(header):raise ValueError("duplicate CSV header")
            continue
        if len(row)!=len(header):raise ValueError("CSV field count mismatch")
        starts.append(start);ends.append(end)
    if header is None:raise ValueError("CSV header absent")
    df=pd.read_csv(io.StringIO(text,newline=""))
    if list(df.columns)!=header or len(df)!=len(starts):raise ValueError("CSV parser/physical record mismatch")
    df.attrs["source_line_start"]=np.asarray(starts,dtype=np.int64)
    df.attrs["source_line_end"]=np.asarray(ends,dtype=np.int64)
    return df

def nad(df,spec):
    robot=spec["robot"];n=ARM_N[robot];total=n if robot=="franka" else n+1; e=layout(df.attrs.get("source_line_start",np.arange(2,len(df)+2)));e["time_s"]=strict_time(df.timestamp)
    end=df.attrs.get("source_line_end")
    if end is not None and not np.array_equal(end,e["source_row"]):add(e,"source_csv_end_line",end,["csv_record_end_line"],"source_native","index")
    used={"timestamp"}
    def group(name,cols,role,unit,frame=None,scale=1.,sentinel=None):
        add(e,name,matrix(df,cols),cols,role,unit,frame,scale,sentinel);used.update(cols)
    def numbered(prefix,count,start=1):return [prefix+str(i) for i in range(start,count+1)]
    group("arm_joint_position",numbered("pos",n),"measured","rad","robot_native_joint_axes")
    group("arm_joint_velocity",numbered("vel",n),"measured","rad/s","robot_native_joint_axes",2*np.pi/4096 if robot=="so101" else 1)
    if robot!="franka":
        group("jaw_motor_position",["pos"+str(total)],"measured","rad","robot_native_joint_axes")
        group("jaw_motor_velocity",["vel"+str(total)],"measured","rad/s","robot_native_joint_axes",2*np.pi/4096 if robot=="so101" else 1)
        group("command_joint_position",numbered("goal_pos",total),"command","rad","robot_native_joint_axes")
        group("motor_current",numbered("current",total),"measured" if robot=="omx" else "source_native","A" if robot=="omx" else "register_count",scale=.001 if robot=="omx" else 1)
        group("motor_temperature",numbered("temp",total),"measured","degC")
        group("bus_voltage",numbered("volts",total),"measured","V",scale=.1 if robot=="so101" else 1)
        if robot=="omx":
            group("jaw_aperture",["aperture"],"derived","m",scale=.001)
            group("command_jaw_aperture",["goal_aperture"],"command","m",scale=.001)
            group("pwm_register",numbered("pwm",total),"source_native","register_count")
            group("reserved_gripper_force",["force_gripper_"+x for x in "xyz"],"reserved","N")
        else:group("motor_load_register",numbered("load",total),"source_native","register_count")
    else:
        group("jaw_width_normalized",["gripper_width"],"measured","normalized_ratio")
        group("command_joint_position",numbered("cmd_pos",n),"command","rad","robot_native_joint_axes")
        group("command_joint_velocity",numbered("vel_d",n),"command","rad/s","robot_native_joint_axes")
        group("command_joint_torque",numbered("tau_d",n),"command","N*m","robot_native_joint_axes")
        group("joint_torque",numbered("tau",n),"measured","N*m","robot_native_joint_axes")
        group("external_joint_torque",numbered("tau_ext",n),"estimated","N*m","robot_native_joint_axes")
        group("motor_position",numbered("motor_pos",n),"measured","rad","robot_native_motor_axes")
        group("motor_velocity",numbered("motor_vel",n),"measured","rad/s","robot_native_motor_axes")
        group("external_tool_torque",["torque_ext_"+x for x in "xyz"],"estimated","N*m","source_native_unregistered")
        group("source_lifting_flag",["lifting"],"annotation","boolean01")
    role={"payload":"annotation","measured":"measured","missing":"unavailable"}[spec["kind"]]
    name={"payload":"payload_weight_label","measured":"tool_force","missing":"unavailable_force"}[spec["kind"]]
    group(name,["force_"+x for x in "xyz"],role,"N","source_native_unregistered",sentinel=-999)
    # No unknown column is silently discarded. Unknown meanings stay native and unregistered.
    for col in sorted(set(df.columns)-used):group("native_"+col,[col],"source_native","unknown")
    e["source"]=spec.copy();e["episode_id"]=spec["id"];return e
def aloha(df,spec,meta):
    if meta.get("total_episodes") is None:raise ValueError("missing official metadata")
    required={"episode_index","frame_index","timestamp","observation.state","action","next.done","task_index","index"}
    if not required.issubset(df.columns):raise ValueError("ALOHA fields absent "+str(required-set(df.columns)))
    for eid,g in df.groupby("episode_index",sort=False):
        # group must be contiguous, in source order, complete frame ordering
        pos=g.index.to_numpy();frames=g.frame_index.to_numpy()
        if np.any(np.diff(pos)!=1) or not np.array_equal(frames,np.arange(len(frames))):raise ValueError("fragmented episode "+str(eid))
        if g.task_index.nunique()!=1:raise ValueError("mixed-task episode")
        e=layout(pos);e["time_s"]=strict_time(g.timestamp)
        for field,name,role in (("observation.state","robot_native_state","source_native"),("action","robot_native_action","command")):
            shape=meta["features"][field]["shape"]
            names=meta["features"][field]["names"]["motors"]
            a=np.stack(g[field].to_numpy())
            if list(a.shape[1:])!=shape:raise ValueError("metadata shape mismatch")
            # Official metadata names motors but does not declare units or mapping.
            add(e,name,a,names,role,"source_native_unknown","robot_native_unregistered")
        for f,name,role,unit in (("next.done","source_terminal","annotation","boolean01"),("task_index","source_task_index","annotation","index"),("frame_index","source_frame_index","source_native","index"),("index","source_global_index","source_native","index")):
            add(e,name,g[f].to_numpy(),[f],role,unit)
        e["source"]=spec.copy();e["episode_id"]=f'{spec["id"]}_{eid}';yield e
def motion_candidates(e):
    c=e["channels"].get("arm_joint_position")
    if c is None:return None,[]       # no inference on unknown ALOHA units/axes
    t=e["time_s"];q=c["v"]
    dt=np.diff(t);valid=(dt<=0.5)&c["valid"][:-1].all(axis=1)&c["valid"][1:].all(axis=1)
    speed=np.full(len(dt),np.nan)
    speed[valid]=np.sqrt(np.mean((np.diff(q,axis=0)[valid]/dt[valid,None])**2,axis=1))
    if not valid.any():return speed,[]
    high=max(0.02,0.15*np.quantile(speed[valid],0.9))
    states=np.where(valid,np.where(speed>=high,1,0),-1)
    out=[];start=0
    for stop in range(1,len(states)+1):
        if stop==len(states) or states[stop]!=states[start]:
            if states[start]>=0:
                out.append({"kind":"motion" if states[start] else "dwell","start_sample":int(start),"end_sample":int(stop),"start_s":float(t[start]),"end_s":float(t[stop]),"source_rows":[int(e["source_row"][start]),int(e["source_row"][stop])],"threshold_rad_s":float(high),"status":"kinematic_candidate_only","object_effect":"unknown","transfer":"unverified"})
            start=stop
    return speed,out
def semantic_summary(e,candidates):
    return {"episode_id":e["episode_id"],"robot":e["source"]["robot"],"n":e["n"],"duration_s":float(e["time_s"][-1]),"channels":{k:{"role":c["role"],"unit":c["unit"],"width":c["v"].shape[1],"valid_cells":int(c["valid"].sum()),"missing_cells":int(c["valid"].size-c["valid"].sum()),"source_fields":c["fields"],"frame":c["frame"]} for k,c in e["channels"].items()},"candidate_counts":dict(Counter(x["kind"] for x in candidates)),"unknown_object_state":e["unknown_object_state"]}
def write(e,candidates,out):
    out.mkdir(parents=True,exist_ok=True); base=out/e["episode_id"]
    arrays={"time_s":e["time_s"],"source_row":e["source_row"]}
    channels={}
    for k,c in e["channels"].items():
        arrays[k+"__value"]=c["v"];arrays[k+"__valid"]=c["valid"]
        channels[k]={a:v for a,v in c.items() if a not in {"v","valid"}}
    np.savez_compressed(str(base)+".npz",**arrays)
    meta={k:v for k,v in e.items() if k not in {"source_row","time_s","channels"}}
    meta.update(channels=channels,candidates=candidates)
    pathlib.Path(str(base)+".json").write_text(json.dumps(meta,indent=2,allow_nan=False),encoding="utf-8",newline="\n")
def load_all(raw,out=None):
    manifest=json.loads((raw/"manifest.json").read_text(encoding="utf-8"))
    es=[];fail=[];meta=None
    for spec in manifest:
        if spec["status"]!="acquired":fail.append({"id":spec["id"],"error":spec.get("error")});continue
        path=raw/spec["file"]
        try:
            if digest(path)!=spec["sha256"]:raise ValueError("source SHA mismatch")
            if spec["kind"]=="metadata":meta=json.loads(path.read_text(encoding="utf-8"));continue
            if spec["robot"]=="aloha":continue
            e=nad(read_nad_csv(path),spec); _,cand=motion_candidates(e)
            if out:write(e,cand,out)
            es.append(e)
        except Exception as exc:fail.append({"id":spec["id"],"error":str(exc)})
    for spec in manifest:
        if spec["robot"]!="aloha" or spec["kind"]!="trajectory" or spec["status"]!="acquired":continue
        try:
            path=raw/spec["file"]
            if digest(path)!=spec["sha256"]:raise ValueError("source SHA mismatch")
            if meta is None:raise ValueError("metadata missing")
            ee=list(aloha(pd.read_parquet(path),spec,meta))
            if len(ee)!=meta["total_episodes"] or sum(e["n"] for e in ee)!=meta["total_frames"]:raise ValueError("ALOHA cardinality mismatch")
            for e in ee:
                if out:write(e,[],out)
            es.extend(ee)
        except Exception as exc:fail.append({"id":spec["id"],"error":str(exc)})
    return es,fail
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("raw",type=pathlib.Path);p.add_argument("out",type=pathlib.Path);a=p.parse_args()
    es,fail=load_all(a.raw,a.out);print("converted",len(es),"failed",fail)
    (a.out/"summary.json").write_text(json.dumps({"episodes":[semantic_summary(e,motion_candidates(e)[1]) for e in es],"failures":fail},indent=2))
