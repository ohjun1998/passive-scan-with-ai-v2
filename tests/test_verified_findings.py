from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from local_run import import_report
from report_dashboard import (VERIFIED_FINDINGS_SHEET, VERIFIED_FINDING_COLUMNS, read_dashboard,
                              workbook_snapshot, write_dashboard)
from test_dashboard import sample_workbook


class VerifiedFindingTests(unittest.TestCase):
    def setUp(self):
        self.book = sample_workbook()
        self.addCleanup(self.book.close)
        self.sheet = self.book.create_sheet(VERIFIED_FINDINGS_SHEET)
        self.sheet.append(VERIFIED_FINDING_COLUMNS)
        self.url = "https://docs.example/guide"

    def test_only_explicit_consistent_scored_records_join_exact_urls(self):
        def add(identifier, score, state="확정", version="3.1", evidence="Analyst record", url=None):
            self.sheet.append([url or self.url, identifier, "Finding", state, version, score, evidence])

        add("valid", 6.2)
        add("valid", 6.2)
        add("zero", 0, version=4, state="confirmed")
        add("pending", 9.9, state="reported")
        add("out", 11)
        add("invalid", 7.561)
        add("bool", True)
        add("empty", 5, evidence="")
        add("version", 5, version="3.9")
        add("conflicting", 6)
        add("conflicting", 7)
        add("unlisted", 10, url=self.url + "/absent")
        run = workbook_snapshot(self.book, generated="")
        self.assertEqual([(f["id"], f["cvssScore"], f["cvssVersion"]) for f in run["verifiedFindings"]],
                         [("valid", 6.2, "3.1"), ("zero", 0, "4.0")])
        self.assertNotIn(VERIFIED_FINDINGS_SHEET, [s["title"] for s in run["extra"]])

    def test_saved_xlsx_to_html_keeps_evidence_bound_to_its_run_on_refresh(self):
        self.sheet.append([self.url, "A1", "Archived result", "확정", "4.0", 7.3, "Record #12"])
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            workbook = path / "passive_recon_report_20261130_2110.xlsx"
            self.book.save(workbook)
            current, = read_dashboard(import_report(workbook, path))
            del self.book[VERIFIED_FINDINGS_SHEET]
            legacy = workbook_snapshot(self.book, generated="another run")
            refreshed = path / "refreshed.html"
            write_dashboard(refreshed, [legacy, current])
            first, previous = read_dashboard(refreshed)
            self.assertNotIn("verifiedFindings", first)
            self.assertEqual(previous["verifiedFindings"], [{
                "url": self.url, "id": "A1", "title": "Archived result", "status": "confirmed",
                "cvssVersion": "4.0", "cvssScore": 7.3, "evidence": "Record #12",
            }])
