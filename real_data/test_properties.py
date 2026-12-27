"""Seeded generative properties; no acquired data required."""
import copy,itertools,json,pathlib,random,unittest
import numpy as np
from convert import read_nad_csv,strict_time,add,layout,motion_candidates
from protocol import assessment,check_inventory,fold
class ProtocolProperties(unittest.TestCase):
 def setUp(self):
  pins=json.loads(pathlib.Path(__file__).with_name("source_manifest.json").read_bytes())
  self.rows=[dict(episode=s["id"],robot=s["robot"],task=s["task"],mass=s["mass_g"],split=s["split"],sha256=s["sha256"]) for s in pins if s["robot"] in ("omx","so101") and s["kind"]=="payload"]
 def test_P05_inventory_permutation(self):
  for seed in range(48):
   rng=random.Random(seed);rows=copy.deepcopy(self.rows);rng.shuffle(rows);i=rng.randrange(len(rows))
   with self.subTest(seed=seed):
    self.assertTrue(check_inventory(rows));self.assertFalse(check_inventory(rows[:i]+rows[i+1:]))
    with self.assertRaises(ValueError):check_inventory(rows+[rows[i]])
    for k,v in dict(episode="unknown",robot="unknown",task="unknown",mass=123,split="unknown",sha256="0"*64).items():
     bad=copy.deepcopy(rows);bad[i][k]=v
     with self.assertRaises(ValueError):check_inventory(bad)
 def test_P06_fold_is_exact_set_and_no_source_overlap(self):
  ids=lambda rs:{r["episode"] for r in rs}
  for seed in range(12):
   rows=copy.deepcopy(self.rows);random.Random(seed).shuffle(rows)
   for robot,mass,legacy in itertools.product(("omx","so101"),(200,300,400),(False,True)):
    with self.subTest(seed=seed,robot=robot,mass=mass,legacy=legacy):
     t,s,p=fold(rows,robot,mass,legacy)
     et=[r for r in rows if r["robot"]==robot and r["mass"]==mass and (legacy or r["split"]=="test")]
     er=[r for r in rows if r["mass"]!=mass and (legacy or r["split"]=="train")]
     self.assertEqual(ids(t),ids(et));self.assertEqual(ids(s+sum(p.values(),[])),ids(er))
     bad=copy.deepcopy(rows);m={r["episode"]:r for r in bad};m[er[0]["episode"]]["sha256"]=et[0]["sha256"]
     with self.assertRaises(ValueError):fold(bad,robot,mass,legacy)
 def test_P07_assessment_ceiling_distinct_and_status(self):
  for seed in range(80):
   r=random.Random(seed);a,b,c=[r.randrange(101)/100 for _ in range(3)];rec=[{"test_ids":[str(r.randrange(20)) for _ in range(5)]} for _ in range(12)]
   for full,legacy,passed in itertools.product((False,True),repeat=3):
    d=assessment({"A":a,"B":b,"C":c},full,legacy,passed,rec*3)
    self.assertEqual(d["distinct_test_episodes"],len({i for x in rec for i in x["test_ids"]}));self.assertAlmostEqual(d["maximum_improvement"],1-max(a,b));self.assertEqual(d["historical_margin_feasible"],max(a,b)<=.95)
    self.assertEqual(d["status"],"INCOMPLETE" if not full else "DESCRIPTIVE_ONLY" if not legacy else "SUPPORTED" if passed else "NOT_SUPPORTED");self.assertIsNone(d["policy_success"]);self.assertIsNone(d["demonstration_savings"])
class ConversionProperties(unittest.TestCase):
 def test_P08_csv_physical_spans_and_malformed_width(self):
  for seed in range(64):
   rng=random.Random(seed);lines=["timestamp,x"];starts=[];ends=[];content=[]
   for i in range(2+rng.randrange(12)):
    lines.extend([""]*rng.randrange(3));starts.append(len(lines)+1);v=f"row{i}"+("\ncontinued" if rng.randrange(2) else "");content.append(v);lines.extend(f'{i},"{v}"'.split("\n"));ends.append(len(lines))
   raw=("\n".join(lines)+"\n").encode()
   with self.subTest(seed=seed):
    df=read_nad_csv(raw);np.testing.assert_array_equal(df.attrs["source_line_start"],starts);np.testing.assert_array_equal(df.attrs["source_line_end"],ends);self.assertEqual(list(df.x),content)
    with self.assertRaises(ValueError):read_nad_csv(raw+b"300,extra,column\n")
    with self.assertRaises(ValueError):read_nad_csv(raw.replace(b"timestamp,x",b"x,x",1))
 def test_P09_sentinel_reserved_masks_and_gaps(self):
  for seed in range(80):
   r=np.random.default_rng(seed);n=int(r.integers(8,45));w=int(r.integers(1,6));mask=r.integers(0,5,(n,w));v=r.normal(size=(n,w));v[mask==0]=-999;v[mask==1]=0;v[mask==2]=np.nan;e=layout(range(2,2+n));dt=r.choice([.02,.1,.8],n-1);e["time_s"]=np.r_[0,np.cumsum(dt)]
   with self.subTest(seed=seed):
    add(e,"arm_joint_position",v,list(map(str,range(w))),"measured","rad",sentinel=-999);add(e,"reserved",v,list(map(str,range(w))),"reserved","N");c=e["channels"]["arm_joint_position"];ok=(mask!=0)&(mask!=2)
    np.testing.assert_array_equal(c["valid"],ok);np.testing.assert_array_equal(c["v"][ok],v[ok]);self.assertTrue(np.isnan(c["v"][~ok]).all());self.assertFalse(e["channels"]["reserved"]["valid"].any())
    speed,cs=motion_candidates(e);good=(dt<=.5)&ok[:-1].all(1)&ok[1:].all(1);np.testing.assert_array_equal(np.isfinite(speed),good)
    for x in cs:
     i,j=x["start_sample"],x["end_sample"];self.assertTrue(good[i:j].all());self.assertEqual(x["source_rows"],[i+2,j+2])
    t=e["time_s"].copy();i=int(r.integers(1,n));t[i]=t[i-1]
    with self.assertRaises(ValueError):strict_time(t)
