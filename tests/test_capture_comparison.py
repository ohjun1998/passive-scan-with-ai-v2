"""Exercise the offline capture aggregates from saved files through the HTML report."""
import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from report_dashboard import TEMPLATE, generate_dashboard, read_dashboard, write_dashboard
from report_screenshots import read_capture_progress, recorded_capture_progress
from test_dashboard import sample_workbook


OPTIONS = {"mode": "full", "screenshots": True, "featurePacketClassification": False, "externalVerification": False}


def group(number="00", **overrides):
    return dict({"schema": 1, "group": number, "assigned": 10, "captured": 5, "failed": 2,
                 "unconfirmed": 1, "unrecorded": 2, "retried": 0, "elapsed_seconds": 65,
                 "batch_status": "timed_out", "database_status": "available"}, **overrides)


def render_capture_script(script, snapshot):
    template = TEMPLATE.read_text(encoding="utf-8")
    functions = "function captureNumber(" + template.split("function captureNumber(", 1)[1].split("function gallery()", 1)[0]
    setup = """
const escape=String;
const dateLabel=run=>run.generated;
const reconTable=(headers,rows)=>JSON.stringify(rows);
const run=JSON.parse(process.argv[1]), prior={...run,generated:'2026-12-01T13:00:00Z'};
"""
    result = subprocess.run(["node", "-e", setup + functions + script, json.dumps(snapshot)],
                            capture_output=True, check=True, text=True)
    return json.loads(result.stdout)


class CaptureComparisonTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.progress = self.root / "results"
        self.progress.mkdir()

    def save(self, number, **values):
        (self.progress / f"screenshot_progress_{number}.json").write_text(json.dumps(group(number, **values)))

    def test_invalid_unknown_and_ambiguous_groups_do_not_become_zero_or_leak_extra_data(self):
        self.save("00", secret="RAW-FIELD")
        self.save("01", captured=20)
        self.save("02", captured=True)
        self.save("03", schema=True)
        self.save("04", database_status="unknown")
        (self.progress / "screenshot_progress_05.json").symlink_to(self.progress / "screenshot_progress_00.json")
        (self.progress / "screenshot_progress_06.json").write_text('{' + ' ' * 4200)
        self.save("07", assigned=0, captured=0, failed=0, unconfirmed=0, unrecorded=0,
                  elapsed_seconds=0, batch_status="empty", database_status="missing")
        counts = read_capture_progress(self.progress)
        self.assertEqual([g["group"] for g in counts["groups"]], ["00", "07"])
        self.assertNotIn("RAW-FIELD", json.dumps(counts))
        self.assertEqual(counts["expectedGroups"], 20)
        counts["groups"].append(counts["groups"][0])
        self.assertEqual([g["group"] for g in recorded_capture_progress(counts)["groups"]], ["07"])

    def test_generate_reissue_and_preliminary_share_the_real_html_entry_point(self):
        self.save("01")
        wb = sample_workbook()
        self.addCleanup(wb.close)
        output = self.root / "example.html"
        with patch.dict("os.environ", {"REPORT_SCREENSHOT_PHASE": "", "REPORT_SCREENSHOT_PROGRESS_DIR": str(self.progress)}):
            generate_dashboard(wb, output, ["docs.example"], [], self.root / "previous", execution_options=OPTIONS)
        run = read_dashboard(output)[0]
        self.assertEqual(run["screenshotProgress"]["groups"][0]["captured"], 5)
        write_dashboard(output, [run])
        self.assertEqual(read_dashboard(output)[0]["screenshotProgress"], run["screenshotProgress"])
        with patch.dict("os.environ", {"REPORT_SCREENSHOT_PHASE": "collecting"}):
            generate_dashboard(wb, output, ["docs.example"], [], self.root / "previous", execution_options=OPTIONS)
        early = read_dashboard(output)[0]
        self.assertEqual(early["reportStage"], "preliminary")
        self.assertNotIn("screenshotProgress", early)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for viewer behavior checks")
    def test_coverage_status_and_comparison_require_source_and_equivalent_earlier_run(self):
        self.save("00")
        self.save("01", captured=0, failed=0, unconfirmed=0, unrecorded=10, database_status="missing")
        snap = {"scope": ["docs.example"], "generated": "2026-12-03T13:00:00Z", "executionOptions": OPTIONS,
                "screenshotProgress": read_capture_progress(self.progress)}
        script = """
const changed={...prior,executionOptions:{...prior.executionOptions,externalVerification:true}};
const absent={...prior,screenshotProgress:undefined};
console.log(JSON.stringify([
  captureStatusPanel(run,prior),captureStatusPanel(run,changed),captureStatusPanel(run,absent),
  captureStatusPanel({...run,reportStage:'preliminary'}),captureStatusPanel({...run,executionOptions:{mode:'full',screenshots:false}}),
  captureStatusPanel({...run,screenshotProgress:undefined}),captureStatusPanel(run,{...prior,scope:['other.example']}),
  captureStatusPanel(run,{...prior,generated:run.generated}),
  captureMetrics([{assigned:0,captured:0,failed:0,unconfirmed:0,unrecorded:0,retried:0,elapsed_seconds:0,database_status:'missing'}],1)
]));
"""
        actual = render_capture_script(script, snap)
        self.assertIn('["00 · 이번","시간 제한 도달","10","5","2","1","2","0","0","1분 5초","50%"]', actual[0])
        self.assertIn('["01 · 이번","시간 제한 도달 · DB 없음","10","미기록"', actual[0])
        self.assertIn('["02 · 이번","집계 미기록","미기록"', actual[0])
        self.assertIn("00 · 이전", actual[0])
        self.assertIn("실행 옵션이 다릅니다", actual[1])
        self.assertNotIn("00 · 이전", actual[1])
        self.assertIn('["이전 실행","미기록"', actual[2])
        self.assertIn("집계 중", actual[3])
        self.assertIn("꺼져", actual[4])
        self.assertIn("집계 미기록", actual[5])
        self.assertIn("범위가 다릅니다", actual[6])
        self.assertIn("시간 순서를 확인할 수 없습니다", actual[7])
        self.assertEqual(actual[8], ["0", "0", "0", "0", "0", "0", "0", "0초", "해당 없음"])

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for viewer behavior checks")
    def test_partial_observations_preserve_evidence_and_distinguish_missing_database_rows(self):
        # All 20 group summaries are present, but two have no readable final database.
        groups = []
        for i in range(18):
            captured = 574 + (i < 2)
            failed = 1 + (i < 12)
            groups.append(group(f"{i:02d}", assigned=captured + failed + 320, captured=captured,
                                failed=failed, unconfirmed=0, unrecorded=320))
        unknown = dict(captured=0, failed=0, unconfirmed=0)
        groups += [group("18", assigned=896, unrecorded=896, database_status="unavailable", **unknown),
                   group("19", assigned=895, unrecorded=895, database_status="missing", **unknown)]
        last = dict(observed_at="2026-12-12T00:00:00Z", captured=275, failed=5, unconfirmed=0, unrecorded=616)
        groups[18]["last_observation"] = last
        snap = {"scope": ["docs.example"], "executionOptions": OPTIONS,
                "screenshotProgress": {"schema": 1, "expectedGroups": 20, "groups": groups}}
        mixed, complete, no_db, missing_group, panel = render_capture_script("""
const groups=run.screenshotProgress.groups;
console.log(JSON.stringify([captureMetrics(groups,20),captureMetrics(groups.slice(0,18),18),
  captureMetrics(groups.slice(-2),2),captureMetrics(groups.slice(0,19),20),captureStatusPanel(run)]));
""", snap)
        self.assertEqual(mixed, ["17,915", "10,334", "30", "0", "5,760", "1,791", "0", "1분 5초", "57.68% 이상"])
        self.assertEqual(complete[:6], ["16,124", "10,334", "30", "0", "5,760", "0"])
        self.assertEqual(complete[-1], "64.09%")
        self.assertEqual(no_db[:6], ["1,791", "미기록", "미기록", "미기록", "미기록", "1,791"])
        self.assertEqual(no_db[-1], "미기록")
        self.assertIn("기록된 작업 기준", missing_group[-1])
        self.assertIn('["18 · 이번","2026-12-12T00:00:00Z","275","5","0","616"]', panel)
