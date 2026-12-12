"""Check the saved report's empty-state semantics for sensitive findings."""
import json
import shutil
import subprocess
import unittest

from report_dashboard import TEMPLATE


@unittest.skipUnless(shutil.which("node"), "Node.js is required to render the report")
class SecretRecordsViewTests(unittest.TestCase):
    def test_missing_empty_and_populated_records(self):
        template = TEMPLATE.read_text(encoding="utf-8")
        def section(start, end):
            return start + template.split(start, 1)[1].split(end, 1)[0]

        script = """
const escape=String, view='secrets', document={documentElement:{dataset:{}}};
const content={querySelectorAll:()=>[]};
const $=id=>id==='content'?content:{};
const clearGalleryObjectUrls=()=>{}, nav=()=>{}, dateLabel=()=>'', intro=()=>'';
const reportMenus=()=>[['secrets','민감정보']], candidateView=()=>false;
const makeTable=()=>({rows:run.secrets}), toolbar=()=>'<input id="search">';
let run, table, drawn;
function drawRows(){drawn=true;}
""" + section("function resultNote(", "function httpResult(") + section(
            "function emptySecretRecords(", "function setContents("
        ) + """
const snapshots=[{}, {secrets:[]}, {reportStage:'recovered',secrets:[]},
                 {reportStage:'preliminary',secrets:[]}, {secrets:[['saved record']]}];
console.log(JSON.stringify(snapshots.map(snapshot=>{
  run=snapshot; drawn=false; render(); return {html:content.innerHTML,drawn};
})));
"""
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        missing, empty, recovered, preliminary, populated = json.loads(result.stdout)
        self.assertIn("탐지 기록 미포함", missing["html"])
        self.assertNotIn("0건", missing["html"])
        self.assertIn("저장된 탐지 기록 0건", empty["html"])
        self.assertIn("복구본에 저장된 탐지 기록 0건", recovered["html"])
        self.assertIn("중간 보고서에 저장된 탐지 기록 0건", preliminary["html"])
        for record in (missing, empty, recovered, preliminary):
            self.assertFalse(record["drawn"])
            self.assertNotIn('id="search"', record["html"])
            self.assertIn('data-view="dashboard"', record["html"])
        self.assertTrue(populated["drawn"])
        self.assertIn('id="search"', populated["html"])
