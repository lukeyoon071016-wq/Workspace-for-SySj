"""Fail-closed learning qualification for the pinned NAD pilot, not a sensor certificate.

An upstream byte digest, a replay-verification record and source split are separate
facts. Only the allowlisted source mapping can create the replay-verification record.
Other adapters remain available for inspection and never become training-eligible
merely because their original file hash matches.
"""
from __future__ import annotations
from functools import lru_cache
import hashlib,importlib.util,json,pathlib
import numpy as np

ROOT=pathlib.Path(__file__).resolve().parents[1]
REGISTRY=ROOT/"real_data"/"source_manifest.json"
CONVERTER=ROOT/"real_data"/"convert.py"
VERSION="brown.nad.replay.v1"
# Explicit physical-unit allowlist for the reviewed NAD mapper, no typo fallback.
PHYSICAL_UNITS=frozenset({"rad","rad/s","m","N","N*m","A","V","degC"})
SPLITS=frozenset({"train","validation","test"})
SOURCE_KEYS=("id","robot","task","mass_g","split","kind","source_path","revision","license","file","sha256")
def digest(b):return hashlib.sha256(b).hexdigest()
@lru_cache(maxsize=1)
def registry():
 raw=REGISTRY.read_bytes();rows=json.loads(raw)
 by_hash={}
 for s in rows:
  if s.get("status")!="acquired":continue
  h=s["sha256"]
  if h in by_hash:raise ValueError("ambiguous pinned source digest")
  by_hash[h]=s
 return by_hash,digest(json.dumps(rows,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode())
@lru_cache(maxsize=1)
def converter():
 spec=importlib.util.spec_from_file_location("brown_approved_nad_converter",CONVERTER)
 mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
 return mod,digest(CONVERTER.read_text(encoding="utf-8").encode())
def pinned_spec(m):
 return registry()[0].get(m.get("source_sha256"))
def matches_source(m,s):
 if not s:return False
 sm=m.get("source_metadata") or {}
 if s["robot"]!="aloha" and sm!=s:return False
 if any(sm.get(k)!=s.get(k) for k in SOURCE_KEYS):return False
 dataset="aloha" if s["robot"]=="aloha" else "NAD"
 eid=str(m.get("source_episode"))
 if dataset=="NAD" and eid!=s["id"]:return False
 if dataset=="aloha" and not eid.startswith(s["id"]+"_"):return False
 return (m.get("source_schema")=="brown-project.experience.v0.2" and m.get("scope")=="episode" and
         m.get("dataset")==dataset and m.get("robot")==s["robot"] and
         m.get("source_path")==s["source_path"] and m.get("revision")==s["revision"] and
         m.get("license")==s["license"] and m.get("task")==s["task"] and
         m.get("recording_group")==dataset+":"+s["sha256"])
def origin_split(m):
 s=pinned_spec(m)
 return s["split"] if matches_source(m,s) and s.get("split") in SPLITS else "unassigned"
def proof_current(proof,artifact):
 if not isinstance(proof,dict):return False
 return (proof.get("version")==VERSION and proof.get("artifact_sha256")==artifact and
         proof.get("registry_sha256")==registry()[1] and proof.get("converter_sha256")==converter()[1] and
         proof.get("qualification")=="verified_replay")
def verify_nad(m,a,source_root,artifact):
 """Re-read the pinned original with the approved mapping, compare all fields.
 Returns None for unsupported adapters/unknown sources. Mismatch on an eligible
 source is a hard error. The independent regression tests also read the CSV as
 plain numeric records rather than relying on this replay implementation.
 """
 if source_root is None or m.get("dataset")!="NAD" or m.get("source_schema")!="brown-project.experience.v0.2":return None
 s=pinned_spec(m)
 if s is None:return None
 if not matches_source(m,s):raise ValueError("pinned source identity/semantics/split mismatch")
 root=pathlib.Path(source_root).resolve();p=(root/s["file"]).resolve()
 if not p.is_relative_to(root):raise ValueError("source path outside root")
 raw=p.read_bytes()
 if digest(raw)!=s["sha256"]:raise ValueError("pinned original SHA-256 mismatch")
 mod,converter_hash=converter()
 e=mod.nad(mod.read_nad_csv(raw),s)
 expected={"time_s":e["time_s"],"source_row":e["source_row"]}
 expected_channels={}
 for k,c in e["channels"].items():
  sem={f:v for f,v in c.items() if f not in ("v","valid")}
  expected_channels[k]={"role":c["role"],"unit":c["unit"],"frame":c["frame"],"fields":c["fields"],"width":c["v"].shape[1],"source_semantics":sem}
  expected[k+"__value"]=c["v"];expected[k+"__valid"]=c["valid"]
 if m["channels"]!=expected_channels:raise ValueError("replay channel semantics/unit/fields mismatch")
 if set(a)!=set(expected):raise ValueError("replay array keys mismatch")
 for k,v in expected.items():
  w=np.asarray(a[k])
  if w.shape!=v.shape or w.dtype!=v.dtype or not np.array_equal(w,v,equal_nan=True):
   raise ValueError("replay mismatch: "+k)
 if m.get("candidates")!=mod.motion_candidates(e)[1]:raise ValueError("replay candidate annotations mismatch")
 if m.get("lineage_kind")!="csv_line" or m.get("source_label") is not None or m.get("truth")!={"object_state":"unknown","contact_truth":"unknown","physical_reuse":"blocked"}:
  raise ValueError("replay lineage/label mismatch")
 return {"version":VERSION,"qualification":"verified_replay","artifact_sha256":artifact,
         "registry_sha256":registry()[1],"converter_sha256":converter_hash,
         "source_sha256":s["sha256"],"source_id":s["id"],"rows":len(a["time_s"]),
         "source_split":s["split"],"role_status":"verified_mapping",
         "limit":"mapping and values replay-verified, not physical sensor calibration or robot execution"}
