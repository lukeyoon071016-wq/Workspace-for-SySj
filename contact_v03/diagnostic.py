"""Post-primary descriptive separability diagnostic. NOT early prediction.
Compare last 30 source-annotated rows to the same eligible early rows, same splits.
End-boundary availability is an oracle and may depend on outcome; no confirmatory claims.
"""
import argparse,collections,json,pathlib
import numpy as np
if __package__:
 from .contact import POSE,FORCE,TORQUE,matrix,features
 from .evaluate import verified_features,_score_folds
else:
 from contact import POSE,FORCE,TORQUE,matrix,features
 from evaluate import verified_features,_score_folds

def main(raw,out):
 records,early_a,early_b,proof,source=verified_features(out,raw)
 by=collections.defaultdict(list)
 for j,r in enumerate(records):by[r["source_path"]].append((j,r))
 chosen=[];A=[];B=[];skipped=[]
 for path,rr in sorted(by.items()):
  df=source.parquet(path,columns=["index","timestamp",POSE,FORCE,TORQUE]).set_index("index",drop=False)
  for j,r in rr:
   last=r["source_segment_rows"][-1];z=df.loc[last-29:last]
   try:a,b,_=features(z.timestamp.to_numpy(float),matrix(z,POSE,7),matrix(z,FORCE,3),matrix(z,TORQUE,3))
   except ValueError as e:skipped.append({"id":r["id"],"error":str(e)});continue
   chosen.append(j);A.append(a);B.append(b)
 # Same matched sample for early and late, preserving independent held task and recording.
 rs=[records[j] for j in chosen]
 result={"status":"POST_HOC_DESCRIPTIVE_ONLY","limitation":"Uses source-annotated segment end, not deployable at onset; no new confirmatory test.", "matched":len(chosen),"skipped":skipped,"early_input_replay":proof}
 for key in ("task","family"):
  result[key]={}
  for label,a,b in (("early",early_a[chosen],early_b[chosen]),("late",np.stack(A),np.stack(B))):
   z=_score_folds(rs,a,b,key)
   result[key][label]={k:z[k] for k in ("eligible_groups","evaluated_success","evaluated_failure","macro_balanced_accuracy","delta","fitted_models")}
 (out/"diagnostic.json").write_text(json.dumps(result,indent=2));print(result,flush=True)
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("raw",type=pathlib.Path);p.add_argument("out",type=pathlib.Path);a=p.parse_args();main(a.raw,a.out)
