import json,os,pathlib,unittest
import numpy as np
from scipy.spatial.transform import Rotation
from contact import features,quaternion,clock,SCHEMA,OBS,PIPER,manifest
from evaluate import split
OUT=pathlib.Path(os.environ.get("BROWN_OUT","normalized"))
RAW=pathlib.Path(os.environ.get("BROWN_RAW","raw"))
def fixture(seed=0):
 r=np.random.default_rng(seed);t=np.arange(30)/30
 p=np.cumsum(r.normal(size=(30,3))*.001,axis=0)
 q=Rotation.from_rotvec(r.normal(size=(30,3))*.1).as_quat()[:,[3,0,1,2]]
 return t,np.c_[p,q],r.normal(size=(30,3)),r.normal(size=(30,3))
class PropertyTests(unittest.TestCase):
 def test_rigid_coordinate_invariance_of_added_features(self):
  for seed in range(15):
   t,p,f,z=fixture(seed);a,b,_=features(t,p,f,z)
   R=Rotation.random(random_state=seed);q=Rotation.from_quat(p[:,[4,5,6,3]])
   pr=np.c_[R.apply(p[:,:3])+[1,2,3],(R*q).as_quat()[:,[3,0,1,2]]]
   aa,bb,_=features(t,pr,R.apply(f),R.apply(z))
   np.testing.assert_allclose(b[len(a):],bb[len(aa):],atol=1e-6,rtol=1e-6)
 def test_quaternion_double_cover_invariance(self):
  t,p,f,z=fixture();a,b,c=features(t,p,f,z);p[::2,3:]*=-1;aa,bb,cc=features(t,p,f,z)
  np.testing.assert_allclose(a,aa,atol=1e-9);np.testing.assert_allclose(b,bb,atol=1e-9)
 def test_gap_and_nonfinite_rejected(self):
  t,p,f,z=fixture()
  for bad in (t[::-1],t*2,np.zeros_like(t)):
   with self.assertRaises(ValueError):features(bad,p,f,z)
  f[0,0]=np.nan
  with self.assertRaises(ValueError):features(t,p,f,z)
 def test_zero_quaternion_rejected(self):
  t,p,f,z=fixture();p[0,3:]=0
  with self.assertRaises(ValueError):features(t,p,f,z)
 def test_fixed_prefix(self):
  t,p,f,z=fixture()
  with self.assertRaises(ValueError):features(t[:-1],p[:-1],f[:-1],z[:-1])
 def test_clock_rejects_missing_source_rows(self):
  with self.assertRaises(ValueError):clock([0,1,2],[0,1,2],[0,1,3])
 def test_candidate_intervals_and_physical_delta(self):
  t,p,f,z=fixture();_,_,c=features(t,p,f,z)
  self.assertEqual(c[0]["start_sample"],0);self.assertEqual(c[-1]["end_sample"],29)
  self.assertAlmostEqual(sum(x["duration_s"] for x in c),t[-1]-t[0])
  for x,y in zip(c,c[1:]):self.assertEqual(x["end_sample"],y["start_sample"])
  for x in c:
   self.assertEqual(x["contact_truth"],"unknown");self.assertFalse(x["validity"]["executable"])
   self.assertGreaterEqual(x["delta"]["path_length_native"]+1e-12,x["delta"]["net_displacement_native"])
 def test_session_partition_does_not_depend_on_object_label(self):
  self.assertEqual(split({"recording":10,"task":"a"}),split({"recording":10,"task":"b"}))
class ActualDataTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.r=json.loads((OUT/"reassemble_summary.json").read_text());cls.p=json.loads((OUT/"piper_summary.json").read_text());cls.records=json.loads((OUT/"records.json").read_text());cls.result=json.loads((OUT/"evaluation.json").read_text())
 def test_entire_reassemble_inventory(self):
  self.assertEqual(self.r["counts"]["frames_parsed"],1433406);self.assertEqual(self.r["counts"]["recordings_parsed"],149);self.assertEqual(self.r["failures"],[])
 def test_entire_piper_inventory(self):
  self.assertEqual(self.p["counts"],{"episodes":100,"frames":50000});self.assertEqual(self.p["failures"],[])
 def test_primary_failure_review_excludes_unscored_segments(self):
  m=self.result["primary"]["retrospective_failure_review"]["B"]
  self.assertEqual((m["evaluated"],m["excluded_successes"],m["excluded_failures"]),(886,237,16))
  self.assertEqual((m["hits"],m["missed"],m["false_alarms"]),(84,142,274))
  self.assertAlmostEqual(m["precision"],84/358)
  self.assertAlmostEqual(m["recall"],84/226)
  self.assertAlmostEqual(m["prevalence"],226/886)
  self.assertIsNone(m["warning_lead_time_s"])
  self.assertIsNone(m["recovery_success"])
 def test_upstream_hash_verification(self):
  for key,n in (("piper",102),("reassemble",15)):
   files,fail,_=manifest(RAW,key);self.assertEqual(len(files),n);self.assertEqual(fail,[])
 def test_all_segments_provenance(self):
  self.assertEqual(len({r["id"] for r in self.records}),len(self.records))
  for r in self.records:
   self.assertEqual(r["source_global_rows"][1]-r["source_global_rows"][0],29)
   self.assertEqual(r["source_global_rows"][0],r["source_segment_rows"][0])
   p=OUT/"segments"/r["id"].replace(":","_")
   d=json.loads(p.with_suffix(".json").read_text());self.assertEqual(d["schema"],SCHEMA)
   self.assertEqual(d["source"]["source_sha256"],r["source_sha256"]);self.assertEqual(d["object_pose"],"unknown")
   self.assertEqual(d["channels"]["observation.force"]["role"],"measured_resampled")
   self.assertEqual(d["channels"]["observation.force.base"]["role"],"compensated_resampled")
   self.assertEqual(d["channels"]["action"]["role"],"source_derived_next_target")
   for c in d["candidates"]:
    self.assertEqual(c["source_global_rows"],[r["source_global_rows"][0]+c["start_sample"],r["source_global_rows"][0]+c["end_sample"]])
    self.assertIn("delta",c);self.assertFalse(c["validity"]["executable"])
   with np.load(p.with_suffix(".npz")) as arr:
    for key,(w,_,_) in OBS.items():
     a=arr[key+"__value"];v=arr[key+"__valid"];self.assertEqual(a.shape,(30,w));self.assertTrue(np.array_equal(v,np.isfinite(a)))
 def test_piper_effort_is_not_cartesian_force_or_outcome(self):
  for p in (OUT/"piper").glob("*.json"):
   d=json.loads(p.read_text());self.assertEqual(set(d["channels"]),set(PIPER));self.assertEqual(d["outcome"],"unknown");self.assertEqual(d["channels"]["observation.effort"]["role"],"source_native_effort")
 def test_all_evaluation_folds_independent_sessions_and_group(self):
  index={r["id"]:r for r in self.records}
  for k,g in [("primary","task"),("strict_family","family")]:
   for fold in self.result[k]["folds"]:
    self.assertFalse(set(fold["train_sessions"])&set(fold["test_sessions"]))
    te=[index[i] for i in fold["test_ids"]];self.assertEqual({r[g] for r in te},{fold["group"]})
    self.assertTrue(all(split(r)==fold["fold"] for r in te))
 def test_no_test_label_or_source_in_feature_tensor(self):
  f=np.load(OUT/"features.npz");self.assertEqual(set(f.files),{"A","B"});self.assertEqual(len(f["A"]),len(self.records));self.assertTrue(np.isfinite(f["A"]).all());self.assertTrue(np.isfinite(f["B"]).all());self.assertTrue(np.array_equal(f["A"],f["B"][:,:f["A"].shape[1]]))
if __name__=="__main__":unittest.main()
