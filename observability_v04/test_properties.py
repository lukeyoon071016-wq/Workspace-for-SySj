"""Generated offline download/TLS regressions, no network."""
import hashlib,itertools,io,json,os,pathlib,random,runpy,ssl,tempfile,unittest,urllib.error
from unittest.mock import patch,Mock
import acquire_pose,brown_download,rangezip,source_https
def error(code):
 e=ssl.SSLCertVerificationError("verification failed");e.verify_code=code;return urllib.error.URLError(e)
class HTTPSProperties(unittest.TestCase):
 def test_P11_retry_gate_truth_table_and_failed_retry_not_cached(self):
  for platform,code,file,dir_,cached in itertools.product(("win32","linux"),(10,62,18,20,None),("","custom.pem"),("","custom-dir"),(False,True)):
   with self.subTest(platform=platform,code=code,file=file,dir=dir_,cached=cached):
    s=source_https.SourceHTTPS();previous=object() if cached else None;s.context=previous
    with patch.object(source_https.sys,"platform",platform),patch.dict(os.environ,SSL_CERT_FILE=file,SSL_CERT_DIR=dir_),patch.object(source_https,"windows_root_context") as roots,patch("urllib.request.urlopen",side_effect=error(code)) as req:
     with self.assertRaises(urllib.error.URLError):s.open("https://example.org",30)
     eligible=platform=="win32" and code==10 and not file and not dir_ and not cached
     self.assertEqual(req.call_count,2 if eligible else 1);self.assertEqual(roots.call_count,int(eligible));self.assertIs(s.context,previous)
     self.assertIs(req.call_args_list[0].kwargs["context"],previous)
     if eligible:self.assertIs(req.call_args_list[1].kwargs["context"],roots.return_value)
 def test_P12_success_cache_is_instance_local_and_verified(self):
  cert=ssl.create_default_context().get_ca_certs(binary_form=True)[0]
  for seed in range(16):
   entries=[(b"ignore","pkcs_7_asn",True),(b"client-only","x509_asn",{ssl.Purpose.CLIENT_AUTH.oid}),(cert,"x509_asn",True if seed%2 else {ssl.Purpose.SERVER_AUTH.oid})];random.Random(seed).shuffle(entries)
   with patch("ssl.enum_certificates",create=True,return_value=entries):
    ctx=source_https.windows_root_context();self.assertTrue(ctx.check_hostname);self.assertEqual(ctx.verify_mode,ssl.CERT_REQUIRED);self.assertEqual(ctx.get_ca_certs(binary_form=True),[cert])
   with patch.object(source_https.sys,"platform","win32"),patch.dict(os.environ,SSL_CERT_FILE="",SSL_CERT_DIR=""),patch.object(source_https,"windows_root_context",return_value=ctx) as roots,patch("urllib.request.urlopen",side_effect=[error(10),"a","b","c"]) as req:
    x=source_https.SourceHTTPS();self.assertEqual(x.open("https://example.org",10),"a");self.assertEqual(x.open("https://example.org",10),"b");self.assertEqual(source_https.SourceHTTPS().open("https://example.org",10),"c");roots.assert_called_once();self.assertEqual([c.kwargs["context"] for c in req.call_args_list],[None,ctx,ctx,None])
 def test_P13_tls_error_never_unverified_retry(self):
  for code,wrap in itertools.product((10,18,20,62,None),(False,True)):
   e=error(code);h=Mock();h.open.side_effect=e if wrap else e.reason
   with self.assertRaisesRegex(RuntimeError,"TLS verification failed"):brown_download.open_verified("request",20,https=h)
   self.assertEqual(h.open.call_count,1)
class OfflineProperties(unittest.TestCase):
 def test_P14_native_pin_metadata_and_byte_mutations(self):
  with tempfile.TemporaryDirectory() as td:
   root=pathlib.Path(td);p=root/"file.h5"
   for seed in range(32):
    r=random.Random(seed);n=r.randint(1,500);raw=r.randbytes(n);entry=dict(name="data/file.h5",compressed=n+20,uncompressed=n,crc32="deadbeef",header_offset=seed);ref=dict(entry,sha256=hashlib.sha256(raw).hexdigest());(root/"member_manifest.json").write_text(json.dumps({"entries":[ref]}))
    with self.subTest(seed=seed),patch.object(brown_download,"ROOT",root),patch("urllib.request.urlopen") as http:
     p.write_bytes(raw);rows,b,c=rangezip.offline_members(root,[entry]);self.assertEqual((rows[0]["sha256"],b,c),(ref["sha256"],0,0))
     for k,v in dict(compressed=n+21,uncompressed=n+1,crc32="bad",header_offset=seed+1,name="data/unknown.h5").items():
      with self.assertRaises((ValueError,FileNotFoundError)):rangezip.offline_members(root,[dict(entry,**{k:v})])
     bad=bytearray(raw);bad[r.randrange(n)]^=1
     for x in (bad,raw[:-1],raw+b"x"):
      p.write_bytes(x)
      with self.assertRaises(ValueError):rangezip.offline_members(root,[entry])
     http.assert_not_called()
 def test_P15_pose_offline_mutations(self):
  with tempfile.TemporaryDirectory() as td:
   p=pathlib.Path(td);f=p/"tuwien_poses.zip"
   for seed in range(12):
    r=random.Random(seed);raw=r.randbytes(89431);(p/"source_evidence.json").write_text(json.dumps({"poses_archive":{"archive_sha256":hashlib.sha256(raw).hexdigest()}}))
    with patch.object(brown_download,"ROOT",p),patch("urllib.request.urlopen") as req:
     f.write_bytes(raw);acquire_pose.main(p,offline=True);bad=bytearray(raw);bad[r.randrange(len(bad))]^=1
     for x in (bad,raw[:-1],raw+b"x"):
      f.write_bytes(x)
      with self.assertRaises(ValueError):acquire_pose.main(p,offline=True)
     req.assert_not_called()
 def test_P16_incomplete_acquisition_preserves_manifest(self):
  with tempfile.TemporaryDirectory() as td:
   p=pathlib.Path(td);manifest=p/"member_manifest.json";before=b'{"existing":"verified"}';manifest.write_bytes(before);r=random.Random(19)
   for n in range(1,9):
    entries=[dict(name=f"data/file{i}.h5",compressed=10,uncompressed=3,crc32="0",header_offset=i) for i in range(n)];sel=p/"sel.json";sel.write_text(json.dumps(entries));i=r.randrange(n)
    with patch("sys.argv",["rangezip.py",str(p),"--select",str(sel)]),patch("zipfile.ZipFile") as z:
     z.return_value.__enter__.return_value.open.side_effect=[OSError("connection") if k==i else io.BytesIO(b"abc") for k in range(n)]
     with self.assertRaises(SystemExit) as e:runpy.run_path(rangezip.__file__,run_name="__main__")
     self.assertTrue(e.exception.code);self.assertEqual(manifest.read_bytes(),before)
class RangeResponseProperties(unittest.TestCase):
 def test_P37_range_rejects_nonpartial_wrong_offset_and_length(self):
  for seed in range(48):
   r=random.Random(seed);size=r.randrange(20,200);offset=r.randrange(size-5);n=r.randrange(1,min(15,size-offset)+1);b=r.randbytes(n)
   class Response(io.BytesIO):pass
   for mode in ("valid","full","wrong_offset","wrong_total","short","long"):
    x=rangezip.RangeFile(size=size,cap=2*n);x.seek(offset);resp=Response(b[:-1] if mode=="short" else b+b"x" if mode=="long" else b);resp.status=200 if mode=="full" else 206;resp.headers={"Content-Range":f"bytes {offset+int(mode=='wrong_offset')}-{offset+n-1}/{size+int(mode=='wrong_total')}"}
    with patch.object(x.https,"open",return_value=resp):
     if mode=="valid":self.assertEqual(x.read(n),b);self.assertEqual((x.pos,x.received,x.requests),(offset+n,n,1))
     else:
      with self.assertRaises(ValueError):x.read(n)
      self.assertEqual(x.pos,offset)
      consumed={"short":n-1,"long":n+1}.get(mode,0)
      self.assertEqual((x.received,x.requests),(consumed,1))
      self.assertLessEqual(x.received,x.cap)
