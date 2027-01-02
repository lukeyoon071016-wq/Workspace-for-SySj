import json, os, pathlib, unittest
import numpy as np
import pandas as pd
from convert import add, layout, strict_time, nad, load_all, motion_candidates
from experiment import features, run
from protocol import assessment, check_inventory, fold

RAW=pathlib.Path(os.environ.get("BROWN_RAW","raw/pilot"))
class ProtocolTests(unittest.TestCase):
    def setUp(self):
        pins=json.loads(pathlib.Path(__file__).with_name("source_manifest.json").read_bytes())
        self.rows=[dict(episode=s["id"],robot=s["robot"],task=s["task"],mass=s["mass_g"],
                        split=s["split"],sha256=s["sha256"]) for s in pins
                   if s["robot"] in ("omx","so101") and s["kind"]=="payload"]

    def test_exact_inventory(self):
        self.assertTrue(check_inventory(self.rows))
        self.assertFalse(check_inventory(self.rows[:-1]))
        with self.assertRaises(ValueError):check_inventory(self.rows[:-1]+self.rows[:1])
        self.rows[0]["split"]="test"
        with self.assertRaises(ValueError):check_inventory(self.rows)

    def test_mass_and_source_holdout(self):
        tested=set()
        for robot in ("omx","so101"):
            for mass in (200,300,400):
                test,src,pool=fold(self.rows,robot,mass)
                self.assertEqual(len(test),2)
                self.assertTrue(all(r["split"]=="test" and r["mass"]==mass for r in test))
                self.assertTrue(all(r["split"]=="train" and r["mass"]!=mass
                                    for r in src+sum(pool.values(),[])))
                tested.update(r["episode"] for r in test)
        self.assertEqual(len(tested),12)
        src[0]["sha256"]=test[0]["sha256"]
        with self.assertRaises(ValueError):fold(self.rows,robot,mass)

    def test_repeats_and_impossible_margin(self):
        scores={"A":.90,"B":.97,"C":1.}
        records=[dict(test_ids=["one","two"])]*5
        result=assessment(scores,True,True,False,records)
        self.assertEqual(result["status"],"NOT_SUPPORTED")
        self.assertEqual(result["distinct_test_episodes"],2)
        self.assertFalse(result["historical_margin_feasible"])
        self.assertAlmostEqual(result["maximum_improvement"],.03)
        self.assertEqual(assessment(scores,True,False,True,records)["status"],"DESCRIPTIVE_ONLY")
        self.assertEqual(assessment({},False,True,True,[])["status"],"INCOMPLETE")
        self.assertIsNone(result["policy_success"])
        self.assertIsNone(result["demonstration_savings"])

class Semantics(unittest.TestCase):
    def test_force_sentinel_not_zero(self):
        e=layout([2,3,4]);add(e,"force",[-999,0,4],["f"],"measured","N",sentinel=-999)
        c=e["channels"]["force"];self.assertTrue(np.isnan(c["v"][0,0]));self.assertEqual(c["valid"].ravel().tolist(),[False,True,True]);self.assertEqual(c["v"][1,0],0)
    def test_reserved_zero_not_measurement(self):
        e=layout([2]);add(e,"reserved",[0],["f"],"reserved","N");self.assertFalse(e["channels"]["reserved"]["valid"].any())
    def test_bad_clock_rejected(self):
        for t in ([0,0],[1,0],[0,float("nan")],[]):
            with self.subTest(t=t),self.assertRaises(ValueError):strict_time(t)
    def test_C08_elapsed_clock_precision(self):
        for t in ([-1e16,0.,1.],[-1e308,1e308],[2**53+1,2**53+2],[0,1+2j]):
            with self.subTest(t=t),self.assertRaises(ValueError):strict_time(t)
        for offset in (0.,1e6,1e12):
            np.testing.assert_array_equal(strict_time(offset+np.arange(10)/8),np.arange(10)/8)
    def test_gap_not_a_skill(self):
        e=layout([2,3,4,5]);e["time_s"]=np.array([0.,.1,1.,1.1])
        add(e,"arm_joint_position",[[0],[1],[2],[3]],["a"],"measured","rad")
        s,c=motion_candidates(e);self.assertTrue(np.isnan(s[1]));self.assertTrue(all(not(a["start_s"]<1 and a["end_s"]>.1) for a in c))
    def test_no_unknown_object_state_invention(self):
        self.assertEqual(set(layout([0])["unknown_object_state"]),{"pose","held","contact_geometry","task_success"})
    def test_features_ignore_annotation_and_command(self):
        e=layout(range(101));e["time_s"]=np.linspace(0,1,101);add(e,"arm_joint_position",np.sin(e["time_s"]),["a"],"measured","rad")
        f=features(e);add(e,"payload_weight_label",np.ones(101)*999,["label"],"annotation","N");add(e,"command",np.ones(101),["cmd"],"command","rad")
        self.assertTrue(all(np.array_equal(a,b) for a,b in zip(f,features(e))))
    def test_missing_required_column_rejected(self):
        with self.assertRaises(ValueError):nad(pd.DataFrame({"timestamp":[0,1]}),{"robot":"omx","kind":"payload"})
class RealRecords(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.es,cls.fail=load_all(RAW)
        if not cls.es:raise RuntimeError("no real data acquired")
        cls.robots={e["source"]["robot"]:e for e in cls.es}
    def test_four_platforms(self):self.assertEqual(set(self.robots),{"omx","so101","franka","aloha"})
    def test_all_acquired_files_parsed(self):
        m=json.loads((RAW/"manifest.json").read_text());expected={x["id"] for x in m if x["status"]!="acquired"}
        self.assertEqual({f["id"] for f in self.fail},expected)
        self.assertEqual({e["source"]["id"] for e in self.es},{x["id"] for x in m if x["status"]=="acquired" and x["kind"]!="metadata"})
    def test_complete_source_columns(self):
        for e in self.es:
            if e["source"]["robot"]=="aloha":continue
            df=pd.read_csv(RAW/e["source"]["file"]);mapped=[f for c in e["channels"].values() for f in c["fields"]]
            self.assertEqual(set(mapped),set(df.columns)-{"timestamp"})
            self.assertEqual(len(mapped),len(set(mapped)))
            self.assertEqual(len(df),e["n"])
    def test_masks_shapes_and_no_unknown_hold(self):
        for e in self.es:
            self.assertTrue(np.all(np.diff(e["time_s"])>0));self.assertIn("held",e["unknown_object_state"])
            for c in e["channels"].values():
                self.assertEqual(c["v"].shape,c["valid"].shape)
                self.assertTrue(np.isfinite(c["v"][c["valid"]]).all())
                self.assertTrue(np.isnan(c["v"][~c["valid"]]).all())
    def test_robot_specific_units(self):
        a=self.robots["omx"]["channels"];b=self.robots["so101"]["channels"];f=self.robots["franka"]["channels"];z=self.robots["aloha"]["channels"]
        self.assertEqual(a["arm_joint_position"]["v"].shape[1],4);self.assertEqual(b["arm_joint_position"]["v"].shape[1],5);self.assertEqual(f["arm_joint_position"]["v"].shape[1],7)
        self.assertEqual(a["motor_current"]["unit"],"A");self.assertEqual(b["motor_current"]["unit"],"register_count")
        self.assertEqual(f["external_joint_torque"]["role"],"estimated");self.assertEqual(z["robot_native_state"]["unit"],"source_native_unknown")
        self.assertEqual(z["robot_native_action"]["v"].shape[1],14)
    def test_so101_conversion_numeric(self):
        e=self.robots["so101"];df=pd.read_csv(RAW/e["source"]["file"])
        np.testing.assert_allclose(e["channels"]["arm_joint_velocity"]["v"][:,0],df.vel1*2*np.pi/4096)
        np.testing.assert_allclose(e["channels"]["bus_voltage"]["v"][:,0],df.volts1*.1)
    def test_payload_not_measurement(self):
        for e in self.es:
            if e["source"]["kind"]=="payload":self.assertEqual(e["channels"]["payload_weight_label"]["role"],"annotation");self.assertNotIn("tool_force",e["channels"])
    def test_actual_measured_force(self):
        e=next(e for e in self.es if e["source"]["kind"]=="measured");f=e["channels"]["tool_force"];self.assertEqual(f["role"],"measured");self.assertTrue(f["valid"].any())
    def test_aloha_does_not_impute_units_or_event(self):
        es=[e for e in self.es if e["source"]["robot"]=="aloha"];self.assertEqual(len(es),50)
        for e in es:
            self.assertEqual(motion_candidates(e),(None,[]));self.assertEqual(e["channels"]["source_terminal"]["role"],"annotation")
    def test_candidate_source_provenance(self):
        for e in self.es:
            for c in motion_candidates(e)[1]:
                self.assertEqual(c["source_rows"],[int(e["source_row"][c["start_sample"]]),int(e["source_row"][c["end_sample"]])]);self.assertEqual(c["object_effect"],"unknown")
if __name__=="__main__":unittest.main()
