"""Acquire original official pose metadata from the public source with published checksum."""
import argparse,hashlib,json,pathlib
if __package__:
 from .source_https import SourceHTTPS
else:
 from source_https import SourceHTTPS
RECORD="https://researchdata.tuwien.ac.at/api/records/0ewrv-8cb44"
POSES="https://researchdata.tuwien.ac.at/records/0ewrv-8cb44/files/poses.zip?download=1"
MD5="2f3f86b65dc6312b504072a2460314c2"
def main(out):
 out.mkdir(parents=True,exist_ok=True)
 https=SourceHTTPS()
 with https.open(RECORD,timeout=30) as r:m=r.read(512*1024+1)
 if len(m)>512*1024:raise ValueError("metadata cap")
 d=json.loads(m);entry=d["files"]["entries"]["poses.zip"]
 if entry["size"]!=89431 or entry["checksum"]!="md5:"+MD5:raise ValueError("upstream record revision mismatch")
 with https.open(POSES,timeout=30) as r:b=r.read(1024*1024+1)
 if len(b)!=entry["size"] or hashlib.md5(b).hexdigest()!=MD5:raise ValueError("source integrity mismatch")
 (out/"tuwien_record.json").write_bytes(m);(out/"tuwien_poses.zip").write_bytes(b)
 print("verified",len(b),hashlib.sha256(b).hexdigest())
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("out",type=pathlib.Path);main(p.parse_args().out)
