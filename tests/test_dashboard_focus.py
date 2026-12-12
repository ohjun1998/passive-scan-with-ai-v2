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
                       between("function collectionOnly(", "function coverageLabelsFor(") +
                       between("function captureRate(", "function captureComparisonReason(") +
                       between("function captureTotals(", "function captureMetrics(") +
                       between("function urlEvidenceKey(", "function urlEvidence(") +
                       between("function verifiedByUrl()", "function urlReviewState("))

    def evaluate(self, expression):
        script = """
let run, current=0, comparisonText;
const reports=[];
const document={getElementById:id=>id==='archive-count-comparison'&&comparisonText?
  {type:'application/json',textContent:comparisonText}:null};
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
        self.assertIn('data-history-kind="HTTP 상태 변경"><span>HTTP 상태 변경</span><strong>1개', home)
        self.assertNotIn('data-history-kind="신규 관측"', home)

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
        self.assertLess(home.index('data-result-section="history"'),home.index('data-result-section="http"'))

    def test_quality_distinguishes_recorded_failures_missing_data_and_measured_zero(self):
        partial, recovered, complete, unavailable, disabled = self.evaluate("""(() => {
          const saved={reportStage:'final',executionOptions:{mode:'full'},urlCollection:{uniqueUrls:10},
            urlCoverage:{total:10,counts:{response:8}},screenshotProgress:{schema:1,expectedGroups:2,groups:[
              {assigned:6,database_status:'available',captured:3,failed:1,unrecorded:1,unconfirmed:1},
              {assigned:4,database_status:'missing',captured:0,failed:0,unrecorded:4,unconfirmed:0}]}};
          const render=s=>qualityResult(s,dashboardMetrics(s));
          const done={...saved,screenshotProgress:{schema:1,expectedGroups:1,groups:[
            {assigned:10,database_status:'available',captured:10,failed:0,unrecorded:0,unconfirmed:0}]}};
          return [render(saved),render({...saved,reportStage:'recovered'}),render(done),render({}),
            render({...saved,executionOptions:{mode:'collect'}})];
        })()""")
        self.assertIn('보고서 품질',partial)
        self.assertIn('80%',partial)
        self.assertIn('30% 이상',partial)
        self.assertIn('확인된 촬영 실패</span><strong>1건',partial)
        self.assertIn('촬영 결과 미확인</span><strong>6건',partial)
        self.assertIn('DB 미확인 4건',partial)
        self.assertIn('복구본 미포함',recovered)
        self.assertNotIn('확인된 촬영 실패',recovered)
        self.assertIn('촬영 결과 미확인</span><strong>0건',complete)
        self.assertIn('100%',complete)
        self.assertIn('미기록',unavailable)
        self.assertNotIn('0건',unavailable)
        self.assertIn('요청 생략',disabled)
        self.assertIn('미적용',disabled)

    def test_archived_totals_do_not_imply_a_url_comparison(self):
        rendered, missing, invalid, wrong_run, no_reuse = self.evaluate("""(() => {
          run={runId:4,scope:['test.invalid'],urls:[],urlCollection:{uniqueUrls:7},
            urlCoverage:{total:7,counts:{response:4,unlinked:2}},historyComparison:{state:'restore_failed'}};
          const saved={runNumber:4,uniqueUrls:7,httpResponses:4,recovered:false};
          const before={runNumber:3,uniqueUrls:9,httpResponses:3,recovered:true};
          const home=()=>overview().split('<details')[0];
          const set=(now,prior)=>comparisonText=JSON.stringify({version:1,current:now,previous:prior});
          set(saved,before);const rendered=home();
          comparisonText='invalid';const missing=home();
          set(saved,{...before,httpResponses:20});const invalid=home();
          set({...saved,runNumber:3},before);const wrong=home();
          set(saved,before);current=1;return [rendered,missing,invalid,wrong,home()];
        })()""")
        self.assertIn('실행별 저장 건수',rendered)
        self.assertIn('#3 복구본',rendered)
        self.assertIn('<td>9</td><td>7</td><td>-2</td>',rendered)
        self.assertIn('<td>3</td><td>4</td><td>+1</td>',rendered)
        self.assertIn('URL별 변화 확인 불가',rendered)
        self.assertIn('응답 결과 미연결 URL 2개 보기',rendered)
        self.assertNotIn('data-history-kind',rendered)
        for home in (missing, invalid, wrong_run, no_reuse):
            self.assertNotIn('실행별 저장 건수',home)

    def test_embedded_totals_require_two_compatible_stored_inventories(self):
        outputs = self.evaluate("""(() => {
          run={runId:7,scope:['A','B'],executionOptions:{mode:'full'},urlCollection:{uniqueUrls:3},
            urlCoverage:{total:3,counts:{response:0}}};
          const prior={...run,runId:6,scope:['B','A']};
          const view=changes=>{reports[1]={...prior,...changes};return historyResult({state:'compared',added:1,changed:0,notObserved:0});};
          return [view({}),view({scope:['A']}),view({scope:[]}),view({executionOptions:{mode:'collect'}}),
            view({urlCoverage:{total:4,counts:{response:1}}}),view({publicRecords:[]}),view({runId:7}),
            view({reportStage:'preliminary'})];
        })()""")
        self.assertIn('실행별 저장 건수',outputs[0])
        self.assertIn('<td>0</td><td>0</td><td>0</td>',outputs[0])
        self.assertIn('data-history-kind="신규 관측"',outputs[0])
        self.assertNotIn('data-history-kind="HTTP 상태 변경"',outputs[0])
        for output in outputs[1:]:
            self.assertNotIn('실행별 저장 건수',output)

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


class ChatLaunchVisibilityTests(unittest.TestCase):
    """The floating launcher must appear whenever the report-chat token exists.

    PR #9 changed controls() to hide the launcher until connected, but the
    status request only runs from the launcher's own click handler, so the
    button could never become visible on a freshly served report.
    """

    def test_launcher_shows_when_token_available_not_only_when_connected(self):
        html = TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("open.hidden=!available;", html)
        self.assertNotIn("open.hidden=!connected;", html)
