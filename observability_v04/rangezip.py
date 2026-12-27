"""Bounded public HTTP Range reader; only verified partial responses accepted."""
import argparse,hashlib,io,json,pathlib,re,urllib.request,zipfile
if __package__:
 from .brown_download import check_native, open_verified
 from .source_https import SourceHTTPS
else:
 from brown_download import check_native, open_verified
 from source_https import SourceHTTPS
URL="https://researchdata.tuwien.ac.at/records/0ewrv-8cb44/files/data.zip?download=1"
SIZE=58881334586
class RangeFile(io.RawIOBase):
 def __init__(self,url=URL,size=SIZE,cap=650*1024*1024):
  self.url=url;self.size=size;self.pos=0;self.cap=cap;self.received=0;self.requests=0
  self.https=SourceHTTPS()
 def readable(self):return True
 def seekable(self):return True
 def tell(self):return self.pos
 def seek(self,off,whence=0):
  target=off if whence==0 else self.pos+off if whence==1 else self.size+off
  if target<0:raise ValueError("negative seek")
  self.pos=target;return target
 def read(self,n=-1):
  if n<0:n=self.size-self.pos
  n=min(n,max(0,self.size-self.pos))
  if n==0:return b""
  if n>32*1024*1024:raise ValueError("single range cap")
  if self.received+n>self.cap:raise ValueError("range byte budget")
  end=self.pos+n-1
  req=urllib.request.Request(self.url,headers={"Range":f"bytes={self.pos}-{end}"})
  with open_verified(req,timeout=45,https=self.https) as r:
   if r.status!=206 or r.headers.get("Content-Range")!=f"bytes {self.pos}-{end}/{self.size}":raise ValueError("unexpected range response; do not read full archive")
   b=r.read(n+1)
   if len(b)!=n:raise ValueError("incomplete range")
  self.received+=n;self.requests+=1;self.pos+=n
  return b
 def readinto(self,b):
  d=self.read(len(b));b[:len(d)]=d;return len(d)
def index():
 remote=RangeFile(cap=2*1024*1024)
 with zipfile.ZipFile(remote) as z:
  entries=[dict(name=x.filename,compressed=x.compress_size,uncompressed=x.file_size,crc32=f"{x.CRC:08x}",header_offset=x.header_offset) for x in z.infolist() if x.filename.endswith(".h5")]
 return entries,remote.received,remote.requests
def extract(out,entries):
 remote=RangeFile();out.mkdir(parents=True,exist_ok=True);results=[]
 with zipfile.ZipFile(remote) as z:
  for e in entries:
   name=pathlib.PurePosixPath(e["name"]).name; p=out/name; tmp=p.with_suffix(".part")
   try:
    h=hashlib.sha256();size=0
    with z.open(e["name"]) as src,open(tmp,"wb") as f:
     while True:
      b=src.read(8*1024*1024)
      if not b:break
      size+=len(b)
      if size>e["uncompressed"]:raise ValueError("uncompressed size mismatch")
      f.write(b);h.update(b)
    if size!=e["uncompressed"]:raise ValueError("truncated member")
    # Python ZipExtFile checks ZIP CRC upon complete read.
    check_native(tmp,e,h.hexdigest())
    tmp.replace(p);results.append({**e,"local_file":name,"sha256":h.hexdigest(),"status":"acquired"})
   except Exception as exc:
    if tmp.exists():tmp.unlink()
    results.append({**e,"status":"unavailable","error":str(exc)})
   print(results[-1],flush=True)
 return results,remote.received,remote.requests
def offline_members(out,entries):
 if not entries:raise ValueError("empty offline selection")
 rows=[]
 for e in entries:
  name=pathlib.PurePosixPath(e["name"]).name
  digest=check_native(out/name,e)
  rows.append({**e,"local_file":name,"sha256":digest,"status":"acquired"})
 return rows,0,0

if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("out",type=pathlib.Path);p.add_argument("--select",type=pathlib.Path);p.add_argument("--offline",action="store_true");a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
 if a.offline and not a.select:p.error("--offline requires --select")
 if a.select:
  rows,b,n=(offline_members if a.offline else extract)(a.out,json.loads(a.select.read_text()));name="member_manifest.json"
 else:
  rows,b,n=index();name="archive_index.json"
 if a.select and (not rows or any(row["status"]!="acquired" for row in rows)):
  raise SystemExit("Incomplete acquisition; manifest not updated. See errors above.")
 (a.out/name).write_text(json.dumps({"source_url":URL,"archive_size":SIZE,"received_bytes":b,"range_requests":n,"entries":rows},indent=2))
 print(name,len(rows),b,n)
