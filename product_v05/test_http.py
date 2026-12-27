"""Exercise real localhost HTTP UI endpoints independently of a browser executable."""
import base64,io,json,os,pathlib,tempfile,unittest,urllib.request,urllib.error,zipfile,threading
from http.server import ThreadingHTTPServer
import pyarrow.parquet as pq
from core import Catalog,load_preview
from server import handler
DEMO=pathlib.Path(__file__).parent/"demo"/"previews.json"
RAW=os.environ.get("BROWN_RAW");ACTUAL=os.environ.get("BROWN_ACTUAL") or os.environ.get("BROWN_V02_ACTUAL")
ACTUAL_COUNT=1441 if os.environ.get("BROWN_ACTUAL") else 178
class HTTPTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.c=Catalog(self.tmp.name);load_preview(self.c,DEMO)
  self.start(self.c)
 def start(self,catalog):
  self.server=ThreadingHTTPServer(("127.0.0.1",0),handler(catalog));self.url=f"http://127.0.0.1:{self.server.server_port}"
  t=threading.Thread(target=self.server.serve_forever,daemon=True);t.start();self.addCleanup(t.join,3);self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
 def get(self,path):
  with urllib.request.urlopen(self.url+path,timeout=15) as r:return json.loads(r.read())
 def post(self,path,d,headers=None):
  q=urllib.request.Request(self.url+path,data=json.dumps(d).encode(),headers={"Content-Type":"application/json",**(headers or {})})
  with urllib.request.urlopen(q,timeout=30) as r:return r.read()
 def test_static_files(self):
  for path,ctype in [("/","text/html"),("/style.css","text/css"),("/app.js","text/javascript")]:
   with urllib.request.urlopen(self.url+path) as r:
    self.assertIn(ctype,r.headers["Content-Type"]);self.assertIn("script-src 'self'",r.headers["Content-Security-Policy"]);self.assertGreater(len(r.read()),100)
 def test_stats_filter_chart(self):
  self.assertEqual(self.get("/api/stats")["stats"]["records"],5)
  d=self.get("/api/catalog?robot=omx");self.assertEqual(d["total"],1);i=d["items"][0]["id"];m=self.get("/api/episode?id="+i);self.assertEqual(m["scope"],"preview");a=self.get("/api/chart?id="+i+"&channel=reserved_gripper_force");self.assertTrue(all(v is None for row in a["values"] for v in row))
 def test_export_and_reject_preview_supervision(self):
  i=self.get("/api/catalog?robot=omx")["items"][0]["id"];b=self.post("/api/export",{"ids":[i]})
  with zipfile.ZipFile(io.BytesIO(b)) as z:
   m=json.loads(z.read("manifest.json"));t=pq.read_table(io.BytesIO(z.read("data.parquet")));self.assertEqual(m["rows"],t.num_rows);self.assertGreater(m["masked_scalar_cells"],0)
  with self.assertRaises(urllib.error.HTTPError) as e:self.post("/api/export",{"ids":[i],"mode":"command_supervision","feature":"arm_joint_position","target":"command_joint_position"})
  self.assertEqual(e.exception.code,400)
 def test_export_preview_inspection_only(self):
  i=self.get("/api/catalog?robot=omx")["items"][0]["id"]
  p=json.loads(self.post("/api/export-preview",{"ids":[i]}))
  self.assertFalse(p["supervision"]["eligible"]);self.assertEqual(len(p["records"]),1)
 def test_empty_filter_and_chart_range(self):
  self.assertEqual(self.get("/api/catalog?q=__not_an_episode__")["total"],0)
  i=self.get("/api/catalog?robot=omx")["items"][0]["id"]
  d=self.get("/api/chart?id="+i+"&channel=reserved_gripper_force&start=3&end=8")
  self.assertEqual(d["source_samples"],list(range(3,8)));self.assertEqual(d["masked_cells"],15)
  with self.assertRaises(urllib.error.HTTPError) as e:self.get("/api/chart?id="+i+"&start=10&end=1")
  self.assertEqual(e.exception.code,400)
 def test_reject_cross_origin(self):
  with self.assertRaises(urllib.error.HTTPError) as e:self.post("/api/import",{},{"Origin":"https://example.net"})
  self.assertEqual(e.exception.code,403)
 def test_no_arbitrary_file(self):
  with self.assertRaises(urllib.error.HTTPError) as e: self.get("/../../etc/passwd")
  self.assertEqual(e.exception.code,404)
 @unittest.skipUnless(RAW,"full raw pilot unavailable")
 def test_raw_import(self):
  f=pathlib.Path(RAW)/"omx_pick_place_300_train_003.csv";d={"kind":"nad_csv","robot":"omx","force_kind":"payload","data":base64.b64encode(f.read_bytes()).decode(),"filename":f.name}
  r=json.loads(self.post("/api/import",d));self.assertTrue(r["added"]);self.assertEqual(self.get("/api/stats")["stats"]["records"],6);self.assertEqual(self.get("/api/episode?id="+r["id"])["source_integrity"],"user_declared_raw")
  r=json.loads(self.post("/api/import",d));self.assertFalse(r["added"])
  with self.assertRaises(urllib.error.HTTPError) as e:self.post("/api/import",dict(d,force_kind="measured"))
  self.assertEqual(e.exception.code,400)
 @unittest.skipUnless(ACTUAL,"full local corpus unavailable")
 def test_actual_supervision(self):
  self.start(Catalog(ACTUAL));self.assertEqual(self.get("/api/stats")["stats"]["source_checked"],ACTUAL_COUNT)
  i=self.get("/api/catalog?q=omx_pick_place_300_train_003")["items"][0]["id"]
  preview=json.loads(self.post("/api/export-preview",{"ids":[i]}));self.assertTrue(preview["supervision"]["eligible"])
  self.assertIn("command_joint_position",preview["supervision"]["targets"])
  b=self.post("/api/export",{"ids":[i],"mode":"command_supervision","feature":"arm_joint_position","target":"command_joint_position"})
  with zipfile.ZipFile(io.BytesIO(b)) as z:
   m=json.loads(z.read("manifest.json"));t=pq.read_table(io.BytesIO(z.read("data.parquet")));self.assertEqual(m["rows"],t.num_rows);self.assertGreater(m["rows"],0);self.assertEqual(m["mode"],"command_supervision")
   print("HTTP actual supervision rows",m["rows"])
if __name__=="__main__":unittest.main()
