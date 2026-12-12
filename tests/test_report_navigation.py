"""Exercise offline table navigation with completed workbook records."""
import json
from html.parser import HTMLParser
import shutil
import subprocess
import unittest

from openpyxl import Workbook

import local_review
import report_dashboard as dashboard


def recorded_run(size):
    wb = Workbook()
    try:
        wb.active.title = local_review.CHANGES
        wb.active.append(["URL", "이전 상태", "현재 상태"])
        wb.create_sheet(local_review.REVIEWS).append(["URL", "상태", "담당자", "메모"])
        sheet = wb.create_sheet("docs.example")
        sheet.append(["대시보드"])
        sheet.append(["No", "기능", "상태", "🎯 타겟 절대 경로 (URL)", "🔥 신규여부"])
        for index in range(1, size + 1):
            sheet.append([index, "문서", "404" if index <= 37 else "200",
                          f"https://docs.example/entry-{index}", "-", "-", "", "", "공개 기록"])
        return dashboard.workbook_snapshot(wb, generated="", scope=["docs.example"])
    finally:
        wb.close()


class Markup(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.elements = {}
        self.labels = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if "id" in values:
            self.elements[values["id"]] = (tag, values)
        if tag == "label":
            self.labels.append(values)


@unittest.skipUnless(shutil.which("node"), "Node.js is required for viewer navigation checks")
class ReportNavigationTests(unittest.TestCase):
    def evaluate(self, expression, legacy=False, setup=""):
        template = dashboard.TEMPLATE.read_text(encoding="utf-8")

        def section(start, end):
            return start + template.split(start, 1)[1].split(end, 1)[0]

        source = "\n".join([
            section("const labels =", "function dateLabel("),
            section("const coverageLabels=", "function hostRows()"),
            section("const readerStates=", "function overview()"),
            section("const urlHeaders=", "function urlFunctionLabel("),
            section("function verifiedByUrl()", "function assetTable()"),
            section("function matchingTableRowIds()", "function reviewObservation("),
            section("function go(", "let detailBack=null;"),
            section("function urlEvidenceSummary(", "function openUrlDetail("),
            section("function beginUrlNavigation(", "function openRow("),
            section("function closeDetail()", "const recordWindow ="),
            section("document.addEventListener('change',e=>{", "function downloadReportData("),
            section("document.addEventListener('click',e=>{", "$('closeDetail').innerHTML="),
        ])
        # Only DOM plumbing is replaced: filtering, sorting, page rendering,
        # navigation, and event handlers run directly from the report template.
        harness = r"""
const reports=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
const listeners={}, elements={}, timers=new Map();
let focus='', detailBack=null, timerId=0;
const document={getElementById:id=>elements[id],addEventListener:(type,fn)=>(listeners[type]??=[]).push(fn),
  documentElement:{classList:{remove(){}}}};
const window={scrollTo(){}};
const recordWindow={open:false};
const badge=value=>escape(value), urlFunctionLabel=value=>value;
const setTimeout=fn=>{timers.set(++timerId,fn);return timerId;};
const clearTimeout=id=>timers.delete(id);
function flush(){const pending=[...timers.values()];timers.clear();for(const fn of pending)fn();}
function element(id,attrs={}){
  return {id,disabled:'disabled' in attrs,value:attrs.value??'',max:attrs.max??'',
    isConnected:true,dataset:{},innerHTML:'',
    focus(){focus=id;},close(){recordWindow.open=false;},
    hasAttribute(name){return name in attrs;},
    closest(selector){return selector==='a[href]'?null:this;},
    matches(selector){return selector==='input'&&id==='pageJump';},
    get valueAsNumber(){return this.value===''?NaN:Number(this.value);},
    checkValidity(){return Number.isSafeInteger(this.valueAsNumber)&&this.valueAsNumber>=1&&this.valueAsNumber<=Number(this.max);},
    reportValidity(){this.reported=true;return this.checkValidity();}};
}
for(const id of ['pageTitle','search','downloadFilteredUrls','detailOverlay','sidebar','urlExcludedOption','includeExcludedUrls'])elements[id]=element(id);
let rendered='';
elements.rows={get innerHTML(){return rendered;},set innerHTML(html){
  rendered=html;
  for(const tag of html.matchAll(/<(?:input|button|span|form)\b[^>]*>/g)){
    const attrs={};
    for(const attr of tag[0].matchAll(/([\w-]+)="([^"]*)"|\b(disabled|required)\b/g))attrs[attr[1]||attr[3]]=attr[2]??'';
    if(attrs.id)elements[attrs.id]=element(attrs.id,attrs);
  }
}};

function emit(type,id,value){
  const target=elements[id]||element(id);
  if(value!==undefined)target.value=value;
  const event={target,preventDefault(){this.prevented=true;}};
  for(const listener of listeners[type]||[])listener(event);
  return event;
}
function reportMenus(){return [['dashboard','요약'],['urls','URL'],['assets','호스트']];}
function setContents(){}
function saveViewerPreferences(){}
function render(){
  table={headers:urlHeaders,rows:run.urls,filter:2};
  if(view==='urls')drawRows();
}
function rowIds(){return [...rendered.matchAll(/<tr tabindex="0" data-row="(\d+)"/g)].map(match=>Number(match[1]));}
function state(){return {page,query,filter,descending,focus,ids:rowIds(),html:rendered};}
"""
        runs = [recorded_run(67), recorded_run(2)]
        if legacy:
            for run in runs:
                run.pop("urlCollection", None)
        script = harness + source + "\nindexRun();" + setup + "\nview='urls';render();\nconsole.log(JSON.stringify(" + expression + "));"
        result = subprocess.run([shutil.which("node"), "-e", script], input=json.dumps(runs),
                                check=True, capture_output=True, text=True, timeout=10)
        return json.loads(result.stdout)

    def test_complete_page_ranges_and_sort_order(self):
        result = self.evaluate("""(() => {
          const ascending=[state()];
          changeTablePage(2);ascending.push(state());changeTablePage(3);ascending.push(state());
          emit('change','urlPrioritySort','name-desc');
          const backwards=[];
          for(const next of [1,2,3]){changeTablePage(next);backwards.push(state());}
          return {ascending,backwards};
        })()""")
        self.assertEqual([row for page in result["ascending"] for row in page["ids"]], list(range(67)))
        self.assertEqual([row for page in result["backwards"] for row in page["ids"]], list(reversed(range(67))))
        for page, expected in zip(result["ascending"], ["1–30번째", "31–60번째", "61–67번째"]):
            self.assertIn(expected, page["html"])
            self.assertIn("전체 67건", page["html"])
        markup = Markup(result["ascending"][1]["html"])
        tag, attrs = markup.elements["pageJump"]
        self.assertEqual(tag, "input")
        self.assertEqual({key: attrs[key] for key in ("type", "min", "max", "step", "value")},
                         {"type": "number", "min": "1", "max": "3", "step": "1", "value": "2"})
        self.assertIn("required", attrs)
        self.assertEqual(attrs["aria-describedby"], "pageRange")
        self.assertIn({"for": "pageJump"}, markup.labels)
        self.assertEqual(markup.elements["pageRange"][1]["role"], "status")

    def test_rank_only_verified_scores_then_saved_evidence(self):
        setup = """
          run.urls=run.urls.slice(0,8);
          ['NotProbed','200','Static(생략)','ProbeError','403','NotProbed','404','200'].forEach((s,i)=>run.urls[i][2]=s);
          const finding=(i,id,score,changes={})=>({url:run.urls[i][0],id,title:'검토 <근거>',status:'confirmed',
            cvssVersion:'4.0',cvssScore:score,evidence:'저장된 <확인 기록>',...changes});
          run.verifiedFindings=[finding(4,'x',1.2),finding(4,'y',9.0),finding(5,'z',0),
            finding(0,'p',10,{status:'reported'}),finding(3,'bad',10.9),finding(6,'missing',4,{evidence:''})];
          run.reviews=[[run.urls[4][0],'investigating','','']];
        """
        result = self.evaluate("""(() => {
          const initial=state();
          const highest=verifiedByUrl().get(run.urls[4][0]);
          $('includeExcludedUrls').checked=true;emit('change','includeExcludedUrls');const including=state().ids;
          emit('change','urlPrioritySort','name-asc');const byName=state().ids;
          emit('change','urlPrioritySort','name-desc');const byNameDesc=state().ids;
          go('urls',{urlPrioritySort:'priority', includeExcludedUrls:false, urlEvidenceFilter:'excluded'});
          return {initial,including,byName,byNameDesc,excluded:state().ids,detail:findingEvidence(highest)};
        })()""", setup=setup)
        self.assertEqual(result["initial"]["ids"], [4, 5, 1, 6, 7, 0, 3])
        self.assertEqual(result["including"], [4, 5, 1, 6, 7, 0, 3, 2])
        self.assertEqual(result["byName"], list(range(8)))
        self.assertEqual(result["byNameDesc"], list(reversed(range(8))))
        self.assertEqual(result["excluded"], [2])
        for label in ("9.0", "0.0", "미산정", "검토 중", "근거 보기"):
            self.assertIn(label, result["initial"]["html"])
        self.assertIn("y · CVSS 4.0 · 9.0점", result["detail"])
        self.assertIn("x · CVSS 4.0 · 1.2점", result["detail"])
        self.assertIn("저장된 &lt;확인 기록&gt;", result["detail"])

    def test_sorting_preserves_exclusion_and_page_settings(self):
        result = self.evaluate("""(() => {
          const totals=[];
          for (const sort of ['priority','name-asc','name-desc']) {
            emit('change','urlPrioritySort',sort);
            totals.push(matchingTableRowIds().length);
          }
          $('includeExcludedUrls').checked=true;emit('change','includeExcludedUrls');
          const included=matchingTableRowIds().length;
          changeTablePage(2);
          emit('change','listPageSize','10');
          const resized=state();
          applyListPreferences({pageSize:50,columns:[2]});
          applyListPreferences({pageSize:0,columns:[-1,99]});
          drawRows();
          return {totals,included,resized,stored:readListPreferences(),html:state().html};
        })()""", setup="run.urls[1][2]='Static(생략)';")
        self.assertEqual(result["totals"], [66, 66, 66])
        self.assertEqual(result["included"], 67)
        self.assertEqual(result["resized"]["page"], 4)
        self.assertEqual(len(result["resized"]["ids"]), 10)
        self.assertEqual(result["stored"], {"pageSize": 50, "columns": [2]})
        self.assertIn('data-label="검토 상태"', result["html"])
        self.assertNotIn('data-label="취약점 점수"', result["html"])

    def test_detail_separates_saved_http_evidence_from_score(self):
        response, gap, no_status, zero, unknown, collect = self.evaluate("""(() => {
          const rows=[urlEvidenceSummary('200'),urlEvidenceSummary('NotProbed'),
            urlEvidenceSummary(''),urlEvidenceSummary('404',[{cvssScore:0}]),
            urlEvidenceSummary('<unrecognized>')];
          run.executionOptions={mode:'collect'};
          return [...rows,urlEvidenceSummary('NotProbed')];
        })()""")
        self.assertIn("HTTP 200 응답 확인", response)
        self.assertIn("미산정", response)
        self.assertIn("점수와 근거를 갖춘 확정 기록", response)
        self.assertIn("URL과 일치하는 결과 미기록", gap)
        self.assertIn("원본 표기 NotProbed", gap)
        self.assertIn("HTTP 상태 미기록", no_status)
        self.assertIn("HTTP 404 응답 확인", zero)
        self.assertIn("CVSS 0.0점", zero)
        self.assertNotIn("미산정", zero)
        self.assertIn("&lt;unrecognized&gt;", unknown)
        self.assertIn("요청 생략 · 공개 기록 수집", collect)

    def test_jump_submission_and_boundary_focus(self):
        result = self.evaluate("""(() => {
          const invalid=[];
          for(const value of ['', '0', '4', '1.5']){
            $('pageJump').value=value;emit('submit','pageJumpForm');
            invalid.push({page,reported:$('pageJump').reported===true});
          }
          $('pageJump').value='2';const submitted=emit('submit','pageJumpForm');
          const jumped=state();emit('click','next');const last=state();
          emit('click','firstPage');const first=state();
          emit('click','lastPage');const final=state();
          return {invalid,prevented:submitted.prevented,jumped,last,first,final};
        })()""")
        self.assertEqual(result["invalid"], [{"page": 1, "reported": True}] * 4)
        self.assertTrue(result["prevented"])
        self.assertEqual((result["jumped"]["page"], result["jumped"]["focus"]), (2, "pageJump"))
        self.assertEqual((result["last"]["page"], result["last"]["focus"]), (3, "pageJump"))
        self.assertEqual((result["first"]["page"], result["first"]["focus"]), (1, "pageJump"))
        self.assertEqual(result["final"]["ids"], list(range(60, 67)))
        last = Markup(result["last"]["html"])
        for name in ("next", "lastPage"):
            self.assertIn("disabled", last.elements[name][1])

    def test_filtered_counts_reset_and_empty_state(self):
        result = self.evaluate("""(() => {
          changeTablePage(3);emit('change','filter','404');const filtered=state();
          changeTablePage(2);const tail=state();
          emit('change','filter','200');const changed=state();
          emit('input','search','not-recorded');flush();const empty=state();
          emit('click','resetListFilters');return {filtered,tail,changed,empty,reset:state()};
        })()""")
        self.assertEqual(result["filtered"]["page"], 1)
        self.assertIn("전체 37건 · 1–30번째", result["filtered"]["html"])
        self.assertEqual(result["tail"]["ids"], list(range(30, 37)))
        self.assertEqual(result["changed"]["page"], 1)
        self.assertEqual(result["changed"]["ids"], list(range(37, 67)))
        self.assertEqual(result["empty"]["ids"], [])
        self.assertIn("현재 조건에 맞는 항목이 없습니다.", result["empty"]["html"])
        markup = Markup(result["empty"]["html"])
        self.assertIn("resetListFilters", markup.elements)
        for name in ("firstPage", "prev", "pageJump", "next", "lastPage"):
            self.assertNotIn(name, markup.elements)
        self.assertEqual(result["reset"]["filter"], "")
        self.assertEqual(result["reset"]["query"], "")
        self.assertEqual(result["reset"]["ids"], list(range(30)))

    def test_evidence_navigation_follows_filtered_sort_across_page_boundary(self):
        result = self.evaluate("""(() => {
          for(const id of ['detailBody','previousEvidence','nextEvidence','evidencePosition','closeDetail']){
            elements[id]=element(id);
          }
          document.createElement=()=>({setAttribute(){},remove(){delete elements.evidenceNavigation;}});
          $('detailBody').before=nav=>{elements.evidenceNavigation=nav;};
          $('rows').querySelector=selector=>{
            const id=Number(selector.match(/data-row="(\\d+)"/)[1]);
            if(!rowIds().includes(id)) throw Error('Evidence record absent from returned page');
            return {...element('evidence-'+id),scrollIntoView(){}};
          };
          const visited=[];
          globalThis.openUrlDetail=(url,trigger,row)=>visited.push(run.urls.indexOf(row));
          emit('change','filter','404');emit('change','urlPrioritySort','name-desc');
          const first=state().ids;
          beginUrlNavigation(first[29]);savedFocus=element('initial');recordWindow.open=true;
          const position=()=>$('evidencePosition').textContent;
          const initial=position();
          stepUrlEvidence(1);const adjacent=position();
          stepUrlEvidence(-1);
          for(let i=0;i<8;i++)stepUrlEvidence(1);
          const last=position(),disabled=$('nextEvidence').disabled;
          closeDetail();const returned=state();
          beginUrlNavigation(first[0]);stepUrlEvidence(-1);
          return {initial,adjacent,last,disabled,visited,page:returned.page,focus:returned.focus,
            firstDisabled:$('previousEvidence').disabled};
        })()""")
        self.assertEqual(result["initial"], "목록 37건 중 30번째")
        self.assertEqual(result["adjacent"], "목록 37건 중 31번째")
        self.assertEqual(result["last"], "목록 37건 중 37번째")
        self.assertTrue(result["disabled"] and result["firstDisabled"])
        self.assertEqual(result["visited"], [6, 7, 6, 5, 4, 3, 2, 1, 0])
        self.assertEqual((result["page"], result["focus"]), (2, "evidence-0"))

    def test_view_and_detail_return_preserve_page_and_run_change_resets_legacy(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                result = self.evaluate("""(() => {
                  query='entry';filter='404';emit('change','urlPrioritySort','name-desc');changeTablePage(2);
                  const before=state();go('dashboard');go('urls');const returned=state();
                  savedFocus=element('chosenRow');recordWindow.open=true;closeDetail();const closed=state();
                  chooseRun(1);return {before,returned,closed,newRun:state()};
                })()""", legacy=legacy)
                for key in ("page", "query", "filter", "descending", "ids"):
                    self.assertEqual(result["before"][key], result["returned"][key])
                    self.assertEqual(result["before"][key], result["closed"][key])
                self.assertEqual(result["closed"]["focus"], "chosenRow")
                self.assertEqual({key: result["newRun"][key] for key in ("page", "query", "filter", "descending", "ids")},
                                 {"page": 1, "query": "", "filter": "", "descending": False, "ids": [0, 1]})

    def test_stale_page_is_clamped_when_available_rows_shrink(self):
        result = self.evaluate("""(() => {
          changeTablePage(3);filter='404';drawRows();const smaller=state();
          filter='200';drawRows();return {smaller,onePage:state()};
        })()""")
        self.assertEqual((result["smaller"]["page"], result["smaller"]["ids"]), (2, list(range(30, 37))))
        self.assertEqual(result["onePage"]["page"], 1)
        self.assertEqual(result["onePage"]["ids"], list(range(37, 67)))

    def test_personal_marks_follow_original_rows_and_stay_separate_from_report_data(self):
        result = self.evaluate("""(() => {
          const before=JSON.stringify(run);
          urlPrioritySort='name-desc';drawRows();
          const id=state().ids[0];
          readerEntryMarkup(table.rows[id]);
          const first=readerRecordsSnapshot().runs[0].records[id].state;
          saveReaderEntry(id,{state:'held',starred:true,note:'</textarea><b>개인 기록</b>'});
          const saved=structuredClone(readerRecordsSnapshot());
          saved.runs[0].records[999]={state:'done',note:'invalid row'};
          applyReaderRecords(saved);
          const details=readerEntryMarkup(run.urls[id]);
          urlPrioritySort='priority';
          const matches={};
          for(const kind of ['held','starred','notes','done','new']){
            readerFilter=kind;matches[kind]=matchingTableRowIds().slice();
          }
          const unchanged=before===JSON.stringify(run);
          chooseRun(1);readerFilter='starred';
          return {first,id,details,matches,unchanged,other:matchingTableRowIds(),
                  snapshot:readerRecordsSnapshot().runs[0],lastWrite};
        })()""", setup="let lastWrite;function saveReaderRecords(runIndex,index){lastWrite=[runIndex,index];}")
        self.assertEqual((result["first"], result["id"]), ("read", 66))
        self.assertEqual(result["lastWrite"], [0, 66])
        self.assertEqual(result["snapshot"]["last"], 66)
        self.assertEqual(list(result["snapshot"]["records"]), ["66"])
        self.assertIn("&lt;/textarea&gt;", result["details"])
        self.assertNotIn("<b>개인 기록</b>", result["details"])
        for key in ("held", "starred", "notes"):
            self.assertEqual(result["matches"][key], [66])
        self.assertEqual(result["matches"]["new"], list(range(66)))
        self.assertEqual(result["matches"]["done"], [])
        self.assertEqual(result["other"], [])
        self.assertTrue(result["unchanged"])
