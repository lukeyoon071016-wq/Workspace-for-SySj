"""Headless Chrome acceptance for the integrated lab; optional live subprocess."""
import argparse
import json
from pathlib import Path
import tempfile
import zipfile
from playwright.sync_api import sync_playwright, expect
from test_ui import serve


def study_view(p, out, width):
    """v0.7: negative verdict, reasons, trace from log to decision, ZIP opened again."""
    expect(p.locator("#align-values tr")).to_have_count(3, timeout=60000)
    for name in ("#h1-verdict", "#h2-verdict"):
        expect(p.locator(name)).to_have_text("미지지")
    expect(p.locator("#ep-lost")).to_contain_text("701")
    expect(p.locator("#totals tr")).to_have_count(7)
    expect(p.locator("#totals tr").last).to_contain_text("0초 이상")
    expect(p.locator("#conditions")).to_contain_text("미충족")
    expect(p.locator("#pair-why")).to_contain_text("너무 느림 12건")
    expect(p.locator("#levels")).to_contain_text("NOT_RUN")
    expect(p.locator("#study-costs")).to_contain_text("측정하지 않음")
    expect(p.locator("#stages button[aria-pressed=true]")).to_have_text("운반 · 변경")
    expect(p.locator("#stage-why")).to_contain_text("원래 경로가 기둥에 부딪힘")
    p.locator("#stages button").first.click()
    expect(p.locator("#stage-why")).to_contain_text("유지")
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    p.screenshot(path=str(out/f"study-{width}.png"), full_page=True)
    refused = p.locator("#trace-id option", has_text="불가").or_(p.locator("#trace-id option", has_text="부족")).or_(
        p.locator("#trace-id option", has_text="일부만")).first.get_attribute("value")
    p.select_option("#trace-id", refused)
    expect(p.locator("#trace-changed")).to_contain_text("새 경로를 만들지 않았습니다")
    p.locator("#trace-sample").press("Home")
    expect(p.locator("#trace-point")).to_contain_text("0 /")
    p.select_option("#study-seed", "708")
    expect(p.locator("#conditions")).to_contain_text("산출 안 함 (미확인 방법 있음)")
    p.select_option("#study-seed", "702")
    expect(p.locator("#conditions")).to_contain_text("산출 불가 (PH 0초)")
    p.select_option("#align-case", "clock|rpp.cm.s|refuse")
    expect(p.locator("#align-status")).to_contain_text("차단")
    with p.expect_download() as value:
        p.locator("#report").click()
    saved = out/f"study-{width}.zip"
    value.value.save_as(saved)
    p.set_input_files("#open-report", str(saved))
    expect(p.locator("#job")).to_contain_text("보고서를 열었습니다" if width == 1440 else "저장된 보고서", timeout=60000)
    expect(p.locator("#runs option:checked")).to_contain_text("가져온 보고서")
    expect(p.locator("#trace-log")).to_contain_text("SHA-256", timeout=30000)
    expect(p.locator("#h1-verdict")).to_have_text("미지지")
    expect(p.locator("#error")).to_be_hidden()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--chromium")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as tmp, serve(Path(tmp)/"작업대", True) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, executable_path=args.chromium)
        errors = []
        for width in (1440, 390):
            p = browser.new_page(viewport={"width":width, "height":960}, accept_downloads=True)
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            p.goto(url)
            expect(p.locator("#metric-records")).to_have_text("5")
            p.locator("#lab-link").click()
            study_view(p, args.out, width)
            p.select_option("#runs", "expanded")
            expect(p.locator("#study")).to_be_hidden()
            expect(p.locator("#mapping")).to_contain_text("ppp.mm.ms", timeout=20000)
            expect(p.locator("#savingB")).to_have_text("산출 불가")
            expect(p.locator("#arms tr")).to_have_count(5)
            expect(p.locator("#curve .selected")).to_have_count(5)
            expect(p.locator("#safety")).to_contain_text("낙하 7건")
            assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
            p.screenshot(path=str(args.out/f"lab-{width}.png"), full_page=True)
            p.select_option("#seed", "602")
            expect(p.locator("#arms tr").last.locator("td").nth(1)).to_have_text("0회")
            p.select_option("#example", "601-target-00")
            expect(p.locator("#mapping")).to_contain_text("rpp.cm")
            p.locator("#sample").press("Home")
            expect(p.locator("#point")).to_contain_text("0 /")
            with p.expect_download() as value:
                p.locator("#report").click()
            with zipfile.ZipFile(value.value.path()) as z:
                assert json.loads(z.read("manifest.json"))["scope"] == "SIMULATION_ONLY"
                assert len(z.read("curves.csv").splitlines()) == 301
            p.select_option("#runs", "reference")
            expect(p.locator("#arms tr")).to_have_count(3)
            expect(p.locator("#evidence")).to_contain_text("61-source-00")
            if args.live and width == 390:
                p.select_option("#profile", "legacy")
                p.locator("#start").click()
                expect(p.locator("#job")).to_contain_text("실험 진행 중")
                expect(p.locator("#job")).to_contain_text("실험 완료", timeout=300000)
                expect(p.locator("#example option")).to_have_count(96)
            expect(p.locator("#error")).to_be_hidden()
            p.close()
        browser.close()
        assert not errors, errors
    print("Chrome PASS: catalog, experiment, native/SI, curves, ZIP, desktop/mobile; live:", args.live)


if __name__ == "__main__":
    main()
