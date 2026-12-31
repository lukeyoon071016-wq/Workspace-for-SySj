"""Headless Chrome acceptance for the integrated lab; optional live subprocess."""
import argparse
import json
from pathlib import Path
import tempfile
import zipfile
from playwright.sync_api import sync_playwright, expect
from test_ui import serve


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
