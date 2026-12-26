"""Finite SE(3) and evidence-gated frame transforms; no implicit cross-frame identity."""
from dataclasses import dataclass,replace
import numpy as np
from scipy.spatial.transform import Rotation

def pose(xyz,quat_xyzw):
 p=np.asarray(xyz,float);q=np.asarray(quat_xyzw,float)
 if p.shape!=(3,) or q.shape!=(4,) or not np.isfinite(np.r_[p,q]).all():raise ValueError("invalid pose")
 norm=np.linalg.norm(q)
 if abs(norm-1)>.01:raise ValueError("invalid quaternion norm")
 T=np.eye(4);T[:3,:3]=Rotation.from_quat(q/norm).as_matrix();T[:3,3]=p
 return T,float(norm)
def validate(T):
 T=np.asarray(T,float)
 if T.shape!=(4,4) or not np.isfinite(T).all() or not np.allclose(T[3],[0,0,0,1],atol=1e-10) or not np.allclose(T[:3,:3].T@T[:3,:3],np.eye(3),atol=1e-8) or not np.isclose(np.linalg.det(T[:3,:3]),1,atol=1e-8):raise ValueError("invalid SE3")
 return T
def inverse(T):
 T=validate(T);U=np.eye(4);U[:3,:3]=T[:3,:3].T;U[:3,3]=-U[:3,:3]@T[:3,3];return U
def transform(T,xyz):
 T=validate(T);x=np.asarray(xyz,float)
 if x.shape[-1:]!=(3,) or not np.isfinite(x).all():raise ValueError("invalid xyz")
 return x@T[:3,:3].T+T[:3,3]
def wrench_at_new_origin(T_new_old,force_old,torque_old):
 # T maps coordinates old into new; p is old origin at new coordinates.
 # Torque is moment about OLD origin. Shift only with length in m and wrench SI verified by caller.
 T=validate(T_new_old);f=np.asarray(force_old,float);m=np.asarray(torque_old,float)
 if f.shape!=(3,) or m.shape!=(3,) or not np.isfinite(np.r_[f,m]).all():raise ValueError("invalid wrench")
 F=T[:3,:3]@f;M=T[:3,:3]@m+np.cross(T[:3,3],F)
 return F,M
@dataclass(frozen=True)
class Edge:
 parent:str
 child:str
 T:object
 evidence_id:str
 scope:str
 unit:str
 proof:str # measured_calibration, documented, conditional, unknown
 valid_from:float|None
 valid_to:float|None
 translation_error_bound_m:float|None=None
 rotation_error_bound_rad:float|None=None
 def usable(self,scope,t):
  return bool(self.proof=="measured_calibration" and self.evidence_id and self.unit=="m" and self.scope==scope and np.isfinite(t) and self.valid_from is not None and self.valid_to is not None and self.valid_from<=t<=self.valid_to)
 as_dict=lambda self:{k:v for k,v in self.__dict__.items() if k!="T"}
class FrameGraph:
 def __init__(self):self.edges=[]
 def add(self,e):
  if e.proof not in ("measured_calibration","documented","conditional","unknown"):raise ValueError("unregistered proof type")
  if not e.parent or not e.child or e.parent==e.child:raise ValueError("invalid frame edge")
  if e.T is not None:validate(e.T)
  if e.proof=="measured_calibration" and (not e.evidence_id or e.unit!="m" or e.valid_from is None or e.valid_to is None or not np.isfinite([e.valid_from,e.valid_to]).all() or e.valid_from>e.valid_to):raise ValueError("verified edge lacks evidence/metric validity")
  if e.proof=="measured_calibration":
   u=[e.translation_error_bound_m,e.rotation_error_bound_rad]
   if any(x is None for x in u) or not np.isfinite(u).all() or min(u)<0:raise ValueError("verified edge lacks nonnegative uncertainty bound")
  if e.T is not None:
   T=validate(e.T).copy();T.setflags(write=False);e=replace(e,T=T)
  self.edges.append(e)
 def resolve(self,parent,child,scope,t):
  if not scope or t is None or not np.isfinite(t):return {"status":"UNKNOWN","reason":"invalid scope/time","matrix":None}
  if parent==child:return {"status":"OBSERVABLE","matrix":np.eye(4),"evidence":[]}
  # Enumerate paths among only verified edges; refuse inconsistent paths.
  graph={}
  for e in self.edges:
   if e.T is None or not e.usable(scope,t):continue
   graph.setdefault(e.child,[]).append((e.parent,validate(e.T),e.evidence_id))
   graph.setdefault(e.parent,[]).append((e.child,inverse(e.T),e.evidence_id))
  queue=[(child,np.eye(4),[],{child})];paths=[]
  while queue:
   node,T,ev,seen=queue.pop()
   if node==parent:paths.append((T,ev));continue
   for nxt,U,evid in graph.get(node,[]):
    if nxt not in seen:queue.append((nxt,U@T,ev+[evid],seen|{nxt}))
  if not paths:return {"status":"UNKNOWN","reason":"no verified metric frame path for scope/time","matrix":None}
  if not all(np.allclose(paths[0][0],T,atol=1e-8,rtol=1e-8) for T,_ in paths):return {"status":"UNKNOWN","reason":"inconsistent calibration paths","matrix":None}
  return {"status":"OBSERVABLE","matrix":paths[0][0],"evidence":paths[0][1]}
def transform_wrench(graph,new_frame,old_frame,scope,t,force,torque,*,force_unit,torque_unit,origin_frame,measurement_evidence):
 # Do not treat rotation-only sensor-axis conversion as a torque about a new origin.
 if force_unit!="N" or torque_unit!="N*m" or origin_frame!=old_frame or not measurement_evidence:
  return {"status":"UNKNOWN","reason":"missing SI wrench unit, physical origin or measurement evidence"}
 path=graph.resolve(new_frame,old_frame,scope,t)
 if path["status"]!="OBSERVABLE":return path
 F,M=wrench_at_new_origin(path["matrix"],force,torque)
 return {"status":"OBSERVABLE","force_N":F,"torque_Nm":M,"calibration_evidence":path["evidence"],"measurement_evidence":measurement_evidence,"origin_frame":new_frame}
def capability_report(facts):
 required=("base_to_board_verified","tool_to_object_verified","target_pose_geometry_verified","wrench_unit_frame_origin_verified","clock_alignment_verified","independent_contact_effect_label","calibration_uncertainty_verified")
 missing=[k for k in required if facts.get(k) is not True]
 return {"status":"READY_FOR_OFFLINE_PHYSICAL_REUSE_TEST" if not missing else "BLOCKED","missing":missing,"executable":False}
