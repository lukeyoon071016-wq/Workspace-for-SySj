"""Run with python -m unittest discover -s product_v05 -p test_product.py.
BROWN_ACTUAL and BROWN_RAW enable the full upstream corpus checks.
"""
import copy,io,json,os,pathlib,tempfile,unittest,zipfile
import numpy as np
import pyarrow.parquet as pq
from core import Catalog,load_preview,validate,export,chart,normalize_pair,checked_npz,raw_csv,partition,sha
DEMO=pathlib.Path(__file__).parent/"demo"/"previews.json"
ACTUAL=os.environ.get("BROWN_ACTUAL")
RAW=os.environ.get("BROWN_RAW")
def bundle(p):
 with zipfile.ZipFile(p) as z:
  m=json.loads(z.read("manifest.json"));data=z.read("data.parquet");meta=z.read("records.jsonl")
  assert sha(data)==m["data_sha256"] and sha(meta)==m["metadata_sha256"]
  return m,pq.read_table(io.BytesIO(data)),[json.loads(x) for x in meta.splitlines()]
class ProductTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.c=Catalog(self.tmp.name);load_preview(self.c,DEMO);self.ms=self.c.list()
 def test_01_demo_counts(self):
  s=self.c.stats();self.assertEqual((s["records"],s["preview_rows"],s["source_checked"]),(5,150,0));self.assertEqual(len(s["robots"]),5)
 def test_02_idempotency(self):
  self.assertTrue(all(not added for _,added in load_preview(self.c,DEMO)))
 def test_03_arrays_schema_mask(self):
  for m in self.ms:
   x,a=self.c.get(m["id"],True);self.assertEqual(x["quality"],validate(x,a))
 def test_04_nonmonotone_clock(self):
  m,a=self.c.get(self.ms[0]["id"],True);a["time_s"][1]=a["time_s"][0]
  with self.assertRaises(ValueError):validate(m,a)
 def test_05_nonmonotone_unsigned_row(self):
  m,a=self.c.get(self.ms[0]["id"],True);a["source_row"]=np.arange(len(a["source_row"]),dtype=np.uint64)[::-1]
  with self.assertRaises(ValueError):validate(m,a)
 def test_06_invalid_mask(self):
  m,a=self.c.get(self.ms[0]["id"],True);k=next(iter(m["channels"]));a[k+"__valid"][0,0]=not a[k+"__valid"][0,0]
  with self.assertRaises(ValueError):validate(m,a)
 def test_07_undeclared_array(self):
  m,a=self.c.get(self.ms[0]["id"],True);a["bad"]=np.ones(1)
  with self.assertRaises(ValueError):validate(m,a)
 def test_08_artifact_conflict(self):
  m,a=self.c.get(self.ms[0]["id"],True);m["task"]="different"
  with self.assertRaises(ValueError):self.c.register(m,a)
 def test_09_tampered_bytes(self):
  m=self.ms[0];p=pathlib.Path(self.tmp.name)/"records"/(m["id"]+".npz");p.write_bytes(b"not npz")
  with self.assertRaises(Exception):self.c.get(m["id"],True)
  with self.assertRaises(Exception):load_preview(self.c,DEMO)
 def test_10_preview_supervision_denied(self):
  with self.assertRaises(ValueError):export(self.c,[self.ms[0]["id"]],pathlib.Path(self.tmp.name)/"bad.zip","command_supervision","arm_joint_position","command_joint_position")
 def test_11_mixed_signature_denied(self):
  with self.assertRaises(ValueError):export(self.c,[x["id"] for x in self.ms],pathlib.Path(self.tmp.name)/"bad.zip","command_supervision","arm_joint_position","command_joint_position")
 def test_12_experience_roundtrip(self):
  p=pathlib.Path(self.tmp.name)/"data.zip";r=export(self.c,[m["id"] for m in self.ms],p);m,t,meta=bundle(p)
  self.assertEqual(m,r);self.assertEqual(len(meta),5);self.assertEqual(m["rows"],t.num_rows);self.assertEqual(m["masked_scalar_cells"],self.c.stats()["masked_cells"])
  for row in t.to_pylist():self.assertEqual([x is not None for x in row["values"]],row["valid"])
 def test_13_chart_nulls(self):
  for m in self.ms:
   d=chart(self.c,m["id"]);self.assertEqual(len(d["values"]),30);json.dumps(d,allow_nan=False)
 def test_14_group_split(self):
  for m in self.ms:
   n=copy.deepcopy(m);n["source_episode"]="different";self.assertEqual(partition(m),partition(n))
 def test_15_empty_export_denied(self):
  with self.assertRaises(ValueError):export(self.c,[],pathlib.Path(self.tmp.name)/"bad.zip")
 @unittest.skipUnless(RAW,"full raw pilot unavailable")
 def test_16_raw_upload_denied_supervision(self):
  p=pathlib.Path(RAW)/"omx_pick_place_300_train_003.csv";i,added=raw_csv(self.c,p.read_bytes(),"omx","payload",p.name)
  self.assertTrue(added);m,_=self.c.get(i,True);self.assertEqual(m["source_integrity"],"user_declared_raw")
  with self.assertRaises(ValueError):export(self.c,[i],pathlib.Path(self.tmp.name)/"bad.zip","command_supervision","arm_joint_position","command_joint_position")
@unittest.skipUnless(ACTUAL,"full local corpus unavailable")
class ActualTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.c=Catalog(ACTUAL);cls.ms=cls.c.list()
 def test_17_actual_counts(self):
  s=self.c.stats();self.assertEqual((s["records"],s["source_checked"],s["synchronous_rows"],s["native_rows"],s["masked_cells"],s["candidates"]),(1441,1441,215009,1072686,371839,20917));self.assertEqual(len(s["robots"]),5);self.assertEqual(s["replay_verified"],128)
 def test_18_all_artifact_and_group_checks(self):
  groups={}
  for m in self.ms:
   self.c.get(m["id"],True);groups.setdefault(m["recording_group"],set()).add(m["split"])
  self.assertTrue(all(len(x)==1 for x in groups.values()))
 def test_19_actual_export(self):
  ids=[next(m["id"] for m in self.ms if m["robot"]==r and m["scope"]=="episode") if r!="franka" else next(m["id"] for m in self.ms if m["scope"]=="insertion_prefix") for r in ("omx","so101","aloha","piper","franka")]
  ids.append(next(m["id"] for m in self.ms if m["scope"]=="native_stream"))
  with tempfile.TemporaryDirectory() as tmp:
   p=pathlib.Path(tmp)/"actual.zip";r=export(self.c,ids,p);m,t,meta=bundle(p);self.assertEqual(m,r);self.assertEqual(len(meta),6)
   for row in t.to_pylist():self.assertEqual([x is not None for x in row["values"]],row["valid"])
   self.assertEqual(m["masked_scalar_cells"],sum(x["quality"]["masked_cells"] for x in meta))
   print("actual experience",json.dumps(m))
 def test_20_actual_command_supervision(self):
  ids=[m["id"] for m in self.ms if m["signature"]=="d28794adb021b5f10f00"];self.assertEqual(len(ids),60)
  with tempfile.TemporaryDirectory() as tmp:
   p=pathlib.Path(tmp)/"command.zip";r=export(self.c,ids,p,"command_supervision","arm_joint_position","command_joint_position");m,t,meta=bundle(p);self.assertEqual(m,r);self.assertEqual(len(meta),60)
   self.assertEqual(t.num_rows,r["rows"]);self.assertEqual(r["rows"]+r["excluded_rows"],sum(x["quality"]["samples"] for x in meta));self.assertTrue(all(np.isfinite(x).all() for x in t["observation"].to_pylist()));self.assertTrue(all(np.isfinite(x).all() for x in t["target"].to_pylist()))
   first=t.slice(0,1).to_pylist()[0];_,a=self.c.get(first["record_id"],True);ix=np.where(a["source_row"]==first["source_row"])[0][0];np.testing.assert_array_equal(first["observation"],a["arm_joint_position__value"][ix]);np.testing.assert_array_equal(first["target"],a["command_joint_position__value"][ix])
   print("actual supervision",json.dumps(m))
if __name__=="__main__":unittest.main()
