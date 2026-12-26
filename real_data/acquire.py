"""Download a predeclared bounded subset from original public sources. No synthetic fallback."""
import argparse, base64, concurrent.futures, hashlib, json, pathlib, urllib.error, urllib.request
NAD_REV="101d5e4cb2cd866b30c93af6913e32b2fdce09a8"
ALOHA_REV="92955878beb0da15eee5d4d869841577f87e903e"
NAD="https://raw.githubusercontent.com/Frank-ZY-Dou/Dynamics-Modeling/"+NAD_REV+"/NeuralActuator/"
ALOHA="https://huggingface.co/datasets/lerobot/aloha_static_tape/resolve/"+ALOHA_REV+"/"
def items():
    for robot in ("omx","so101"):
        for mass in (200,300,400):
            for task in ("lift_hold","pick_place"):
                if robot=="omx":
                    suffix=f"go_up_and_stay_still_with_object_{mass}g" if task=="lift_hold" else f"pick_place_object_{mass}g"
                    prefix="data/weight/"+suffix
                else:
                    prefix=f"data/so101/{'go_up_and_stay_still' if task=='lift_hold' else 'pick_and_place'}/{mass}g"
                for split,count in (("train",8),("validation",1),("test",1)):
                    for n in range(1,count+1):
                        rel=f"{prefix}/{split}/{n:03}.csv"
                        yield dict(id=f"{robot}_{task}_{mass}_{split}_{n:03}",robot=robot,task=task,mass_g=mass,split=split,kind="payload",url=NAD+rel,source_path=rel,revision=NAD_REV,license="MIT",ext="csv")
    for mode,p in (("measured","force_sensor/force_x_plus"),("missing","force_sensor/force_x_plus_ref"),("missing","force_unlabeled/pick_place_empty")):
        rel=f"data/{p}/test/001.csv"
        yield dict(id=p.replace("/","_"),robot="omx",task=p.split("/")[-1],mass_g=None,split="test",kind=mode,url=NAD+rel,source_path=rel,revision=NAD_REV,license="MIT",ext="csv")
    for mass,trial in ((200,6),(300,1),(400,1),(500,6),(600,3)):
        rel=f"data/franka/lift_hold/test/{mass}_{trial:03}.csv"
        yield dict(id=f"franka_{mass}_{trial:03}",robot="franka",task="lift_hold",mass_g=mass,split="test",kind="payload",url=NAD+rel,source_path=rel,revision=NAD_REV,license="MIT",ext="csv")
    for name,rel,ext in (("aloha_tape","data/chunk-000/file-000.parquet","parquet"),("aloha_meta","meta/info.json","json")):
        yield dict(id=name,robot="aloha",task="tape",mass_g=None,split="train",kind="metadata" if ext=="json" else "trajectory",url=ALOHA+rel,source_path=rel,revision=ALOHA_REV,license="Apache-2.0",ext=ext)
def download(out, spec):
    path=out/(spec["id"]+"."+spec["ext"])
    try:
        retrieval={}
        if not path.exists():
            try:
                with urllib.request.urlopen(spec["url"],timeout=35) as r:
                    data=r.read(25*1024*1024+1)
            except urllib.error.HTTPError as exc:
                if exc.code!=503 or spec["robot"] not in ("omx","so101","franka"):raise
                # Same public pinned Git blob via official API after transient service error.
                url=f"https://api.github.com/repos/Frank-ZY-Dou/Dynamics-Modeling/contents/NeuralActuator/{spec['source_path']}?ref={spec['revision']}"
                with urllib.request.urlopen(url,timeout=35) as r:
                    d=json.loads(r.read(34*1024*1024+1))
                if d.get("encoding")!="base64" or d["size"]>25*1024*1024:raise ValueError("unexpected API response")
                data=base64.b64decode(d["content"])
                if len(data)!=d["size"] or hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()!=d["sha"]:raise ValueError("Git blob check failed")
                retrieval["retrieval_url"]=url
            if len(data)>25*1024*1024: raise ValueError("file exceeds bounded pilot limit")
            path.write_bytes(data)
        data=path.read_bytes()
        return {**spec,**retrieval,"status":"acquired","bytes":len(data),"sha256":hashlib.sha256(data).hexdigest(),"file":path.name}
    except Exception as e:
        return {**spec,"status":"unavailable","error":str(e)}
def main():
    p=argparse.ArgumentParser();p.add_argument("out",type=pathlib.Path);p.add_argument("--workers",type=int,default=8);a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    specs=list(items())
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool:
        rows=list(pool.map(lambda x:download(a.out,x),specs))
    (a.out/"manifest.json").write_text(json.dumps(rows,indent=2))
    print("ACQUIRED",sum(r["status"]=="acquired" for r in rows),"/",len(rows),"bytes",sum(r.get("bytes",0) for r in rows))
    for r in rows:
        if r["status"]!="acquired":print(r["id"],r["error"])
if __name__=="__main__":main()
