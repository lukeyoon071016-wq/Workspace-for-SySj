"""Fixed early-outcome classifier test; independent task and session exclusion."""
import argparse,collections,hashlib,json,pathlib
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import balanced_accuracy_score,confusion_matrix
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
def split(record):
 return int(hashlib.sha256(str(record["recording"]).encode()).hexdigest(),16)%5
def eligible(y,minimum):
 return all(np.sum(y==c)>=minimum for c in (0,1))
def fit(X,y,tr,te):
 return make_pipeline(StandardScaler(),LogisticRegression(C=1,max_iter=2000,class_weight="balanced",random_state=0)).fit(X[tr],y[tr]).predict(X[te])
def failure_metrics(predictions,model,records):
 # Source label 0 is failure. Count unique eligible segments, not averaged fold scores.
 rows=[r for r in predictions if r["primary_included"]]
 if len({r["id"] for r in rows})!=len(rows):raise ValueError("duplicate held-out prediction")
 failures=sum(r["y"]==0 for r in rows)
 alerts=sum(r[model]==0 for r in rows)
 hits=sum(r["y"]==0 and r[model]==0 for r in rows)
 return dict(evaluated=len(rows),excluded=len(records)-len(rows),hits=hits,missed=failures-hits,
             failures=failures,alerts=alerts,excluded_failures=sum(r["label"]==0 for r in records)-failures,
             excluded_successes=sum(r["label"]==1 for r in records)-(len(rows)-failures),
             false_alarms=alerts-hits,precision=hits/alerts if alerts else None,
             recall=hits/failures if failures else None,prevalence=failures/len(rows) if rows else None,
             warning_lead_time_s=None,recovery_success=None)
def evaluate(records,A,B,key,full):
 y=np.array([r["label"] for r in records]);g=np.array([r[key] for r in records]);fold=np.array([split(r) for r in records]);sessions=np.array([r["recording"] for r in records])
 results=[];excluded=[];pooled=collections.defaultdict(list)
 for group in sorted(set(g)):
  for f in range(5):
   tr=np.flatnonzero((g!=group)&(fold!=f));te=np.flatnonzero((g==group)&(fold==f))
   assert not (set(sessions[tr])&set(sessions[te])) and group not in set(g[tr])
   if not eligible(y[tr],5) or not eligible(y[te],2):
    excluded.append(dict(group=group,fold=f,test_n=len(te),test_success=int(y[te].sum()),train_n=len(tr)));continue
   pa=fit(A,y,tr,te);pb=fit(B,y,tr,te)
   for j,a,b in zip(te,pa,pb):pooled[group].append((int(j),int(y[j]),int(a),int(b)))
   results.append(dict(group=group,fold=f,train_n=len(tr),test_n=len(te),A=float(balanced_accuracy_score(y[te],pa)),B=float(balanced_accuracy_score(y[te],pb)),test_ids=[records[j]["id"] for j in te],train_sessions=sorted(map(int,set(sessions[tr]))),test_sessions=sorted(map(int,set(sessions[te])))))
 groups=[];preds=[]
 for group,entries in sorted(pooled.items()):
  v=np.array(entries);yy=v[:,1];a=v[:,2];b=v[:,3]
  keep=eligible(yy,5)
  groups.append(dict(group=group,n=len(v),success=int(yy.sum()),failure=int((1-yy).sum()),eligible=bool(keep),A=float(balanced_accuracy_score(yy,a)),B=float(balanced_accuracy_score(yy,b)),A_cm=confusion_matrix(yy,a,labels=[0,1]).tolist(),B_cm=confusion_matrix(yy,b,labels=[0,1]).tolist()))
  preds.extend(dict(id=records[j]["id"],group=group,y=int(t),A=int(x),B=int(z),primary_included=bool(keep)) for j,t,x,z in entries)
 usable=[r for r in groups if r["eligible"]];n_s=sum(r["success"] for r in usable);n_f=sum(r["failure"] for r in usable)
 acc={k:float(np.mean([r[k] for r in usable])) for k in ("A","B")} if usable else {}
 delta=acc["B"]-acc["A"] if acc else None
 if not full:status="INCOMPLETE_EXPLORATORY_ONLY"
 elif len(usable)<3 or min(n_s,n_f)<30:status="INSUFFICIENT"
 else:status="SUPPORTED" if delta>=.05 else "NOT_SUPPORTED"
 review={k:failure_metrics(preds,k,records) for k in "AB"}
 return dict(group_by=key,status=status,eligible_groups=len(usable),evaluated_success=n_s,evaluated_failure=n_f,macro_balanced_accuracy=acc,delta=delta,groups=groups,folds=results,excluded_folds=excluded,predictions=preds,fitted_models=2*len(results),retrospective_failure_review=review)
def run(out):
 records=json.loads((out/"records.json").read_bytes())
 with np.load(out/"features.npz") as arrays:f={k:arrays[k] for k in ("A","B")}
 if len({r["id"] for r in records})!=len(records) or not len(records)==len(f["A"])==len(f["B"]):
  raise ValueError("duplicate segment or feature count mismatch")
 summary=json.loads((out/"reassemble_summary.json").read_text());full=bool(summary["counts"]["full_source"])
 full=full and not summary["failures"] and len(records)==summary["counts"]["eligible_insertions"]
 res={"primary":evaluate(records,f["A"],f["B"],"task",full),"strict_family":evaluate(records,f["A"],f["B"],"family",full)}
 (out/"evaluation.json").write_text(json.dumps(res,indent=2,allow_nan=False))
 print({k:{x:v[x] for x in ("status","eligible_groups","evaluated_success","evaluated_failure","macro_balanced_accuracy","delta","fitted_models")} for k,v in res.items()},flush=True)
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("out",type=pathlib.Path);run(p.parse_args().out)
