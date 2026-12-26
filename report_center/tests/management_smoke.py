"""Optional management UI test with synthetic records and isolated browser profiles.

Run: python -B report_center/tests/management_smoke.py
Set CHROMIUM_PATH to use an existing Chromium installation.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from report_center import __main__ as center


def tab(page, name):
    page.locator(f'[data-do="mg-tab"][data-v="{name}"]').click()


def start(context, address, errors):
    page = context.new_page()
    page.set_default_timeout(5000)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/*", lambda route: route.continue_()
               if route.request.url == address + "/" else route.abort())
    page.goto(address)
    page.locator('#nav [data-v="manage"]').click()
    tab(page, "ticket")
    return page


def rows(page):
    return page.evaluate("async () => await CaseStore.load()")


def create_records(context, address, errors, backup):
    page = start(context, address, errors)
    assert not rows(page)
    page.locator('[data-do="mg-new"][data-v="ticket"]').click()
    entry = page.locator("#mg-entry")
    submit = entry.locator('button[type="submit"]')
    entry.locator('[name="title"]').fill("보관 규정 변경")
    entry.locator('[name="ref"]').fill("TEST-01")
    entry.locator('[name="owner"]').fill("문서팀")
    entry.locator('[name="patch"]').fill("초안 작성")
    today = entry.locator('[name="opened"]').input_value()
    submit.click()
    expect(entry).to_be_hidden()
    expect(page.locator("#mg-rows tbody tr")).to_have_count(1)

    # Both tabs now have the same revision. The second must not overwrite the first.
    stale = start(context, address, errors)
    edit = '#mg-rows [data-do="mg-edit"]'
    stale.locator(edit).click()
    stale.locator('#mg-entry [name="owner"]').fill("이전 탭의 담당자")
    page.locator(edit).click()
    entry.locator('[name="status"]').select_option("closed")
    entry.locator('[name="closedOn"]').fill(today)
    entry.locator('[name="patch"]').fill("개정 문서 승인")
    submit.click()
    expect(entry).to_be_visible()
    assert entry.locator('[name="evidence"]').evaluate("el => el.validity.valueMissing")
    assert rows(page)[0]["data"]["status"] == "open"
    entry.locator('[name="evidence"]').fill("결재 기록 A")
    submit.click()
    expect(entry).to_be_hidden()
    expect(page.locator("#mg-rows tbody")).to_contain_text("완료")

    stale.locator('#mg-entry button[type="submit"]').click()
    expect(stale.locator("#formerror")).to_contain_text("다른 창")
    expect(stale.locator("#mg-entry")).to_be_visible()
    stale.close()
    page.locator(edit).click()
    expect(entry.locator('[name="owner"]')).to_have_value("문서팀")
    entry.locator(".mg-history > summary").click()
    expect(entry.locator(".mg-revision")).to_have_count(2)
    latest = entry.locator(".mg-revision").first
    latest.locator("summary").click()
    for value in ("접수", "완료", "초안 작성", "개정 문서 승인", "결재 기록 A"):
        expect(latest.locator("dl")).to_contain_text(value)
    entry.locator('[data-do="close"]').click()

    tab(page, "control")
    page.locator('[data-do="mg-new"][data-v="control"]').click()
    entry.locator('[name="title"]').fill("개정안 보관")
    entry.locator('[name="framework"]').fill("예시 문서 관리 기준")
    entry.locator('[name="status"]').select_option("pass")
    entry.locator('[name="evidence"]').fill("보관 확인서 B")
    submit.click()
    expect(entry).to_be_hidden()
    expect(page.locator("#mg-rows tbody")).to_contain_text("충족")
    tab(page, "files")
    with page.expect_download() as download:
        page.locator('[data-do="mg-backup"]').click()
    download.value.save_as(backup)
    exported = json.loads(backup.read_text(encoding="utf-8"))
    assert sorted(row["kind"] for row in exported["rows"]) == ["control", "ticket"]
    return exported["rows"]


def check_restore(context, address, errors, backup, expected):
    page = start(context, address, errors)
    assert not rows(page)
    tab(page, "files")
    files = page.locator("#files")
    damaged = json.loads(backup.read_text(encoding="utf-8"))
    damaged["rows"][0]["archived"] = True
    files.set_input_files({"name": "damaged.json", "mimeType": "application/json",
                           "buffer": json.dumps(damaged).encode()})
    expect(page.locator("#modal")).to_contain_text("올바르지")
    assert not rows(page)
    page.keyboard.press("Escape")
    expect(page.locator("#modal")).to_be_hidden()
    files.set_input_files(backup)
    expect(page.locator("#toast")).to_contain_text("관리 기록 2건 복원")
    expect(page.locator("#modal")).to_be_hidden()
    restored = rows(page)
    assert len(restored) == 2
    for item in expected:
        saved = next(row for row in restored if row["kind"] == item["kind"])
        assert saved["data"] == item["data"] and saved["archived"] == item["archived"]

    # Restoring the same export leaves existing data and revision identifiers intact.
    files.set_input_files(backup)
    expect(page.locator("#toast")).to_contain_text("기존 2건 유지")
    expect(page.locator("#modal")).to_be_hidden()
    assert rows(page) == restored
    tab(page, "ticket")
    expect(page.locator("#mg-rows tbody tr")).to_have_count(1)
    expect(page.locator("#mg-rows tbody")).to_contain_text("완료")
    tab(page, "control")
    expect(page.locator("#mg-rows tbody tr")).to_have_count(1)
    expect(page.locator("#mg-rows tbody")).to_contain_text("개정안 보관")


def run(browser, address, folder):
    errors = []
    backup = folder / "synthetic-management.json"
    with browser.new_context() as source:
        expected = create_records(source, address, errors, backup)
    with browser.new_context() as destination:
        check_restore(destination, address, errors, backup, expected)
    assert not errors, errors


if __name__ == "__main__":
    with center.Center(0) as srv, tempfile.TemporaryDirectory() as directory, sync_playwright() as pw:
        worker = threading.Thread(target=srv.serve_forever, daemon=True)
        worker.start()
        try:
            with pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH") or None) as chromium:
                run(chromium, srv.origin, Path(directory))
            print("Management browser checks passed.")
        finally:
            srv.shutdown()
