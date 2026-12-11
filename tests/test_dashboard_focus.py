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

        cls.helpers = (between("function storedOverviewDetails(", "function reviewStatistics(") +
                       between("function urlEvidenceKey(", "function urlEvidence(") +
                       between("function verifiedByUrl()", "function urlReviewState("))

    def evaluate(self, expression):
        script = """
let run;
const verifiedByRun=new WeakMap();
const escape=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;');
const intro=()=>'';
const compareSummary=()=>'비교할 이전 실행이 없습니다.';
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

    def test_all_six_sections_and_recorded_distribution_are_visible_before_details(self):
        home = self.evaluate("""(() => {
          run={runId:4,scope:['scope.test'],urls:[['/a','scope.test','201'],['/b','scope.test','403'],['/c','','NotProbed']],
            overviewStats:{urlCount:3,assetCount:2,statuses:{'201':1,'403':1,NotProbed:1},reviewStates:{unreviewed:3},
              dashboardDetails:{rules:0,secrets:0,featurePages:2,features:9,packets:12,scripts:4,sourceTypes:2}},
            reportQualityReview:{state:'partial',scope:{completedUrls:2}},reportStage:'recovered',
            historyComparison:{state:'restore_failed'},executionOptions:{mode:'full'}};
          return overview().split('<details')[0];
        })()""")
        for key in ('http','review','evidence','inventory','history','execution'):
            self.assertIn('data-result-section="'+key+'"',home)
        self.assertIn('HTTP 상태별 URL 수',home)
        self.assertIn('>2xx</span><strong>1',home)
        self.assertIn('>4xx</span><strong>1',home)
        self.assertIn('data-url-evidence="response"',home)
        self.assertIn('data-dashboard-review="unreviewed"',home)
        self.assertIn('2개 · 일부 완료',home)
        self.assertIn('복구본 미포함',home)
        self.assertIn('이전 자료를 복원하지 못했습니다.',home)

    def test_archive_uncomparable_and_public_truncated_sources_have_distinct_links(self):
        archive, public = self.evaluate("""(() => {
          run={archiveRecon:{scope:{assets:[]},paths:[],sources:[],business:{groups:[]},
              comparison:{state:'compared',commonSources:[],newPaths:['/new']}}};const a=overview();
          run={publicRecords:Array.from({length:5},(_,i)=>['Source '+i,'ok',i]),extra:[]};
          return [a,overview()];
        })()""")
        self.assertIn('data-view="archiveSources"',archive)
        self.assertNotIn('>새 경로</span>',archive)
        self.assertNotIn('data-view="featureDiscovery"',archive+public)
        self.assertIn('Source 3',public)
        self.assertNotIn('Source 4',public)
        self.assertIn('data-show-statistics',public)
