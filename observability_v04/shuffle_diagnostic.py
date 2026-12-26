"""POST H2 diagnostic: adjacent vs distant shuffled board snapshots.
Not a new acceptance test; no recalibration or fitting of frame transforms.
"""
import argparse,collections,json,pathlib
import numpy as np
import pandas as pd
from audit import read_poses,fold
from geometry import inverse,transform
def main(a):
 records=json.loads(a.records.read_text());meta=json.loads((a.raw/"meta/splits.json").read_text());names={x["recording"] for x in meta.values()}
 boards,_=read_poses(a.poses,names);boards={k:v["T"] for k,v in boards.items() if k in names}
 expected=json.loads((a.out/"geometry_results.json").read_text())["diagnostic"];ids={r["id"] for r in expected["predictions"]}
 by=collections.defaultdict(list)
 for r in records:
  if r["id"] in ids:by[r["source_path"]].append(r)
 rows=[]
 for p,rs in sorted(by.items()):
  d=pd.read_parquet(a.raw/p,columns=["index","observation.state.ee_pose"]).set_index("index")
  for r in rs:
   e=r["source_segment_rows"][-1];x=np.median(np.stack(d.loc[e-4:e,"observation.state.ee_pose"])[:,:3],axis=0)
   rows.append((r["recording_name"],r["task"],fold(r["recording"]),x))
 n=len(rows);assert n==expected["evaluated"]
 names=sorted(boards);task=np.array([r[1] for r in rows]);folds=np.array([r[2] for r in rows]);xyz=np.stack([r[3] for r in rows]);groups=sorted(set(task))
 def run(mapping):
  T=[boards[mapping[r[0]]] for r in rows]
  x=np.stack([transform(inverse(b),v) for b,v in zip(T,xyz)]);medians=[]
  for g in groups:
   errors=[]
   for f in range(5):
    tr=(task==g)&(folds!=f);te=(task==g)&(folds==f)
    if not tr.any() or not te.any():continue
    # all H2 evaluated rows are present; original experiment had no no-reference rows
    errors.extend(np.linalg.norm(x[te]-np.median(x[tr],axis=0),axis=1).tolist())
   medians.append(float(np.median(errors)))
  p=np.array([np.linalg.norm(boards[k][:3,3]-boards[mapping[k]][:3,3]) for k in names])
  return {"macro_residual":float(np.mean(medians)),"median_board_translation_difference_native":float(np.median(p))}
 adj={k:names[(i+1)%len(names)] for i,k in enumerate(names)}
 rs=[]
 for seed in range(20):
  perm=np.random.default_rng(seed).permutation(len(names));m={names[i]:names[j] for i,j in zip(perm,np.roll(perm,1))}
  rs.append({"seed":seed,**run(m)})
 out={"status":"POST_HOC_DESCRIPTIVE_ONLY","control_adjacent":run(adj),"correct":run({k:k for k in names}),"random_derangements":rs,"median_random_macro_residual":float(np.median([r["macro_residual"] for r in rs])),"median_random_board_translation_difference_native":float(np.median([r["median_board_translation_difference_native"] for r in rs])),"limitation":"Uses known successful endpoints and same data, not calibration or held external proof."}
 (a.out/"shuffle_diagnostic.json").write_text(json.dumps(out,indent=2));print({k:v for k,v in out.items() if k!="random_derangements"})
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("--poses",type=pathlib.Path,required=True);p.add_argument("--raw",type=pathlib.Path,required=True);p.add_argument("--records",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);main(p.parse_args())
