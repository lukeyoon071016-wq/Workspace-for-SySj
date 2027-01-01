"""Local Chromium end-to-end checks. Requires playwright + Chromium."""
import argparse,contextlib,io,json,os,pathlib,socket,subprocess,sys,tempfile,time,urllib.request,zipfile
from playwright.sync_api import sync_playwright,expect
import pyarrow.parquet as pq
HERE=pathlib.Path(__file__).parent
@contextlib.contextmanager
def serve(store,demo=False):
 with socket.socket() as s:s.bind(("127.0.0.1",0));port=s.getsockname()[1]
 args=[sys.executable,str(HERE/"cli.py"),"--store",str(store),"serve","--port",str(port)]+(["--demo"] if demo else [])
 p=subprocess.Popen(args,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);url=f"http://127.0.0.1:{port}"
 try:
  for _ in range(100):
   try:
    with urllib.request.urlopen(url+"/favicon.ico",timeout=2):break
   except Exception:time.sleep(.1)
  else:raise RuntimeError("server failed")
  yield url
 finally:p.terminate();p.wait(timeout=10)
def download(page):
 with page.expect_download() as d:page.locator("#do-export").click()
 with zipfile.ZipFile(d.value.path()) as z:
  m=json.loads(z.read("manifest.json"));t=pq.read_table(io.BytesIO(z.read("data.parquet")));assert t.num_rows==m["rows"];return m
def check_page(page,url,errors):
 page.on("pageerror",lambda e:errors.append(str(e)))
 page.on("console",lambda m:errors.append(m.text) if m.type=="error" else None)
 page.goto(url);expect(page.locator("#detail-content")).to_be_visible(timeout=20000);expect(page.locator("#chart-caption")).to_have_attribute("data-channel",__import__("re").compile(".+"))
def check_supervision_denied(page,url):
 # Playwright is_disabled() can report false for a disabled <option>; read the DOM and the server decision.
 expect(page.locator("#export-dialog")).to_be_visible()
 assert page.locator("#export-mode option[value=command_supervision]").evaluate("o=>o.disabled&&o.matches(':disabled')")
 ids=page.evaluate("STATE.exportIds");assert len(ids)==1,ids
 r=page.request.post(url+"/api/export",data={"ids":ids,"mode":"command_supervision","feature":"arm_joint_position","target":"command_joint_position"})
 assert r.status==400 and "supervision denied" in r.json()["error"],(r.status,r.text())
def main(args):
 errors=[]
 args.out.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory() as tmp,sync_playwright() as pw:
  b=pw.chromium.launch(executable_path=args.chromium or None,headless=True)
  with serve(pathlib.Path(tmp)/"한글 경로",True) as url:
   p=b.new_page(viewport={"width":1440,"height":1040},accept_downloads=True);check_page(p,url,errors);expect(p.locator("#metric-records")).to_have_text("5")
   p.locator("#robot-filter").select_option("omx");expect(p.locator("#record-count")).to_have_text("1개 기록");p.locator(".record-main").click();expect(p.locator("#detail-device")).to_contain_text("OpenManipulator-X")
   p.locator("#channel").select_option("reserved_gripper_force");expect(p.locator("#chart-caption")).to_have_attribute("data-channel","reserved_gripper_force");expect(p.locator("#chart-caption")).to_have_attribute("data-masked","90")
   p.locator("#channel").select_option("arm_joint_position");expect(p.locator("#chart-caption")).to_have_attribute("data-channel","arm_joint_position")
   p.screenshot(path=str(args.out/"ui-desktop.png"),full_page=True)
   p.locator("#export-single").click();expect(p.locator("#export-dialog")).to_be_visible();check_supervision_denied(p,url);m=download(p);assert m["mode"]=="experience" and m["masked_scalar_cells"]>0
   p.locator("#import-button").click();p.locator("#import-file").set_input_files(str(args.raw/"omx_pick_place_300_train_003.csv"));p.locator("#do-import").click();expect(p.locator("#metric-records")).to_have_text("6",timeout=20000);expect(p.locator("#detail-integrity")).to_contain_text("사용자 선언 / 열람 전용");p.locator("#export-single").click();check_supervision_denied(p,url);p.locator("#export-dialog button[value=cancel]").click()
   mob=b.new_page(viewport={"width":390,"height":844},is_mobile=True,device_scale_factor=1);check_page(mob,url,errors);assert mob.evaluate("document.documentElement.scrollWidth <= window.innerWidth");mob.screenshot(path=str(args.out/"ui-mobile.png"),full_page=True);mob.close();p.close()
  with serve(args.actual) as url:
   p=b.new_page(viewport={"width":1440,"height":1040},accept_downloads=True);check_page(p,url,errors);expect(p.locator("#metric-records")).to_have_text(args.count);expect(p.locator("#metric-verified")).to_have_text(args.count)
   p.locator("#robot-filter").select_option("omx");expect(p.locator("#record-count")).to_have_text("63개 기록");p.locator("#search").fill("omx_pick_place_300_train_003");expect(p.locator("#record-count")).to_have_text("1개 기록");p.locator(".record-main").click();expect(p.locator("#detail-name")).to_have_text("omx_pick_place_300_train_003");expect(p.locator("#detail-integrity")).to_contain_text("재변환 검증");expect(p.locator("#chart-caption")).to_have_attribute("data-channel","arm_joint_position");p.screenshot(path=str(args.out/"ui-actual.png"),full_page=True)
   p.locator("#select-group").click();expect(p.locator("#selected-count")).to_have_text("1개 선택")
   p.locator("#chart-end").fill("300");p.locator("#chart-apply").click()
   expect(p.locator("#chart-caption")).to_contain_text("300행")
   p.locator("#search").fill("__not_an_episode__");expect(p.locator("#record-count")).to_have_text("0개 기록");expect(p.locator("#detail-content")).to_be_hidden();expect(p.locator("#export-selected")).to_be_disabled()
   p.locator("#search").fill("omx_pick_place_300_train_003");expect(p.locator("#record-count")).to_have_text("1개 기록");expect(p.locator("#detail-name")).to_have_text("omx_pick_place_300_train_003")
   p.locator("#export-single").click();expect(p.locator("#export-dialog")).to_be_visible();p.locator("#export-mode").select_option("command_supervision");p.locator("#export-feature").select_option("arm_joint_position");p.locator("#export-target").select_option("command_joint_position");m=download(p);assert m["mode"]=="command_supervision" and m["rows"]>0
   assert m["rows"]==751 and m["rows_per_split"]=={"train":751}
   print("UI download rows",m["rows"]);p.close()
  b.close()
 assert not errors,errors
 print("PASS: demo, filters, masked chart, download, real CSV import, actual supervision, mobile, JS/console errors=0")
if __name__=="__main__":
 a=argparse.ArgumentParser();a.add_argument("--actual",type=pathlib.Path,required=True);a.add_argument("--raw",type=pathlib.Path,required=True);a.add_argument("--out",type=pathlib.Path,default=pathlib.Path("."));a.add_argument("--chromium");a.add_argument("--count",default="1,441");main(a.parse_args())
