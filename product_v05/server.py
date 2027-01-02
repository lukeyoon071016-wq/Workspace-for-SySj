"""Local-only browser workbench. No remote requests or filesystem browsing."""
import argparse,base64,json,os,pathlib,tempfile,urllib.parse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import study
from lab import Lab
from core import Catalog,chart,checked_npz,normalize_pair,legacy,raw_csv,export,short,ROOT,load_preview,supervision_options,strict_json

STATIC=pathlib.Path(__file__).parent/"static"
REQUEST_CAP=38*1024*1024
FILE_CAP=25*1024*1024
def decode(x):
 if not isinstance(x,str) or len(x)>FILE_CAP*4//3+8:raise ValueError("uploaded file too large")
 b=base64.b64decode(x,validate=True)
 if len(b)>FILE_CAP:raise ValueError("uploaded file too large")
 return b
def handler(catalog):
 lab=Lab(catalog.root)
 class Handler(BaseHTTPRequestHandler):
  protocol_version="HTTP/1.1"
  def allowed_host(self):
   return self.headers.get("Host","") in (f"127.0.0.1:{self.server.server_port}",f"localhost:{self.server.server_port}")
  def send_bytes(self,status,b,typ,headers=None):
   self.send_response(status);self.send_header("Content-Type",typ);self.send_header("Content-Length",str(len(b)));self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff");self.send_header("X-Frame-Options","DENY");self.send_header("Referrer-Policy","no-referrer");self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
   for k,v in (headers or {}).items():self.send_header(k,v)
   self.end_headers();self.wfile.write(b)
  def js(self,d,status=200):self.send_bytes(status,json.dumps(d,ensure_ascii=False,allow_nan=False).encode(),"application/json; charset=utf-8")
  def fail(self,e):
   status=404 if isinstance(e,KeyError) else 400 if isinstance(e,(ValueError,TypeError,UnicodeError,FileNotFoundError)) else 500
   hint={"api/import":"규격, 채널, 원본 행과 파일 쌍을 확인하십시오. 접촉 자료 검증에는 CLI ingest --raw가 필요합니다.",
         "api/export":"대상 기록의 파일 상태, 분할과 검증 수준을 확인하십시오. 대용량은 CLI export를 사용하십시오.",
         "api/export-preview":"손상되거나 격리된 기록은 원본과 함께 다시 가져오십시오."}.get(self.path.strip("/"))
   reason=str(e) if status!=500 else "Internal processing error; see local console"
   self.js({"error":reason+(" · "+hint if hint else "")},status)
   if status==500:print(type(e).__name__,str(e),flush=True)
  def do_GET(self):
   if not self.allowed_host():self.js({"error":"Local host required"},403);return
   u=urllib.parse.urlparse(self.path);q=urllib.parse.parse_qs(u.query);path=u.path
   def value(k,default=""):return q.get(k,[default])[0]
   try:
    if path=="/favicon.ico":self.send_bytes(204,b"","image/x-icon");return
    if path in ("/","/app.js","/style.css","/lab","/lab.js","/study.js","/lab.css"):
     name={"/":"index.html","/lab":"lab.html"}.get(path,path[1:])
     typ={".html":"text/html",".js":"text/javascript",".css":"text/css"}[pathlib.Path(name).suffix]
     self.send_bytes(200,(STATIC/name).read_bytes(),typ+"; charset=utf-8");return
    if path=="/api/lab/status":self.js(lab.status());return
    if path=="/api/lab/report":self.js(lab.report(value("id")));return
    if path=="/api/lab/example":self.js(lab.demo(value("id"),value("example")));return
    if path=="/api/lab/scenes":
     self.js(lab.scenes(value("id"),int(value("seed")),int(value("budget")),value("baseline")));return
    if path=="/api/lab/alignment":
     if value("expected") not in ("usable","refuse"):raise ValueError("unknown alignment case")
     self.js(study.alignment(value("group"),value("format"),value("expected")=="usable",int(value("index","0"))));return
    if path=="/api/lab/download":
     self.send_bytes(200,lab.download(value("id")),"application/zip",
                     {"Content-Disposition":'attachment; filename="brown-simulation-report.zip"'});return
    # Existing standalone v0.1 is served only by explicit files, not arbitrary filesystem paths.
    if path in ("/legacy/","/legacy/bridge.js","/legacy/index.html"):
     name="bridge.js" if path.endswith("bridge.js") else "index.html"
     # Legacy inline scripting is intentionally NOT served under the v0.5 CSP. Provide separate launch instructions.
     self.js({"error":"Open prototype/index.html directly as documented; v0.5 imports its JSON output."},400);return
    if path=="/api/stats":self.js({"stats":catalog.stats(),"audit":catalog.audit()});return
    if path=="/api/catalog":
     filters={k:value(k) for k in ("dataset","robot","scope","signature")}
     page=max(0,int(value("page","0")));limit=min(100,max(1,int(value("limit","40"))))
     self.js(catalog.page(value("q").strip(),filters,page,limit));return
    if path=="/api/episode":
     m,_=catalog.get(value("id"));m=dict(m);m["candidates"]=m["candidates"][:30];self.js(m);return
    if path=="/api/chart":self.js(chart(catalog,value("id"),value("channel") or None,int(value("start","0")),int(value("end")) if value("end") else None));return
    self.js({"error":"Not found"},404)
   except Exception as e:self.fail(e)
  def do_POST(self):
   if not self.allowed_host() or self.headers.get("Origin") not in (None,f"http://{self.headers.get('Host')}"):
    self.close_connection=True;self.js({"error":"Local same-origin required"},403);return
   try:
    if self.headers.get("Content-Type","").split(";")[0]!="application/json":self.close_connection=True;raise ValueError("JSON required")
    n=int(self.headers.get("Content-Length","0"))
    if not 0<n<=REQUEST_CAP:self.close_connection=True;raise ValueError("request size limit")
    d=strict_json(self.rfile.read(n));path=urllib.parse.urlparse(self.path).path
    if not isinstance(d,dict):raise ValueError("JSON object required")
    if path=="/api/lab/start":
     if set(d)!={"profile"}:raise ValueError("select a profile only")
     self.js(lab.start(d["profile"]),202);return
    if path=="/api/lab/import":
     if set(d)!={"data"}:raise ValueError("send one report ZIP")
     self.js(lab.load_zip(decode(d["data"])),201);return
    if path=="/api/import":
     kind=d["kind"];b=decode(d["data"])
     if kind=="nad_csv":i,added=raw_csv(catalog,b,d["robot"],d["force_kind"],d.get("filename","data.csv"))
     elif kind=="normalized_pair":
      j=strict_json(b);a=checked_npz(decode(d["arrays"]));m,a=normalize_pair(j,a);i,added=catalog.register(m,a)
     elif kind=="legacy_json":
      m,a=legacy(strict_json(b));i,added=catalog.register(m,a)
     else:raise ValueError("unsupported import adapter")
     self.js({"id":i,"added":added});return
    if path=="/api/export-preview":
     ids=d.get("ids",[])
     if not isinstance(ids,list) or not ids or len(ids)>500:raise ValueError("select 1-500 records")
     metas=[catalog.get(i)[0] for i in dict.fromkeys(ids)]
     if any(m.get("contact_replay")=="quarantined" or m["archive_status"] not in ("ok","legacy") for m in metas):
      raise ValueError("unavailable archive or unverified contact data")
     self.js({"records":[{"id":m["id"],"name":m["source_episode"],"split":m["split"]} for m in metas],"supervision":supervision_options(metas)});return
    if path=="/api/export":
     ids=d.get("ids",[])
     if not isinstance(ids,list) or not ids or len(ids)>500:raise ValueError("select 1–500 records, or use CLI")
     metas=[catalog.get(i)[0] for i in ids]
     if sum(m["quality"]["samples"] for m in metas)>200000:raise ValueError("browser export limit 200,000 source rows; use CLI")
     with tempfile.TemporaryDirectory() as td:
      p=pathlib.Path(td)/"brown-export.zip";r=export(catalog,ids,p,d.get("mode","experience"),d.get("feature"),d.get("target"))
      if p.stat().st_size>128*1024*1024:raise ValueError("browser bundle too large; use CLI")
      self.send_bytes(200,p.read_bytes(),"application/zip",{"Content-Disposition":'attachment; filename="brown-export.zip"',"X-Brown-Rows":str(r["rows"])})
     return
    self.js({"error":"Not found"},404)
   except Exception as e:self.fail(e)
 return Handler
def run(catalog,port=8765):
 server=ThreadingHTTPServer(("127.0.0.1",port),handler(catalog));print(f"Brown Workbench: http://127.0.0.1:{server.server_port} - local-only",flush=True)
 try:server.serve_forever()
 except KeyboardInterrupt:pass
 finally:server.server_close()
