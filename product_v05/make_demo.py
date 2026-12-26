"""Generate bounded public-data excerpts from a verified actual catalog. Not supervision."""
import argparse,json,pathlib
from core import Catalog,canonical
def main(catalog,out):
 rows=catalog.list();plans=[("omx","NAD",["arm_joint_position","tool_force","reserved_gripper_force","command_joint_position","bus_voltage"]),
 ("so101","NAD",["arm_joint_position","arm_joint_velocity","motor_current","payload_weight_label","command_joint_position"]),
 ("franka","REASSEMBLE",["observation.state.ee_pose","observation.force","observation.force.base","observation.torque","action"]),
 ("aloha","aloha",["robot_native_state","robot_native_action","source_terminal"]),
 ("piper","Piper insertion",["observation.state","observation.effort","action"])]
 outrows=[]
 for robot,ds,keys in plans:
  rr=[m for m in rows if m["robot"]==robot and m["dataset"]==ds and all(k in m["channels"] for k in keys)]
  if not rr:raise ValueError("demo source unavailable "+ds)
  m,a=catalog.get(sorted(rr,key=lambda m:m["source_episode"])[0]["id"],True);n=min(30,len(a["time_s"]));keys=set(keys)
  m={k:v for k,v in m.items() if k not in ("id","artifact_sha256","signature","quality","split")}
  m["source_episode"]="Preview · "+m["source_episode"];m["scope"]="preview";m["source_integrity"]="preview_excerpt";m["channels"]={k:c for k,c in m["channels"].items() if k in keys};m["source_metadata"]={"extraction":"first "+str(n)+" ordered rows; selected numeric channels; not complete episode","original_source_sha256":m["source_sha256"],"original_scope":"insertion_prefix" if ds=="REASSEMBLE" else "episode","attribution":m["dataset"],"source_row_bounds":[int(a["source_row"][0]),int(a["source_row"][n-1])]};m["source_label"]=None;m["candidates"]=[]
  arr={"time_s":a["time_s"][:n].tolist(),"source_row":a["source_row"][:n].tolist()}
  for k in keys:
   v=a[k+"__value"][:n];mask=a[k+"__valid"][:n];arr[k+"__value"]=[[float(x) if b else None for x,b in zip(r,vv)] for r,vv in zip(v,mask)];arr[k+"__valid"]=mask.tolist()
  outrows.append({"metadata":m,"arrays":arr})
 pathlib.Path(out).write_text(canonical(outrows)+"\n")
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("catalog");p.add_argument("out");a=p.parse_args();main(Catalog(a.catalog),a.out)
