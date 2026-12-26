"""Native asynchronous sensor audit, no time repair or fabricated contact truth."""
import argparse,collections,hashlib,json,pathlib
import h5py
import numpy as np
def dump(p,d):p.write_text(json.dumps(d,indent=2,allow_nan=False))
def clock(t):
 t=np.asarray(t,float)
 if t.ndim!=1 or len(t)<2 or not np.isfinite(t).all():raise ValueError("invalid timestamp shape/nonfinite")
 dt=np.diff(t)
 if np.any(dt<=0):raise ValueError(f"non-increasing clock ({int(np.sum(dt<=0))} intervals)")
 return t,dict(samples=len(t),duration_s=float(t[-1]-t[0]),median_dt_s=float(np.median(dt)),median_hz=float(1/np.median(dt)),mean_hz=float((len(t)-1)/(t[-1]-t[0])),p90_dt_s=float(np.quantile(dt,.9)),max_dt_s=float(dt.max()),first_timestamp=float(t[0]),last_timestamp=float(t[-1]))
def nearest(t,grid):
 i=np.searchsorted(t,grid);right=np.minimum(i,len(t)-1);left=np.maximum(i-1,0)
 return np.where(np.abs(t[left]-grid)<=np.abs(t[right]-grid),left,right)
def peak_window(t,x,start,end):
 if not np.isfinite([start,end]).all() or end-start<1:raise ValueError("window under 1 second/invalid")
 if t[0]>start or t[-1]<end:raise ValueError("incomplete source clock coverage")
 l=np.searchsorted(t,start);r=np.searchsorted(t,end,side="right")
 if r-l<2:raise ValueError("insufficient native samples")
 ts=t[l:r];v=np.linalg.norm(x[l:r],axis=1)
 grid=start+np.arange(int(np.floor((end-start)*30))+1)/30
 ix=nearest(ts,grid);offset=np.abs(ts[ix]-grid);peak=float(v.max());down=float(v[ix].max())
 if peak<=0:raise ValueError("zero peak, loss undefined")
 if down>peak+1e-12:raise ValueError("sample-subset invariant violated")
 return dict(native_samples=int(r-l),grid_samples=len(grid),unique_sampled=len(np.unique(ix)),source_peak_index=int(l+np.argmax(v)),sampled_peak_index=int(l+ix[np.argmax(v[ix])]),native_peak=peak,sampled_peak=down,fractional_peak_loss=max(0.,(peak-down)/peak),offset_median_s=float(np.median(offset)),offset_p90_s=float(np.quantile(offset,.9)),offset_max_s=float(offset.max()))
def audit_file(path,e):
 if hashlib.sha256(path.read_bytes()).hexdigest()!=e["sha256"]:raise ValueError("raw HDF5 SHA mismatch")
 a=dict(recording=path.stem,sha256=e["sha256"],streams={},rejected_streams={},segments=[],windows=[],time_basis="source numeric timestamp; seconds consistency checked against source hand-camera cadence; synchronization offset uncalibrated")
 with h5py.File(path,"r") as f:
  ts=f["timestamps"];rs=f["robot_state"];valid={}
  # Native hand frames give a cadence sanity check, not proof of clock synchronization.
  ht,hw=clock(np.asarray(ts["hand"]));a["hand_clock"]=hw
  if not 15<=hw["median_hz"]<=60:raise ValueError("source timestamp scale inconsistent with nominal hand camera")
  for key in rs:
   try:
    x=np.asarray(rs[key],float);t,w=clock(np.asarray(ts[key]))
    if x.ndim!=2 or len(x)!=len(t) or not np.isfinite(x).all():raise ValueError("invalid shape/nonfinite sensor")
    w["width"]=x.shape[1];w["source_unit"]="source_native_unknown"
    w["role"]="measured" if key.startswith("measured_") else "compensated" if key.startswith("compensated_") else "source_native"
    a["streams"][key]=w;valid[key]=(t,x)
   except Exception as err:a["rejected_streams"][key]=str(err)
  for key in f["segments_info"]:
   z=f["segments_info"][key]
   text=z["text"][()];text=text.decode("utf-8") if isinstance(text,bytes) else str(text)
   start=float(z["start"][()]);end=float(z["end"][()]);y=bool(z["success"][()])
   if not text.strip().lower().startswith("insert "):continue
   seg=dict(segment_id=key,task=text,start=start,end=end,duration_s=end-start,source_success_annotation=y)
   a["segments"].append(seg)
   for k in ("measured_force","compensated_base_force","measured_torque","compensated_base_torque"):
    w={"segment_id":key,"task":text,"stream":k,"source_unit":"source_native_unknown","contact_truth":"unknown"}
    try:
     if k not in valid:raise ValueError(a["rejected_streams"].get(k,"stream unavailable"))
     t,x=valid[k]
     if x.shape[1]!=3:raise ValueError("not 3-axis")
     w.update(peak_window(t,x,start,end),status="measured")
    except Exception as err:w.update(status="excluded",reason=str(err))
    a["windows"].append(w)
 return a
def main(raw,out):
 m=json.loads((raw/"member_manifest.json").read_text());a=[];fail=[]
 for e in m["entries"]:
  if e["status"]!="acquired":fail.append(e);continue
  try:a.append(audit_file(raw/e["local_file"],e))
  except Exception as exc:fail.append(dict(name=e["name"],error=str(exc)))
 stats={}
 for key in ("measured_force","compensated_base_force","measured_torque","compensated_base_torque"):
  windows=[w for r in a for w in r["windows"] if w["stream"]==key and w["status"]=="measured"]
  loss=np.array([w["fractional_peak_loss"] for w in windows])
  stats[key]=dict(windows=len(windows),median_loss=float(np.median(loss)) if len(loss) else None,p90_loss=float(np.quantile(loss,.9)) if len(loss) else None,max_loss=float(loss.max()) if len(loss) else None,loss_gt_10pct=int(np.sum(loss>.1)),loss_gt_25pct=int(np.sum(loss>.25)),worst_sampling_offset_s=max((w["offset_max_s"] for w in windows),default=None))
 out.mkdir(parents=True,exist_ok=True)
 result=dict(status="BOUNDED_NATIVE_AUDIT" if len(a)==2 else "INCOMPLETE",recordings=a,failures=fail,stats=stats,range_bytes=m["received_bytes"],range_requests=m["range_requests"],limitations="Two smallest eligible recordings, no population claim; regular 30 Hz proxy, NOT exact derivative resampling, no independent calibration/contact truth.")
 dump(out/"native_results.json",result);print(result["status"],"recordings",len(a),"failure",fail,"stats",stats,flush=True)
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("raw",type=pathlib.Path);p.add_argument("out",type=pathlib.Path);a=p.parse_args();main(a.raw,a.out)
