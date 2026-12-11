import json
from pathlib import Path
import shutil
import subprocess
import unittest


TEMPLATE = Path(__file__).parents[1] / "dashboard.html"


@unittest.skipUnless(shutil.which("node"), "Node.js is required for viewer behavior checks")
class DashboardFocusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        html = TEMPLATE.read_text(encoding="utf-8")

        def between(first, following):
            return html[html.index(first):html.index(following, html.index(first))]

        cls.helpers = (between("function focusCount(", "function reviewStatistics(") +
                       between("function urlEvidenceKey(", "function urlEvidence(") +
                       between("function verifiedByUrl()", "function urlReviewState("))

    def evaluate(self, expression):
        script = """
let run;
const verifiedByRun=new WeakMap();
const escape=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;');
const intro=()=>'';
""" + self.helpers + "\nconsole.log(JSON.stringify(" + expression + "));"
        proc = subprocess.run(["node", "-e", script], check=True, capture_output=True, text=True)
        return json.loads(proc.stdout)

    def test_archived_summary_is_lazy_and_keeps_recovery_status_visible(self):
        home = self.evaluate("""(() => {
          run={runId:3,scope:['scope.test'],urlCollection:{uniqueUrls:5},
            urlCoverage:{total:5,counts:{response:4}},reportStage:'recovered',historyComparison:{state:'unavailable'},
            get urls(){throw new Error('Inventory parsed on opening');}, get reviews(){throw new Error('Extra data parsed');}};
          return overview();
        })()""")
        self.assertIn('id="startUrlReview"', home)
        self.assertIn('class="no-score">미산정', home)
        self.assertIn('HTTP 응답 기록</dt><dd>4', home)
        self.assertIn('저장 기록에서 복구한 기본 보고서', home.split('<details')[0])
        self.assertNotIn('data-view="changes"', home)
        self.assertNotIn('<table', home)
        self.assertIn('<summary>수집·실행 통계</summary>', home)

    def test_legacy_duplicates_partial_scores_zero_and_comparable_history(self):
        home = self.evaluate("""(() => {
          const url='https://scope.test/example';
          const finding={url,status:'confirmed',id:'A',title:'Example',evidence:'Filed',cvssVersion:'4.0',cvssScore:0};
          run={scope:[],urls:[[url,'','200'],[url,'','301'],['https://scope.test/other','','NotProbed']],
            verifiedFindings:[finding,{...finding,id:'B'}],historyComparison:{state:'compared',changed:1}};
          return overview();
        })()""")
        self.assertIn('수집된 고유 URL</dt><dd>2', home)
        self.assertIn('HTTP 응답 기록</dt><dd>1', home)
        self.assertIn('확정 점수가 있는 URL</dt><dd>1', home)
        self.assertIn('data-view="changes">HTTP 상태 변경 1건 보기', home)

    def test_public_and_archive_views_link_to_their_available_evidence(self):
        public, archive, empty = self.evaluate("""(() => {
          run={publicRecords:[['A','ok',2]],extra:[{rows:[]},{rows:[[1]]}]};const p=overview();
          run={archiveRecon:{scope:{assets:[{state:'in_scope',observed:true}]},paths:[{}]}};const a=overview();
          run={scope:[],urls:[]};return [p,a,overview()];
        })()""")
        self.assertIn('data-public-table="1"', public)
        self.assertIn('data-view="archivePaths"', archive)
        self.assertNotIn('startUrlReview', public + archive + empty)
        self.assertIn('이 실행에는 검토할 URL이 없습니다.', empty)
