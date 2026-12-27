"""Independent reference confusion matrix for retrospective failure metrics."""
import random,unittest
from evaluate import failure_metrics,split
class FailureReviewProperties(unittest.TestCase):
 def test_P10_unique_records_confusion_and_exclusion(self):
  for seed in range(160):
   r=random.Random(seed);records=[{"id":str(i),"label":r.randrange(2),"recording":r.randrange(15)} for i in range(r.randrange(1,70))]
   ps=[{"id":x["id"],"y":x["label"],"A":r.randrange(2),"B":r.randrange(2),"primary_included":bool(r.randrange(2))} for x in records if r.randrange(4)];selected={x["id"]:x for x in ps if x["primary_included"]}
   for model in "AB":
    with self.subTest(seed=seed,model=model):
     d=failure_metrics(ps,model,records);tp=fp=tn=fn=ef=es=0
     for x in records:
      y=x["label"]
      if x["id"] not in selected:ef+=y==0;es+=y==1;continue
      q=selected[x["id"]][model]
      if y==0 and q==0:tp+=1
      elif y==1 and q==0:fp+=1
      elif y==0 and q==1:fn+=1
      else:tn+=1
     self.assertEqual((d["hits"],d["false_alarms"],d["missed"],d["excluded_failures"],d["excluded_successes"]),(tp,fp,fn,ef,es));self.assertEqual(d["evaluated"],tp+fp+fn+tn);self.assertEqual(d["excluded"],ef+es);self.assertEqual(d["alerts"],tp+fp);self.assertEqual(d["precision"],tp/(tp+fp) if tp+fp else None);self.assertEqual(d["recall"],tp/(tp+fn) if tp+fn else None);self.assertEqual(d["prevalence"],(tp+fn)/len(selected) if selected else None);self.assertIsNone(d["warning_lead_time_s"]);self.assertIsNone(d["recovery_success"])
     shuffled=ps.copy();r.shuffle(shuffled);self.assertEqual(failure_metrics(shuffled,model,records),d)
     if selected:
      with self.assertRaises(ValueError):failure_metrics(ps+[next(iter(selected.values()))],model,records)
   for x in records:self.assertEqual(split(x),split(dict(x,label=1-x["label"],task="else")))
