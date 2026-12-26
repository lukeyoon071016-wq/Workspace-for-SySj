"""Official static pose evidence and conditional endpoint diagnostic (not calibration)."""
import argparse,collections,hashlib,json,pathlib,zipfile
import numpy as np
import pandas as pd
from geometry import pose,inverse,transform,capability_report,FrameGraph,Edge
MD5="2f3f86b65dc6312b504072a2460314c2"
def dump(p,d):p.write_text(json.dumps(d,indent=2,allow_nan=False))
def read_poses(path,recordings):
 b=path.read_bytes()
 if hashlib.md5(b).hexdigest()!=MD5:raise ValueError("official poses ZIP checksum mismatch")
 a={};bad=[];names=set()
 with zipfile.ZipFile(path) as z:
  for n in z.namelist():
   if not n.endswith("_poses.json"):continue
   key=pathlib.PurePosixPath(n).name.removesuffix("_poses.json")
   if key in names:raise ValueError("duplicate recording pose")
   names.add(key)
   try:
    d=json.loads(z.read(n));p,q=d["NIST_Board1"];T,norm=pose(p,q)
    a[key]=dict(source_member=n,source_member_sha256=hashlib.sha256(z.read(n)).hexdigest(),xyz=p,quat_xyzw=q,quat_norm=norm,T=T,role="source_measured_static_snapshot",frame="source_world_or_Robot_base_unresolved",unit="source_native_unknown")
   except Exception as e:bad.append({"recording":key,"reason":str(e)})
 return a,{"archive_sha256":hashlib.sha256(b).hexdigest(),"archive_md5":hashlib.md5(b).hexdigest(),"zip_json_count":len(names),"valid_pose_count":len(a),"invalid":bad,"derivative_recordings":len(recordings),"matched_valid":len(recordings&set(a)),"missing_or_invalid_recordings":sorted(recordings-set(a)),"unmatched_pose_names":sorted(set(a)-recordings)}
def fold(e):return int(hashlib.sha256(str(e).encode()).hexdigest(),16)%5
def diagnostic(records,boards,raw):
 # Use exact successful source annotation and last five existing rows; no endpoint known prospectively.
 all_names=sorted(boards);shift={n:all_names[(i+1)%len(all_names)] for i,n in enumerate(all_names)}
 by=collections.defaultdict(list);skipped=collections.Counter()
 for r in records:
  if r["label"]!=1:continue
  if r["recording_name"] not in boards:skipped["no_valid_static_board"]+=1;continue
  by[r["source_path"]].append(r)
 rows=[]
 for path,rs in sorted(by.items()):
  df=pd.read_parquet(raw/path,columns=["index","observation.state.ee_pose"]).set_index("index",drop=False)
  for r in rs:
   end=r["source_segment_rows"][-1];z=df.loc[end-4:end]
   try:
    if len(z)!=5 or not np.array_equal(z["index"],np.arange(end-4,end+1)):raise ValueError("bad_end_rows")
    a=np.stack(z["observation.state.ee_pose"]).astype(float)
    if a.shape!=(5,7) or not np.isfinite(a).all():raise ValueError("bad_end_pose")
    x=np.median(a[:,:3],axis=0);name=r["recording_name"];b=boards[name]["T"];d=boards[shift[name]]["T"]
    rows.append(dict(id=r["id"],task=r["task"],recording=r["recording"],recording_name=name,source_shard=path,end_idx=end,xyz_native=x,A=x,B=x-b[:3,3],C=transform(inverse(b),x),D=transform(inverse(d),x),shuffle_recording=shift[name]))
   except Exception as e:skipped[str(e)]+=1
 predictions=[];refskip=0
 for task in sorted({r["task"] for r in rows}):
  pool=[r for r in rows if r["task"]==task]
  for f in range(5):
   tr=[r for r in pool if fold(r["recording"])!=f];te=[r for r in pool if fold(r["recording"])==f]
   if len(tr)<5 or len({r["recording"] for r in tr})<3:refskip+=len(te);continue
   assert not ({r["recording"] for r in tr}&{r["recording"] for r in te})
   refs={k:np.median(np.stack([r[k] for r in tr]),axis=0) for k in "ABCD"}
   for r in te:
    predictions.append({k:v for k,v in r.items() if k not in "ABCD" and k!="xyz_native"}|{"fold":f,"reference_n":len(tr),"reference_recordings":len({r["recording"] for r in tr}),"residual":{k:float(np.linalg.norm(r[k]-refs[k])) for k in "ABCD"}})
 groups=[]
 for task in sorted({r["task"] for r in predictions}):
  p=[r for r in predictions if r["task"]==task]
  groups.append({"task":task,"n":len(p),"recordings":len({r["recording"] for r in p}),"median":{k:float(np.median([r["residual"][k] for r in p])) for k in "ABCD"}})
 macro={k:float(np.mean([r["median"][k] for r in groups])) for k in "ABCD"} if groups else {}
 pooled={k:{str(q):float(np.quantile([r["residual"][k] for r in predictions],q)) for q in (.1,.5,.9)} for k in "ABCD"} if predictions else {}
 supported=bool(len(groups)>=5 and len(predictions)>=100 and macro["C"]<=.8*macro["A"] and macro["C"]<=.8*macro["D"])
 return {"status":"CONDITIONAL_CONSISTENCY_ONLY" if supported else "NOT_SUPPORTED","units":"source_native_unknown; common-frame/unit identity assumed only for diagnostic","success_records_available":sum(r["label"]==1 for r in records),"valid_endpoint_rows":len(rows),"skipped":dict(skipped),"no_reference":refskip,"evaluated":len(predictions),"groups":groups,"macro_mean_of_task_medians":macro,"pooled_quantiles":pooled,"predictions":predictions}
def main(args):
 meta=json.loads((args.raw/"meta/splits.json").read_text());recordings={x["recording"] for x in meta.values()}
 boards,coverage=read_poses(args.poses,recordings)
 records=json.loads(args.records.read_text());res=diagnostic(records,{n:v for n,v in boards.items() if n in recordings},args.raw)
 facts={"static_board_snapshot_matches_recording":coverage["matched_valid"]==coverage["derivative_recordings"],"base_to_board_verified":False,"tool_to_object_verified":False,"target_pose_geometry_verified":False,"wrench_unit_frame_origin_verified":False,"clock_alignment_verified":False,"independent_contact_effect_label":False,"calibration_uncertainty_verified":False}
 frame_queries={}
 for name in sorted(recordings&set(boards)):
  b=boards[name];g=FrameGraph()
  g.add(Edge("source_mocap_world_unresolved","board",b["T"],b["source_member_sha256"],name,"source_native_unknown","documented",None,None))
  frame_queries[name]=g.resolve("controller_base","board",name,0.)["status"]
 args.out.mkdir(parents=True,exist_ok=True)
 dump(args.out/"pose_index.json",{k:{f:v for f,v in a.items() if f!="T"} for k,a in boards.items()})
 dump(args.out/"geometry_results.json",{"coverage":coverage,"facts":facts,"capability":capability_report(facts),"frame_queries":frame_queries,"diagnostic":res})
 print("coverage",coverage,"gate",capability_report(facts),flush=True)
 print("conditional",res["status"],res["evaluated"],res["macro_mean_of_task_medians"],len(res["groups"]),flush=True)
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("--poses",type=pathlib.Path,required=True);p.add_argument("--raw",type=pathlib.Path,required=True);p.add_argument("--records",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);main(p.parse_args())
