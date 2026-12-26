"""Pinned actual public data; bounded acquisition, no raw video, no fabricated fallback."""
import argparse, pathlib, urllib.request, json, hashlib, concurrent.futures, time
REPOS={
"reassemble":("robot-lev/reassemble","37d242d3532fb17b6f749a26dad6d7aaacf810cd","cc-by-4.0"),
"piper":("Josephzzz/eval_peg-in-hole","24c2b3f11b65cb4b247f59c84b7971a47860d32c","apache-2.0")}
def specs():
 for key,(repo,rev,license) in REPOS.items():
  if key=="reassemble":
   names=["README.md","meta/info.json","meta/tasks.parquet","meta/splits.json","meta/episodes/chunk-000/file-000.parquet"]+[f"data/chunk-000/file-{i:03}.parquet" for i in range(10)]
  else: names=["README.md","meta/info.json"]+[f"data/chunk-000/episode_{i:06}.parquet" for i in range(100)]
  for name in names:
   yield dict(dataset=key,repo=repo,revision=rev,license=license,path=name,url=f"https://huggingface.co/datasets/{repo}/resolve/{rev}/{name}")
def fetch(s,out):
 path=out/s["dataset"]/s["path"];path.parent.mkdir(parents=True,exist_ok=True)
 for attempt in range(3):
  try:
   if not path.exists():
    tmp=path.with_suffix(path.suffix+".part")
    with urllib.request.urlopen(s["url"],timeout=45) as r,open(tmp,"wb") as f:
     count=0
     while True:
      b=r.read(1024*1024)
      if not b:break
      count+=len(b)
      if count>55*1024*1024:raise ValueError("bounded file cap")
      f.write(b)
     if r.headers.get("Content-Length") and count!=int(r.headers["Content-Length"]):raise ValueError("truncated response")
    tmp.replace(path)
   b=path.read_bytes()
   return {**s,"bytes":len(b),"sha256":hashlib.sha256(b).hexdigest(),"status":"acquired","local_path":str(path.relative_to(out))}
  except Exception as e:
   error=str(e)
   if attempt<2:time.sleep(0.5)
 return {**s,"status":"unavailable","error":error}
def main():
 p=argparse.ArgumentParser();p.add_argument("out",type=pathlib.Path);p.add_argument("--workers",type=int,default=4);p.add_argument("--dataset",choices=REPOS);a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
 # Record official pinned file inventory and LFS/Git blob hashes for independent verification.
 for key,(repo,rev,license) in REPOS.items():
  if a.dataset not in (None,key):continue
  ap=a.out/(repo.replace("/","_")+"_api.json")
  if not ap.exists():
   with urllib.request.urlopen(f"https://huggingface.co/api/datasets/{repo}/revision/{rev}?blobs=true",timeout=35) as r:d=json.load(r)
   if d.get("sha")!=rev:raise ValueError("pinned source inventory mismatch")
   ap.write_text(json.dumps(d))
 selected=[s for s in specs() if a.dataset is None or s["dataset"]==a.dataset]
 with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool:
  rows=list(pool.map(lambda s:fetch(s,a.out),selected))
 fname=(a.dataset or "all")+"_manifest.json";(a.out/fname).write_text(json.dumps(rows,indent=2));print(fname,"acquired",sum(s["status"]=="acquired" for s in rows),"/",len(rows),sum(s.get("bytes",0) for s in rows),flush=True)
if __name__=="__main__":main()
