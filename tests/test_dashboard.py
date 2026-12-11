import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import Workbook

import local_review
import report_dashboard as dashboard


def sample_workbook():
    wb = Workbook()
    wb.active.title = local_review.CHANGES
    wb.active.append(["URL", "이전 상태", "현재 상태"])
    url = "https://docs.example/guide"
    wb.active.append([url, "404", "200"])
    queue = wb.create_sheet(local_review.REVIEWS)
    queue.append(["URL", "상태", "담당자", "메모"])
    queue.append([url, "investigating", "팀 A", "확인 </script><b>문자</b>"])
    sheet = wb.create_sheet("docs.example")
    sheet.append(["대시보드"])
    sheet.append(["No", "기능", "상태", "🎯 타겟 절대 경로 (URL)", "🔥 신규여부"])
    sheet.append([1, "문서", "200", url, "-", "-", "", "", "자료", "docs.js"])
    sheet.append([2, "문서", "NotProbed", url + "/new", "🆕 NEW"])
    return wb


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.wb = sample_workbook()
        self.addCleanup(self.wb.close)

    def make(self, destination, scope=("docs.example",)):
        output = self.root / destination / "passive_recon_report_20261130_2110.html"
        output.parent.mkdir(exist_ok=True)
        dashboard.generate_dashboard(self.wb, output, scope, [], self.root / "previous")
        return output

    def test_embedded_report_and_real_evidence(self):
        output = self.make("current")
        run = dashboard.read_dashboard(output)[0]
        self.assertNotIn("</script><b>문자", output.read_text())
        self.assertEqual(run["reviews"][0][-1], "확인 </script><b>문자</b>")
        self.assertEqual((len(run["urls"]), len(run["assets"]), len(run["changes"])), (2, 1, 1))
        self.assertEqual(run["scripts"], ["docs.js"])
        self.assertEqual(len(run["groups"]), 2)
        self.assertEqual(run["images"], [])
        self.assertNotIn("responseStatusCounts", run)
        self.assertEqual(run["urlCollection"], {"inputRows": 2, "uniqueUrls": 2, "mergedRows": 0})

    def test_duplicate_urls_keep_all_sources_and_last_observation(self):
        url = "https://docs.example/guide"
        sheet = self.wb["docs.example"]
        sheet.append([3, "문서", "404", url, "-", "-", "old", "old", "Wayback, 자료", "docs.js, guide.js"])
        sheet.append([4, "문서", "200", "", "-", "-", "", "", "ignored", "ignored.js"])
        repeated = self.wb.create_sheet("another URL worksheet")
        repeated.append(["대시보드"])
        repeated.append(["No", "기능", "상태", "🎯 타겟 절대 경로 (URL)", "🔥 신규여부"])
        repeated.append([1, "API", "503", url, "-", "-", "last-server", "last-tech",
                         "-, GAU, Wayback", "'-, guide.js, app.js"])
        summary = self.wb.create_sheet("summary")
        summary.append(["URL", "count"])
        summary.append([url, 100])

        run = dashboard.read_dashboard(self.make("current"))[0]
        row = next(row for row in run["urls"] if row[0] == url)
        self.assertEqual(row[2:4], ["503", "API"])
        self.assertEqual(row[6:8], ["last-server", "last-tech"])
        self.assertEqual(row[4], "자료, Wayback, GAU")
        self.assertEqual(row[8], "docs.js, guide.js, app.js")
        self.assertEqual(run["scripts"], ["app.js", "docs.js", "guide.js"])
        self.assertEqual(run["urlCollection"], {"inputRows": 4, "uniqueUrls": 2, "mergedRows": 2})
        self.assertEqual(run["urlCoverage"]["total"], 2)
        self.assertEqual(run["urlCoverage"]["counts"]["response"], 1)
        self.assertEqual(run["assets"][0][-1], 2)

    def test_duplicate_empty_evidence_keeps_original_source_links(self):
        self.wb["docs.example"].append([3, "문서", "404", "https://docs.example/guide", "-", "-",
                                       "", "", "-", "'-"])
        snapshot = dashboard.workbook_snapshot(self.wb, generated="")
        self.assertEqual(snapshot["urls"][0][2], "404")
        self.assertEqual(snapshot["urls"][0][4], "자료")
        self.assertEqual(snapshot["urls"][0][8], "docs.js")
        self.assertEqual(snapshot["scripts"], ["docs.js"])

    def test_legacy_feature_reports_count_only_actual_received_responses(self):
        output = self.make("current")
        base = dashboard.read_dashboard(output)[0]
        first = {"features": [{"rows": [{"state": "response", "status": 200},
                                         {"state": "blocked", "status": 403},
                                         {"state": "failed"},
                                         {"state": "response", "status": 0}]}]}
        second = {"features": [{"rows": [{"state": "response", "status": 200},
                                          {"state": "response", "status": 401}]}]}
        dashboard.write_dashboard(output, [dict(base, featureWalk=first),
                                           dict(base, featureWalks=[first, second])])
        single, multiple = dashboard.read_dashboard(output)
        self.assertEqual(single["responseStatusCounts"], {"200": 1})
        self.assertEqual(multiple["responseStatusCounts"], {"200": 2, "401": 1})

    def test_previous_run_scope_and_history_depth(self):
        self.make("previous")
        current = self.make("current")
        runs = dashboard.read_dashboard(current)
        self.assertEqual(len(runs), 2)
        self.assertNotIn("runs", runs[1])
        self.assertEqual(len(dashboard.read_dashboard(self.make("other", ("other.example",)))), 1)

    def test_empty_workbook_and_legacy_conversion(self):
        self.wb[local_review.CHANGES].delete_rows(2)
        self.wb.remove(self.wb["docs.example"])
        self.wb[local_review.REVIEWS].delete_rows(2)
        xlsx = self.root / "old.xlsx"
        self.wb.save(xlsx)
        with patch("sys.argv", ["report_dashboard.py", str(xlsx)]):
            dashboard.main()
        run = dashboard.read_dashboard(xlsx.with_suffix(".html"))[0]
        self.assertEqual((run["urls"], run["groups"], run["changes"]), ([], [], []))
        self.assertEqual(run["generated"], "")
        self.assertEqual(run["urlCollection"], {"inputRows": 0, "uniqueUrls": 0, "mergedRows": 0})

    def test_local_review_round_trip(self):
        output = self.make("current")
        original = output.read_bytes()
        with patch.object(local_review, "model_checks", return_value=["content"]) as model, patch.dict(
            "os.environ", {"XDG_CACHE_HOME": str(self.root / "cache")}
        ):
            local_review.main([str(output)])
            facts, _ = model.call_args.args
            self.assertEqual(set(facts), {"before", "after", "review"})
        reviewed = dashboard.read_dashboard(output.with_name(output.stem+"_review.html"))[0]
        self.assertEqual(reviewed["model_calls"], 1)
        self.assertEqual(reviewed["suggestions"]["https://docs.example/guide"], [local_review.CHECKS["content"]])
        self.assertEqual(output.read_bytes(), original)


@unittest.skipUnless(shutil.which("node"), "Node.js is required for viewer behavior checks")
class DashboardCoverageViewerTests(unittest.TestCase):
    def evaluate(self, expression):
        template = dashboard.TEMPLATE.read_text(encoding="utf-8")
        helpers = template.split("const coverageLabels=", 1)[1].split("function hostRows()", 1)[0]
        script = "const coverageLabels=" + helpers + "\nconsole.log(JSON.stringify(" + expression + "));"
        result = subprocess.run([shutil.which("node"), "-e", script], check=True, capture_output=True,
                                text=True, timeout=10)
        return json.loads(result.stdout)

    def test_collect_mode_distinguishes_intentional_omission_from_missing_results(self):
        actual = self.evaluate("""(() => {
          const snapshots=[{executionOptions:{mode:'collect'}},{requestLoad:{mode:'collect'}},
            {executionOptions:{mode:'full'},requestLoad:{mode:'collect'}},{}];
          return snapshots.map(snapshot=>({
            labels:['NotProbed','TransportError','ProbeError',''].map(status=>urlEvidence(status,snapshot)),
            keys:['NotProbed','TransportError','ProbeError',''].map(urlEvidenceKey),
            html:coverageCard({total:1,counts:{response:0,excluded:0,unlinked:1,transport:0,error:0,unknown:0}},snapshot)
          }));
        })()""")
        for result in actual[:2]:
            self.assertEqual(result["labels"][0], "요청 생략 · 공개 기록 수집")
            self.assertIn("NotProbed는 대상 URL에 HTTP 요청을 보내지 않은 기록", result["html"])
            self.assertIn("<b>공개 기록</b>", result["html"])
            self.assertNotIn("<small>응답 확인</small>", result["html"])
            self.assertNotIn("검사 작업 배정", result["html"])
        for result in actual[2:]:
            self.assertEqual(result["labels"][0], "URL과 일치하는 결과 미기록")
            self.assertIn("검사 작업 배정", result["html"])
            self.assertIn("<small>응답 확인</small>", result["html"])
            self.assertNotIn("요청 생략 · 공개 기록 수집", result["html"])
        for result in actual:
            self.assertEqual(result["keys"], ["unlinked", "transport", "error", "unknown"])
            self.assertEqual(result["labels"][1:], ["전송 오류 기록", "오류 표기 · 원인 미확인", "기타 · 사유 미확인"])

    def test_collection_counts_require_recorded_consistent_worksheet_totals(self):
        actual = self.evaluate("""[
          {urlCollection:{inputRows:4,uniqueUrls:2,mergedRows:2},urlCoverage:{total:2}},
          {urlCoverage:{total:2}},
          {urlCollection:{inputRows:4,uniqueUrls:2,mergedRows:3},urlCoverage:{total:2}},
          {urlCollection:{inputRows:4,uniqueUrls:2,mergedRows:2},urlCoverage:{total:3}}
        ].map(collectionSummary)""")
        self.assertIn("워크시트 URL 행 <b>4건</b>", actual[0])
        self.assertIn("고유 URL <b>2건</b>", actual[0])
        self.assertIn("중복 병합 <b>2건</b>", actual[0])
        self.assertEqual(actual[1:], ["", "", ""])
