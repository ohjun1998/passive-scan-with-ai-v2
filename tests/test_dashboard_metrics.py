"""Check precomputed and historical dashboard metrics with the same saved report."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

from report_codec import dashboard_blocks, overview_details


def run_fixture():
    return {
        "urls": [["/a", "test", "204", "", "Wayback, Browser", ""], ["/b", "test", "404", "", "Wayback", ""],
                 ["/c", "test", "NotProbed", "", "-", ""]],
        "assets": [["test"]], "reviews": [["/a", "unreviewed"]], "groups": [], "changes": [], "suggestions": {},
        "scripts": ["/a.js", "/a.js"], "secrets": [], "riskSourceIndex": 0,
        "riskGroups": [{"evidence": "규칙으로 분류한 기록"}, {"evidence": "검사 제외 규칙 일치 · 파일"}],
        "featureDiscovery": {"pages": [{"features": [{"kind": "form"}, {"kind": "link"}]}]},
        "featureWalk": {"features": [{"rows": [{"state": "response", "status": 204}, {"state": "blocked"}]}]},
        "responseStatusCounts": {"204": 1}, "urlCoverage": {"counts": {"excluded": 0}},
        "screenshotProgress": {"schema": 1, "expectedGroups": 2,
                               "groups": [{"assigned": 4, "captured": 3, "database_status": "available"}]},
        "reportQualityReview": {"state": "partial", "scope": {"completedUrls": 2}},
    }


class DashboardMetricsTests(unittest.TestCase):
    def test_optional_sections_and_explicit_empty_observations(self):
        self.assertEqual(overview_details({"urls": []}), {"sourceTypes": 0})
        run = {"urls": [], "riskGroups": [], "riskSourceIndex": 0, "scripts": [], "secrets": [],
               "featureDiscovery": {"pages": []}, "featureWalk": {"features": []}}
        self.assertEqual(overview_details(run), {"sourceTypes": 0, "rules": 0, "scripts": 0, "secrets": 0,
                                                 "packets": 0, "features": 0, "featurePages": 0})

    @unittest.skipUnless(shutil.which("node"), "Node.js required for viewer checks")
    def test_manifest_and_legacy_metrics_match_without_opening_packets_or_images(self):
        sample = run_fixture()
        sample["images"] = ["fixture.webp", "fixture.webp", "folder/entry.jpg", "other.GIF", "screen.JPG"]
        sample["imageAssets"] = {}
        blocks = dict(re.findall(r'<script type="application/json" id="([^"]+)">(.*?)</script>',
                                 dashboard_blocks([sample]), re.S))
        html = (Path(__file__).parents[1] / "dashboard.html").read_text()
        helpers = (html[html.index("function readReportRuns("):html.index("const reports = readReportRuns();")] +
                   html[html.index("function storedOverviewDetails("):html.index("function focusCount(")])
        script = """
const fs=require('node:fs'), texts=JSON.parse(fs.readFileSync(0,'utf8'));
const reads=[];
const document={getElementById(id){reads.push(id); return {textContent:texts[id]};}};
""" + helpers + """
const current=dashboardMetrics(readReportRuns()[0]), newRead=reads.slice();reads.length=0;
const data=JSON.parse(texts['report-data']);delete data.runs[0].summary.dashboardDetails;
texts['report-data']=JSON.stringify(data);
const run=readReportRuns()[0], old=dashboardMetrics(run), first=reads.length;
dashboardMetrics(run);
const recovered=dashboardMetrics({...run.overviewStats,reportStage:'recovered'});
console.log(JSON.stringify({current,old,newRead,reads,first,recovered:recovered.screenshotState}));
"""
        proc = subprocess.run(["node", "-e", script], input=json.dumps(blocks), text=True, capture_output=True, check=True)
        result = json.loads(proc.stdout)
        self.assertEqual(result["current"], result["old"])
        for key, value in {"httpClasses": [0, 1, 0, 1, 0], "rules": 1, "sourceTypes": 2, "secrets": 0, "scripts": 1,
                           "unreviewed": 1, "features": 2, "featurePages": 1, "packets": 1, "aiReviewed": 2,
                           "screenshots": 3, "screenshotState": "partial", "imageFiles": 2}.items():
            self.assertEqual(result["old"][key], value, key)
        self.assertEqual(result["newRead"], ["report-data"])
        self.assertEqual(len(result["reads"]), result["first"])
        self.assertIn("report-part-0-images", result["reads"])
        for name in ["featureWalk", "imageAssets", "items", "reviews"]:
            self.assertNotIn("report-part-0-" + name, result["reads"])
        self.assertEqual(result["recovered"], "recovered")
