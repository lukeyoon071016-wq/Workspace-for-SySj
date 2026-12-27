"""Predeclared H2: limited offline task recognition, not robot policy transfer."""
import argparse, json, pathlib, collections
import numpy as np
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.metrics import balanced_accuracy_score, confusion_matrix
from convert import load_all, motion_candidates
from protocol import assessment, check_inventory, fold

MASSES=(200,300,400)
ROBOTS=("omx","so101")
TASKS=("lift_hold","pick_place")
KS=(1,2,4,8)
SEEDS=range(5)

def features(e):
    t=e["time_s"]; speed,cand=motion_candidates(e)
    if speed is None or not np.isfinite(speed).any():raise ValueError("no valid measured joint motion")
    d=t[-1]; mid=(t[:-1]+t[1:])/2; dt=np.diff(t); valid=np.isfinite(speed)
    x=speed[valid]
    baseline=[d,x.mean(),x.std(),*np.quantile(x,[.1,.25,.5,.75,.9,.95]),x.max()]
    for j in range(16):
        mask=valid&(mid/d>=j/16)&(mid/d<(j+1)/16)
        baseline.append(np.average(speed[mask],weights=dt[mask]) if mask.any() else 0.)
    thresholds=max(.02,.15*np.quantile(x,.9))
    active=valid&(speed>=thresholds)
    extra=[len(cand),float(dt[active].sum()/dt[valid].sum()),
           sum(a["kind"]!=b["kind"] and a["end_sample"]==b["start_sample"] for a,b in zip(cand,cand[1:]))]
    for kind in ("motion","dwell"):
        runs=np.array([(c["end_s"]-c["start_s"])/d for c in cand if c["kind"]==kind])
        extra.extend([len(runs),runs.mean() if len(runs) else 0.,runs.std() if len(runs) else 0.,runs.max() if len(runs) else 0.])
    for j in range(3):
        mask=valid&(mid/d>=j/3)&(mid/d<(j+1)/3)
        extra.append(float(dt[mask&active].sum()/dt[mask].sum()) if mask.any() else 0.)
    return np.array(baseline),np.array(baseline+extra)

def run(es,legacy=False,ingest_failures=()):
    rows=[]
    for e in es:
        s=e["source"]
        if s["robot"] in ROBOTS and s["task"] in TASKS and s["mass_g"] in MASSES:
            b,c=features(e);rows.append(dict(id=e["episode_id"],episode=e["episode_id"],sha256=s["sha256"],split=s["split"],robot=s["robot"],task=s["task"],mass=s["mass_g"],b=b,c=c))
    rows.sort(key=lambda r:r["id"])
    groups=collections.Counter((r["robot"],r["task"],r["mass"]) for r in rows)
    full=check_inventory(rows) and not ingest_failures
    records=[];skipped=[]
    for target in ROBOTS:
        source=next(r for r in ROBOTS if r!=target)
        for held in MASSES:
            test,src,pool=fold(rows,target,held,legacy)
            for k in KS:
                if min(map(len,pool.values()))<k or len({r["task"] for r in test})!=2 or len({r["task"] for r in src})!=2:
                    skipped.append(dict(target=target,held_mass=held,k=k));continue
                for seed in SEEDS:
                    rng=np.random.default_rng(seed)
                    chosen=[pool[t][i] for t in TASKS for i in rng.choice(len(pool[t]),k,replace=False)]
                    assert not ({r["id"] for r in test}&{r["id"] for r in chosen+src})
                    y=[TASKS.index(r["task"]) for r in test]
                    rec=dict(target=target,source=source,held_mass=held,k=k,seed=seed,test_n=len(test),source_n=len(src),target_train_n=2*k,target_ids=[r["id"] for r in chosen])
                    rec["test_ids"]=[r["id"] for r in test]
                    for label,train,f in (("A",chosen,"b"),("B",src+chosen,"b"),("C",src+chosen,"c"),("D",chosen,"c")):
                        model=make_pipeline(StandardScaler(),LogisticRegression(C=1,max_iter=1000,random_state=0))
                        model.fit(np.stack([r[f] for r in train]),[TASKS.index(r["task"]) for r in train])
                        pred=model.predict(np.stack([r[f] for r in test]))
                        rec[label]=float(balanced_accuracy_score(y,pred));rec[label+"_cm"]=confusion_matrix(y,pred,labels=[0,1]).tolist()
                    records.append(rec)
    def aggregate(rs):
        return {a:float(np.mean([r[a] for r in rs])) for a in "ABCD"} if rs else {}
    by_k={str(k):aggregate([r for r in records if r["k"]==k]) for k in KS}
    primary=by_k["2"]
    supports=bool(full and not skipped and primary and primary["C"]-primary["A"]>=.05 and primary["C"]-primary["B"]>=.05 and primary["C"]>=primary["D"])
    verdict=assessment(primary,full and not skipped,legacy,supports,records)
    return dict(**verdict,hypothesis="H2" if legacy else "split_audit",full_predeclared_corpus=full,episode_count=len(rows),groups=[dict(robot=r,task=t,mass=m,n=groups[(r,t,m)]) for r in ROBOTS for t in TASKS for m in MASSES],by_k=by_k,by_direction={r:{str(k):aggregate([x for x in records if x["target"]==r and x["k"]==k]) for k in KS} for r in ROBOTS},primary=primary,skipped=skipped,records=records,limitation="Recognition of two recorded tasks; no control, object-state or new skill proof. Repeated seeds share test episodes.")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("raw",type=pathlib.Path);p.add_argument("out",type=pathlib.Path);p.add_argument("--legacy",action="store_true",help="reproduce historical mass-only folds");a=p.parse_args()
    es,fail=load_all(a.raw);res=run(es,a.legacy,fail);res["ingest_failures"]=fail
    a.out.write_text(json.dumps(res,indent=2))
    print(res["status"],res["episode_count"],res["by_k"])
