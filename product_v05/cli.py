import argparse,json,pathlib,sys
from core import Catalog,ingest_native,load_preview,export,short,raw_csv
def main():
 if hasattr(sys.stdout,"reconfigure"):sys.stdout.reconfigure(encoding="utf-8",errors="backslashreplace")
 p=argparse.ArgumentParser(prog="brown");p.add_argument("--store",type=pathlib.Path,default=pathlib.Path(".brown-workbench"))
 sub=p.add_subparsers(dest="cmd",required=True)
 q=sub.add_parser("ingest");q.add_argument("normalized",type=pathlib.Path);q.add_argument("--raw",type=pathlib.Path)
 q=sub.add_parser("native");q.add_argument("manifest",type=pathlib.Path)
 q=sub.add_parser("audit");q.add_argument("report",type=pathlib.Path)
 q=sub.add_parser("demo");q.add_argument("--path",type=pathlib.Path,default=pathlib.Path(__file__).parent/"demo"/"previews.json")
 q=sub.add_parser("csv");q.add_argument("file",type=pathlib.Path);q.add_argument("--robot",required=True);q.add_argument("--kind",required=True)
 q=sub.add_parser("list");q.add_argument("--robot");q.add_argument("--dataset")
 sub.add_parser("stats")
 q=sub.add_parser("export");q.add_argument("out",type=pathlib.Path);q.add_argument("--id",action="append");q.add_argument("--signature");q.add_argument("--robot");q.add_argument("--dataset");q.add_argument("--mode",choices=["experience","command_supervision"],default="experience");q.add_argument("--feature");q.add_argument("--target")
 q=sub.add_parser("serve");q.add_argument("--port",type=int,default=8765);q.add_argument("--demo",action="store_true")
 a=p.parse_args();c=Catalog(a.store)
 if a.cmd=="ingest":r=c.ingest_dir(a.normalized,a.raw)
 elif a.cmd=="native":r=ingest_native(c,a.manifest)
 elif a.cmd=="audit":r=c.set_audit(a.report)
 elif a.cmd=="demo":r={"records":load_preview(c,a.path)}
 elif a.cmd=="csv":r={"record":raw_csv(c,a.file.read_bytes(),a.robot,a.kind,a.file.name)}
 elif a.cmd=="stats":r=c.stats()
 elif a.cmd=="list":r=[short(m) for m in c.list() if (not a.robot or m["robot"]==a.robot) and (not a.dataset or m["dataset"]==a.dataset)]
 elif a.cmd=="export":
  ids=a.id or [m["id"] for m in c.list() if(not a.signature or m["signature"]==a.signature)and(not a.robot or m["robot"]==a.robot)and(not a.dataset or m["dataset"]==a.dataset)]
  r=export(c,ids,a.out,a.mode,a.feature,a.target)
 else:
  if a.demo:load_preview(c,pathlib.Path(__file__).parent/"demo"/"previews.json")
  from server import run
  run(c,a.port);return
 print(json.dumps(r,ensure_ascii=False,indent=2))
 if isinstance(r,dict) and r.get("failed"):sys.exit(2)
if __name__=="__main__":
 try:main()
 except (ValueError,KeyError,OSError) as e:
  print("Brown:",e,file=sys.stderr)
  print("Check the source and store paths. Exports require a new filename; contact imports require ingest --raw for export.",file=sys.stderr)
  sys.exit(2)
