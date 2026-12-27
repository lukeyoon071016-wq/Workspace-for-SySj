"""Actual-source semantic audit and narrow repeated-development offline A/B/C benchmark."""
import argparse,collections,json,pathlib,sys
import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.metrics import balanced_accuracy_score
from core import Catalog,file_sha,safe_path,ROOT
sys.path.insert(0,str(ROOT))
from real_data.protocol import assessment, check_inventory, fold
def features(t,x):
 d=t[-1]-t[0];mid=(t-t[0])/d
 return np.r_[d,x.mean(),x.std(),np.quantile(x,[.1,.25,.5,.75,.9,.95]),x.max(),[x[(mid>=j/16)&(mid<((j+1)/16))].mean() if np.any((mid>=j/16)&(mid<((j+1)/16))) else 0. for j in range(16)]]
def run(c,raw,legacy=False):
 m=json.loads((raw/"manifest.json").read_bytes());by={r["id"]:r for r in m};catalog=[j for j in c.list() if j["dataset"]=="NAD" and j["source_integrity"]=="source_bytes_checked"];counts=collections.Counter();rows=[];fail=[]
 if len(by)!=len(m):raise ValueError("duplicate source manifest entries")
 for r in catalog:
  s=by[r["source_episode"]];p=safe_path(raw,s["file"])
  if r["qualification"]["qualification"]!="verified_replay" or file_sha(p)!=s["sha256"] or s["sha256"]!=r["source_sha256"]:
   raise ValueError("source replay required; re-ingest with --raw")
  df=pd.read_csv(p);counts["actual_csv_files"]+=1;f=[k for k in ("force_x","force_y","force_z") if k in df]
  counts["finite_force_sentinel"]+=int((df[f]==-999).sum().sum());g=[k for k in df if k.startswith("force_gripper_")]
  counts["finite_reserved_zero"]+=int((df[g]==0).sum().sum());counts["finite_reserved_all"]+=int(np.isfinite(df[g]).sum().sum())
  for k,q in r["quality"]["channels"].items():
   if k in ("payload_weight_label","unavailable_force","tool_force","reserved_gripper_force"):
    counts["brown_"+k+"_valid"]+=q["valid"];counts["brown_"+k+"_masked"]+=q["masked"]
  if s["robot"] not in ("omx","so101") or s["kind"]!="payload" or s["mass_g"] not in (200,300,400) or s["task"] not in ("lift_hold","pick_place"):continue
  try:
   meta,a=c.get(r["id"],True);n=4 if s["robot"]=="omx" else 5
   if meta["qualification"]["qualification"]!="verified_replay":raise ValueError("expired replay evidence")
   v=df[[f"vel{i}" for i in range(1,n+1)]].to_numpy(float);w=a["arm_joint_velocity__value"];mask=a["arm_joint_velocity__valid"];t=a["time_s"]
   if not (np.isfinite(v).all() and mask.all() and w.shape==v.shape):raise ValueError("invalid velocity")
   x=np.sqrt(np.mean(v*v,axis=1));z=np.sqrt(np.mean(w*w,axis=1));scale=max(np.quantile(x,.9),1e-12)
   rows.append(dict(id=r["id"],episode=s["id"],sha256=s["sha256"],split=s["split"],robot=s["robot"],task=s["task"],mass=s["mass_g"],A=features(t,x),B=features(t,x/scale),C=features(t,z)))
  except Exception as e:fail.append({"id":r["id"],"error":str(e)})
 rows.sort(key=lambda r:r["id"]);runs=[];complete=check_inventory(rows)
 for robot in ("omx","so101"):
  for held in (200,300,400):
   te,src,pool=fold(rows,robot,held,legacy)
   if len({r["task"] for r in te})!=2 or len({r["task"] for r in src})!=2:continue
   for k in (1,2,4,8):
    if min(map(len,pool.values()))<k:continue
    for seed in range(5):
     rng=np.random.default_rng(seed);tr=src+[pool[t][i] for t in pool for i in rng.choice(len(pool[t]),k,replace=False)]
     assert not {r["id"] for r in te}&{r["id"] for r in tr}
     y=[int(r["task"]=="pick_place") for r in tr];yt=[int(r["task"]=="pick_place") for r in te];res=dict(target_robot=robot,held_mass_g=held,k=k,seed=seed,test_n=len(te))
     res.update(test_ids=[r["episode"] for r in te],target_ids=[r["episode"] for r in tr[len(src):]])
     for v in "ABC":
      clf=make_pipeline(StandardScaler(),LogisticRegression(C=1,max_iter=1000,random_state=0))
      clf.fit(np.stack([r[v] for r in tr]),y);res[v]=float(balanced_accuracy_score(yt,clf.predict(np.stack([r[v] for r in te]))))
     runs.append(res)
 byk={str(k):{v:float(np.mean([r[v] for r in runs if r["k"]==k])) for v in "ABC"} for k in (1,2,4,8) if any(r["k"]==k for r in runs)}
 primary=byk.get("1",{});full=complete and len(runs)==120 and not fail
 ok=full and primary["C"]-primary["A"]>=.05 and primary["C"]-primary["B"]>=.05
 verdict=assessment(primary,full,legacy,ok,runs)
 return dict(quality=dict(counts),learning=dict(**verdict,episodes=len(rows),fitted_models=3*len(runs),by_k=byk,failures=fail,records=runs,limitation="Reused development corpus, two tasks recognized offline; no policy or savings claim"))
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("catalog");p.add_argument("raw",type=pathlib.Path);p.add_argument("out",type=pathlib.Path);p.add_argument("--legacy",action="store_true",help="reproduce historical mass-only folds");a=p.parse_args();r=run(Catalog(a.catalog),a.raw,a.legacy);a.out.write_text(json.dumps(r,indent=2));print(r["quality"],{k:v for k,v in r["learning"].items() if k!="records"})
