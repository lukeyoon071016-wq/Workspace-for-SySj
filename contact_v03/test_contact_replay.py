"""Offline C11/C12/C19 properties. The tiny synthetic Parquet is a test fixture only."""
import contextlib
import copy
import hashlib
import io
import itertools
import json
import pathlib
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

if __package__:
    from . import contact, diagnostic, evaluate
else:
    import contact, diagnostic, evaluate


class PrefixProperties(unittest.TestCase):
    def test_C11_independent_sign_changes_and_orthogonal_ties(self):
        rng=np.random.default_rng(11)
        t=np.linspace(0,1,30)
        pos=np.c_[t,np.zeros((30,2))]
        wrench=np.zeros((30,3))
        a=np.linspace(0,.3,30)
        audit=np.c_[np.zeros(30),np.cos(a),np.sin(a),np.zeros(30)]
        axes=np.eye(4)[np.arange(1,31)%4]
        for q in (audit,axes,rng.normal(size=(30,4))):
            q=q/np.linalg.norm(q,axis=1,keepdims=True)
            z=contact.quaternion(q)
            self.assertGreater(z[0,np.flatnonzero(z[0])[0]],0)
            if q[0,1]==1 and np.array_equal(q,axes):
                np.testing.assert_array_equal(z,axes)
            A,B,c=contact.features(t,np.c_[pos,q],wrench,wrench)
            for signs in [-np.ones((30,1)),*rng.choice([-1,1],size=(32,30,1))]:
                alt=q*signs
                np.testing.assert_array_equal(contact.quaternion(alt),z)
                aa,bb,cc=contact.features(t,np.c_[pos,alt],wrench,wrench)
                self.assertEqual(aa.tobytes(),A.tobytes())
                self.assertEqual(bb.tobytes(),B.tobytes())
                self.assertEqual(cc,c)

    def test_C12_any_gap_with_unchanged_span_and_boundary(self):
        pose=np.zeros((30,7));pose[:,3]=1
        f=np.zeros((30,3))
        t=np.r_[0.,np.linspace(.05,1,29)]
        contact.features(t,pose,f,f)
        t[1]=np.nextafter(.05,1.)
        audit=np.r_[np.linspace(0,.05,15),np.linspace(.95,1,15)]
        for bad in (audit,t):
            with self.assertRaisesRegex(ValueError,"timestamp gap"):
                contact.features(bad,pose,f,f)
        for i in range(29):
            gaps=np.full(29,(1-.06)/28);gaps[i]=.06
            t=np.r_[0.,np.cumsum(gaps)]
            self.assertAlmostEqual(t[-1],1)
            with self.subTest(interval=i),self.assertRaisesRegex(ValueError,"timestamp gap"):
                contact.features(t,pose,f,f)


SHARD="data/chunk-000/file-000.parquet"


def make_source(root):
    """Four insertions with distinct X; the first three have the same target."""
    sid=np.repeat(np.arange(4),[32,33,34,35])
    n=len(sid)
    ix=np.arange(n)
    for d in ("meta/episodes/chunk-000","data/chunk-000"):
        (root/d).mkdir(parents=True)
    (root/"README.md").write_text("generated test data")
    contact.jsondump(root/"meta/info.json",dict(total_episodes=1,total_frames=n,fps=30))
    contact.jsondump(root/"meta/splits.json",{"0":{"recording":"fixture"}})
    pd.DataFrame({"task_index":[0]},index=["Insert square peg 1."]).to_parquet(root/"meta/tasks.parquet")
    pd.DataFrame([dict(episode_index=0,length=n,dataset_from_index=0,dataset_to_index=n)]).to_parquet(
        root/"meta/episodes/chunk-000/file-000.parquet")
    data=dict(index=ix,episode_index=0,frame_index=ix,timestamp=ix/30,task_index=0)
    data["segment.index"]=sid
    data["segment.success"]=sid!=3
    for name,(w,_,_) in contact.OBS.items():
        v=np.zeros((n,w))
        v[:,0]=(ix+1)*(sid+1)/100.
        if name==contact.POSE:v[:,3]=1
        data[name]=list(v)
    pd.DataFrame(data).to_parquet(root/SHARD)
    pins={}
    for p in root.rglob("*"):
        if p.is_file():
            b=p.read_bytes()
            pins[p.relative_to(root).as_posix()]=dict(revision=contact.REPOS["reassemble"][1],
                                                     bytes=len(b),sha256=hashlib.sha256(b).hexdigest())
    return pins


class ReplayProperties(unittest.TestCase):
    def setUp(self):
        tmp=self.enterContext(tempfile.TemporaryDirectory())
        self.raw=pathlib.Path(tmp)/"raw"
        self.root=self.raw/"reassemble"
        self.out=pathlib.Path(tmp)/"out"
        self.pins=make_source(self.root)
        self.enterContext(patch.object(contact,"_reassemble_pins",return_value=self.pins))
        files={k:(self.root/k,v["sha256"]) for k,v in self.pins.items()}
        with patch.object(contact,"manifest",return_value=(files,[],[])),contextlib.redirect_stdout(io.StringIO()):
            self.summary=contact.reassemble(self.raw,self.out)
        self.records=json.loads((self.out/"records.json").read_bytes())
        with np.load(self.out/"features.npz") as data:self.A,self.B=data["A"],data["B"]
        self.write(self.records,self.A,self.B)

    def write(self,records,A,B,*,rebind=False):
        summary=copy.deepcopy(self.summary)
        if rebind:
            summary["feature_binding"]=contact.feature_binding(records,A,B)
            summary["counts"]["eligible_insertions"]=len(records)
        contact.jsondump(self.out/"reassemble_summary.json",summary)
        contact.jsondump(self.out/"records.json",records)
        np.savez_compressed(self.out/"features.npz",A=A,B=B)

    def reject(self,reason):
        with patch.object(evaluate,"_score_folds",side_effect=AssertionError("fit before replay")):
            with self.assertRaisesRegex(ValueError,reason):
                evaluate.run(self.out,self.raw)
        self.assertFalse((self.out/"evaluation.json").exists())

    def test_C19_good_roundtrip_and_single_shard(self):
        self.assertEqual([x["label"] for x in self.records],[1,1,1,0])
        self.assertEqual([x["source_global_rows"] for x in self.records],[[0,29],[32,61],[65,94],[99,128]])
        rows=list(contact.replay_reassemble(self.root,shard=SHARD))
        self.assertEqual(len(rows),4)
        for i,(segment,arrays,a,b) in enumerate(rows):
            self.assertEqual(segment["source"],self.records[i])
            self.assertEqual(segment["contact_truth"],"unknown")
            self.assertEqual(arrays["source_global_index"][0],self.records[i]["source_global_rows"][0])
            np.testing.assert_array_equal(a,self.A[i])
            np.testing.assert_array_equal(b,self.B[i])
        with contextlib.redirect_stdout(io.StringIO()):
            evaluate.run(self.out,self.root)
        result=json.loads((self.out/"evaluation.json").read_bytes())
        for key in ("primary","strict_family"):
            self.assertEqual(result[key]["input_replay"]["rows"],4)
            self.assertEqual(result[key]["status"],"INSUFFICIENT")

    def test_C19_all_same_label_permutations_even_with_recomputed_digests(self):
        for perm in itertools.permutations(range(3)):
            if perm==(0,1,2):continue
            idx=[*perm,3]
            for changed in ("A","B","AB","B-extra"):
                a=self.A[idx] if "A" in changed else self.A
                b=self.B[idx] if "B" in changed else self.B
                if changed=="B-extra":b[:,:self.A.shape[1]]=self.A
                with self.subTest(perm=perm,changed=changed):
                    self.write(self.records,a,b,rebind=True)
                    self.reject(changed[0]+" replay mismatch")
        self.write(self.records,np.roll(self.A,1,axis=0),np.roll(self.B,1,axis=0))
        self.reject("binding")
        with self.assertRaisesRegex(ValueError,"binding"):
            diagnostic.main(self.raw,self.out)
        self.assertFalse((self.out/"diagnostic.json").exists())

    def test_C19_rebound_labels_lineage_and_inventory(self):
        for field,value in (("label",0),("label",True),("id","bad"),("recording",2),
                            ("task","other"),("family","other"),("source_path","other"),
                            ("source_sha256","0"*64),("source_global_rows",[1,30]),
                            ("source_segment_rows",[0,29])):
            with self.subTest(field=field,value=value):
                altered=copy.deepcopy(self.records);altered[0][field]=value
                self.write(altered,self.A,self.B,rebind=True)
                self.reject("record/label")
        for idx in ([1,0,2,3],[0,1,2]):
            self.write([self.records[i] for i in idx],self.A[idx],self.B[idx],rebind=True)
            self.reject("record/label")
        self.write([self.records[0],*self.records[:-1]],self.A,self.B)
        self.reject("duplicate")

    def test_C19_shape_dtype_context_and_source_bytes(self):
        for a in (self.A[:-1],self.A.astype(np.float32),self.A.ravel(),self.A*np.nan):
            self.write(self.records,a,self.B)
            self.reject("invalid feature")
        self.write(self.records,self.A[:,:-1],self.B,rebind=True)
        self.reject("A replay mismatch")
        for key in ("version","registry_sha256","transform_sha256","rows"):
            with patch.dict(self.summary["feature_binding"],{key:"incorrect"}):
                self.write(self.records,self.A,self.B)
                self.reject("binding")
        self.write(self.records,self.A,self.B)
        with self.assertRaisesRegex(ValueError,"unknown REASSEMBLE shard"):
            list(contact.replay_reassemble(self.root,shard="../"+SHARD))
        for path in (SHARD,"meta/tasks.parquet","meta/splits.json","meta/info.json"):
            p=self.root/path;b=p.read_bytes()
            p.write_bytes(b[:-1]+bytes([b[-1]^1]))
            self.reject("SHA-256 mismatch")
            p.write_bytes(b)
        (self.root/SHARD).unlink()
        self.reject("missing or invalid pinned")

    def test_C12_unknown_derivative_cadence_blocked(self):
        p=self.root/"meta/info.json"
        for fps in (None,29,60):
            meta=dict(total_episodes=1,total_frames=134)
            if fps is not None:meta["fps"]=fps
            contact.jsondump(p,meta)
            self.pins["meta/info.json"].update(bytes=p.stat().st_size,sha256=hashlib.sha256(p.read_bytes()).hexdigest())
            with self.assertRaisesRegex(ValueError,"30 Hz"):
                list(contact.replay_reassemble(self.root))
