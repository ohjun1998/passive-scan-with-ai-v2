"""Optional UI regression test with a synthetic, inert 200,000-row attachment."""
from pathlib import Path
import json
import os
import sys
import tempfile
import threading
import time
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from report_center import __main__ as center


def fixture(path):
    runs = []
    for i, recorded in enumerate((180000, 171000)):
        runs.append({"head": {
            "generated": f"2026-10-0{3-i}T02:00:00Z", "runId": 42-i,
            "executionOptions": {"mode": "full"}, "scope": ["example-group"],
            "urlCollection": {"inputRows": 200000, "uniqueUrls": 190000, "mergedRows": 10000},
            "urlCoverage": {"total": 190000, "counts": {"response": recorded}},
        }})
    with path.open("w", encoding="utf-8") as out:
        out.write('<html><body><script>window.__shouldNotRun=true</script>')
        out.write('<script type="application/json" id="report-data">')
        json.dump({"schema": 2, "runs": runs}, out)
        out.write('</script><pre>')
        out.write(("unused example row " + "." * 200 + "\n") * 200000)
        out.write("</pre></body></html>")


def run(browser, address, folder, model):
    errors = []
    page = browser.new_page(viewport={"width": 1380, "height": 930})
    page.set_default_timeout(5000)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(address)
    button = lambda action: page.locator(f'[data-do="{action}"]').first
    nav = lambda route: page.locator(f'#nav [data-v="{route}"]').click()
    html = folder / "input.html"
    fixture(html)
    button("demo").click()
    expect(page.locator(".donut")).to_contain_text("96.8%")
    button("exit").click()
    expect(button("demo")).to_be_visible()
    start = time.perf_counter()
    page.locator("#files").set_input_files(html)
    page.locator(".kpi").first.wait_for()
    page.evaluate("() => new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(true))))")
    print(f"Summary import to visible cards: {time.perf_counter()-start:.3f}s, {html.stat().st_size} bytes")
    expect(page.locator(".cards")).to_contain_text("200,000")
    expect(page.locator(".quality")).to_contain_text("94.74%")
    assert not page.evaluate("window.__shouldNotRun")
    assert page.evaluate("async () => (await Shelf.load()).length") == 2
    nav("chart")
    expect(page.locator("table").first).to_contain_text("4.74%p 증가")
    button("switch").click()
    expect(page.locator("table").first).to_contain_text("4.74%p 감소")
    nav("chat")
    button("ask").click()
    expect(page.locator("#messages")).to_contain_text("190,000")
    model.assert_not_called()
    nav("settings")
    page.locator('[data-pref="ai"]').check()
    nav("chat")
    button("ai").click()
    expect(page.locator("#messages")).to_contain_text("모의 응답")
    button("ai").click()
    expect(page.locator("#messages")).to_contain_text("저장된 답변")
    model.assert_called_once()
    nav("box")
    button("edit").click()
    page.locator('[name=note]').fill('검토 메모')
    page.locator('[name=tags]').fill("품질, 월간")
    page.locator('[name=folder]').fill("기록")
    page.locator('#edit-form button[type=submit]').click()
    expect(page.locator("#rows")).to_contain_text("#품질")
    page.reload()
    page.locator("#query").fill("검토 메모")
    expect(page.locator("#rows tbody tr")).to_have_count(1)
    button("star").click()
    expect(page.locator(".marked")).to_have_count(1)
    with page.expect_download() as dl:
        button("backup").click()
    saved = folder / "backup.json"
    dl.value.save_as(saved)
    assert len(json.loads(saved.read_text(encoding="utf-8"))["reports"]) == 2
    button("trash").click()
    page.locator('[data-v="trash"][data-do=cat]').click()
    button("trash").click()
    expect(page.locator("#rows tbody tr")).to_have_count(0)
    page.locator("#files").set_input_files(saved)
    expect(page.locator(".kpi").first).to_be_visible()
    assert page.evaluate("async () => (await Shelf.load()).length") == 2
    page.set_viewport_size({"width": 390, "height": 860})
    for key in ["home", "chart", "box", "chat", "settings"]:
        nav(key)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), key
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with center.Center(0) as srv, tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
        worker = threading.Thread(target=srv.serve_forever, daemon=True)
        worker.start()
        try:
            browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH") or None)
            with patch.object(center.narration, "explain", return_value=iter([{"text": "모의 응답"}])) as model:
                run(browser, srv.origin, Path(directory), model)
            browser.close()
            print("Browser checks passed.")
        finally:
            srv.shutdown()
