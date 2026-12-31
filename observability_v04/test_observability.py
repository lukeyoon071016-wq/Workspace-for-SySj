import json,os,pathlib,unittest,hashlib,zipfile,zlib
import numpy as np
from scipy.spatial.transform import Rotation
from geometry import pose,inverse,transform,wrench_at_new_origin,FrameGraph,Edge,capability_report,transform_wrench
from native_audit import clock,nearest,peak_window
from audit import read_poses
RAW=pathlib.Path(os.environ.get("BROWN_V04_RAW","raw"))
OUT=pathlib.Path(os.environ.get("BROWN_V04_OUT","normalized"))
LIMITS=dict(max_translation_error_m=.01,max_rotation_error_rad=.01) # synthetic fixtures only
def edge(parent,child,T,proof="measured_calibration",scope="r"):
 return Edge(parent,child,T,"calibration:"+child,scope,"m",proof,0,10,.001,.002)
class Properties(unittest.TestCase):
 def test_se3_roundtrip(self):
  for seed in range(30):
   r=np.random.default_rng(seed);T,_=pose(r.normal(size=3),Rotation.random(random_state=seed).as_quat());x=r.normal(size=(10,3))
   np.testing.assert_allclose(transform(inverse(T),transform(T,x)),x,atol=1e-10)
 def test_quaternion_double_cover(self):
  q=Rotation.random(random_state=1).as_quat();np.testing.assert_allclose(pose([0,1,2],q)[0],pose([0,1,2],-q)[0])
 def test_bad_quaternion(self):
  with self.assertRaises(ValueError):pose([0,0,0],[0,0,0,0])
 def test_frame_without_proof_is_unknown(self):
  g=FrameGraph();g.add(edge("world","robot",np.eye(4),"conditional"));self.assertEqual(g.resolve("world","robot","r",1,**LIMITS)["status"],"UNKNOWN")
 def test_time_and_scope_enforced(self):
  g=FrameGraph();g.add(edge("a","b",np.eye(4)));self.assertEqual(g.resolve("a","b","r",1,**LIMITS)["status"],"OBSERVABLE")
  for scope,t in (("else",1),("r",11),("r",None),("r",float("nan"))):self.assertEqual(g.resolve("a","b",scope,t,**LIMITS)["status"],"UNKNOWN")
 def test_missing_metric_uncertainty_rejected(self):
  g=FrameGraph()
  with self.assertRaises(ValueError):g.add(Edge("a","b",np.eye(4),"e","r","m","measured_calibration",0,1))
 def test_compose_and_inconsistent_paths(self):
  g=FrameGraph();A,_=pose([1,0,0],[0,0,0,1]);B,_=pose([0,2,0],[0,0,0,1])
  g.add(edge("a","b",A));g.add(edge("b","c",B))
  np.testing.assert_allclose(g.resolve("a","c","r",1,**LIMITS)["matrix"],A@B)
  g.add(edge("a","c",np.eye(4)));self.assertEqual(g.resolve("a","c","r",1,**LIMITS)["status"],"UNKNOWN")
 def test_transform_copies_input(self):
  g=FrameGraph();T=np.eye(4);g.add(edge("a","b",T));T[0,3]=100
  self.assertEqual(g.resolve("a","b","r",1,**LIMITS)["matrix"][0,3],0)
 def test_wrench_origin_shift_power_invariance(self):
  for seed in range(20):
   rng=np.random.default_rng(seed);T,_=pose(rng.normal(size=3),Rotation.random(random_state=seed).as_quat());f,m,v,w=rng.normal(size=(4,3));F,M=wrench_at_new_origin(T,f,m)
   p=T[:3,3];R=T[:3,:3];W=R@w;V=R@v+np.cross(p,W)
   self.assertAlmostEqual(float(f@v+m@w),float(F@V+M@W),places=10)
   ff,mm=wrench_at_new_origin(inverse(T),F,M);np.testing.assert_allclose(ff,f,atol=1e-10);np.testing.assert_allclose(mm,m,atol=1e-10)
 def test_wrench_role_gate(self):
  g=FrameGraph();T,_=pose([0,1,0],[0,0,0,1]);g.add(edge("a","b",T))
  kw=dict(force_unit="N",torque_unit="N*m",origin_frame="b",measurement_evidence="sensor",**LIMITS)
  self.assertEqual(transform_wrench(g,"a","b","r",1,[1,0,0],[0,0,0],**kw)["status"],"OBSERVABLE")
  self.assertEqual(transform_wrench(g,"a","b","r",1,[1,0,0],[0,0,0],**(kw|{"origin_frame":"unknown"}))["status"],"UNKNOWN")
 def test_clock_and_natural_subset(self):
  for t in ([0,0,1],[1,0,2],[0,np.nan,1]):
   with self.assertRaises(ValueError):clock(t)
  t=np.arange(0,2.001,.001);x=np.c_[np.sin(t*20),np.zeros((len(t),2))];r=peak_window(t,x,0,2)
  self.assertGreaterEqual(r["native_peak"],r["sampled_peak"]);self.assertGreaterEqual(r["fractional_peak_loss"],0)
 def test_gate_requires_every_fact_and_not_action(self):
  r=capability_report({});self.assertEqual(r["status"],"BLOCKED")
  facts={k:True for k in r["missing"]};r=capability_report(facts);self.assertEqual(r["status"],"READY_FOR_OFFLINE_PHYSICAL_REUSE_TEST");self.assertFalse(r["executable"])
class RealTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.g=json.loads((OUT/"geometry_results.json").read_text());cls.n=json.loads((OUT/"native_results.json").read_text());cls.s=json.loads((OUT/"shuffle_diagnostic.json").read_text())
 def test_original_archive_and_exact_recording_join(self):
  c=self.g["coverage"];z,_=read_poses(RAW/"tuwien_poses.zip",set());self.assertEqual(len(z),153);self.assertEqual(c["matched_valid"],149);self.assertEqual(c["missing_or_invalid_recordings"],[])
 def test_real_gate_is_blocked(self):self.assertEqual(self.g["capability"]["status"],"BLOCKED");self.assertFalse(self.g["capability"]["executable"]);self.assertEqual(len(self.g["frame_queries"]),149);self.assertEqual(set(self.g["frame_queries"].values()),{"UNKNOWN"})
 def test_diagnostic_has_all_success_records(self):
  d=self.g["diagnostic"];self.assertEqual(d["evaluated"],897);self.assertEqual(len({x["id"] for x in d["predictions"]}),897);self.assertEqual(d["status"],"NOT_SUPPORTED")
  self.assertEqual(len(d["groups"]),17)
 def test_native_member_hash_and_crc(self):
  m=json.loads((RAW/"native/member_manifest.json").read_text());self.assertEqual(len(m["entries"]),2)
  for e in m["entries"]:
   p=RAW/"native"/e["local_file"];self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),e["sha256"]);self.assertEqual(p.stat().st_size,e["uncompressed"]);self.assertEqual(f"{zlib.crc32(p.read_bytes()):08x}",e["crc32"])
 def test_native_streams_clock_and_peaks(self):
  self.assertEqual(len(self.n["recordings"]),2);self.assertEqual(self.n["failures"],[]);self.assertEqual(self.n["status"],"BOUNDED_NATIVE_AUDIT")
  for r in self.n["recordings"]:
   self.assertFalse(r["rejected_streams"]);self.assertGreater(r["streams"]["measured_force"]["median_hz"],100)
   for w in r["windows"]:
    if w["status"]=="measured":
     self.assertLessEqual(w["sampled_peak"],w["native_peak"]+1e-12);self.assertGreaterEqual(w["fractional_peak_loss"],0);self.assertEqual(w["contact_truth"],"unknown")
 def test_shuffle_is_explicitly_posthoc(self):self.assertEqual(self.s["status"],"POST_HOC_DESCRIPTIVE_ONLY");self.assertEqual(len(self.s["random_derangements"]),20)
if __name__=="__main__":unittest.main()
