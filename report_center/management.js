(() => {
  'use strict';
  const {act, columns, states, captions, status, exportCSV} = Governance;
  const tabs = {
    summary:'조치 현황', ticket:'조치 대장', control:'준수 기준', assets:'자산 대조',
    inventory:'구성품', brief:'업무 보고', files:'백업·복원'
  };
  const pageSize = 20;
  let tab = read('manage-tab','summary');
  if (!Object.hasOwn(tabs,tab)) tab='summary';
  let saved = null, samples, problem = '', pending = false;
  let search = '', state = 'all', report = '', position = 0, draft = null;
  const archivedName = {inventory:'구성품 명세',control:'준수 기준',ticket:'조치 항목'};
  const active = kind => rows().filter(r=>r.kind===kind && !r.archived);
  const byId = id => rows().find(row=>row.data.id===id);

  function demoRows() {
    const items = [];
    const asOf = Ledger.today();
    const offset = n => new Date(Date.parse(asOf)+86400000*n).toISOString().slice(0,10);
    function add(kind,data) {
      items.push({data,kind,archived:false});
    }
    for (const [ref,title,owner,age,end,status,score] of [
      ['SEC-023','분기 접근권한 승인서 정리','운영팀',12,-3,'working',null],
      ['SEC-028','배포 승인 절차 보완','',4,5,'open',null],
      ['SEC-027','저장소 패치 적용 증빙 검토','플랫폼팀',9,2,'verify',7.2],
      ['SEC-019','패키지 업데이트 기록','개발팀',34,-20,'closed',5.4],
      ['SEC-012','문서 보존 정책 반영','운영팀',66,-45,'closed',null],
      ['SEC-008','백업 절차 개정','인프라팀',92,-82,'closed',4.1]
    ]){
      const closed = status==='closed';
      add('ticket', Ledger.ticket({
        ref,title,owner,opened:offset(-age),due:offset(end),status,score,
        closedOn:closed ? offset(end) : '',evidence:closed?'예시 승인 기록':'',
        patch:closed?'변경 작업 완료 및 담당자 검토':''
      }));
    }
    for (const [ref,title,status] of [
      ['POL-1','정기 검토 기록 보관','pass'],['POL-2','담당자 지정','fail'],['POL-3','변경 이력 확인','pending']
    ]) add('control',Ledger.control({ref,title,status,framework:'사내 관리 기준',evidence:status==='pass'?'예시 승인서 A':''}));
    add('assets',{id:'registers',registry:'APP-207,정산 관리,운영팀\nAPP-208,예약 관리,\nAPP-209,사내 교육,교육팀',
      release:'APP-207,정산 관리\nAPP-208,일정 관리\nAPP-210,비품 신청'});
    for (const i of [2,1]) {
      const names=i===2?['calendar','reports','print']:['calendar','reports','mail'];
      add('inventory',{id:'sample'+i,name:'예시 명세 '+i,format:'CycloneDX',importedAt:offset(i-2)+'T00:00:00Z',
        items:names.map(name=>({name,version:name==='calendar'?i+'.0':'1.0',supplier:'예시 팀',license:'',ref:''}))});
    }
    return items;
  }

  function rows() {
    if (example) return samples ??= demoRows();
    return saved || [];
  }
  async function refresh() {
    pending=true;
    try {
      saved=await CaseStore.load();
      problem='';
    } catch (error) {
      problem=error.message;
    } finally {
      pending=false;
    }
    if (route==='manage' && !example) render();
  }
  function changeTab(next, nextState='all', link='') {
    if (!Object.hasOwn(tabs,next)) return;
    tab=next;
    state=nextState;
    search='';
    position=0;
    report=link;
    if (!example) save('manage-tab',tab);
    if (route==='manage') render();
    else navigate('manage');
  }
  async function commit(kind,data,prior=null,archived=false) {
    if (example) throw Error('예시 화면은 읽기 전용입니다.');
    await CaseStore.put(kind,data,prior,archived);
    if (!prior && (kind==='ticket'||kind==='control')) {
      state='all';
      search=report='';
      position=0;
    }
    await refresh();
  }
  async function saveAssets(fields) {
    const data={id:'registers',...Registers.validate(fields)};
    await commit('assets',data,byId('registers'));
  }
  function collect() {
    const tickets=active('ticket').map(row=>row.data);
    const controls=active('control').map(row=>row.data);
    const today=Ledger.today();
    return {tickets,controls,today,stats:Ledger.summary(tickets,controls,today)};
  }

  function view() {
    if (!example && problem) return `<section class="panel"><p class="warning">${esc(problem)}</p>${act('refresh','다시 열기')}</section>`;
    if (!example && !saved) {
      if (!pending) void refresh();
      return '<p role="status">조치 기록을 불러오는 중입니다.</p>';
    }
    const navigation=Object.entries(tabs).map(([key,name])=>
      act('tab',name,key,key===tab?'on':'')).join('');
    const heading=`<div class="mg-tabs"><div class="segments" role="group" aria-label="보안 관리 메뉴">${navigation}</div>
      <span class="minor">${example?'예시 데이터 · 읽기 전용':Ledger.today()+' KST'}</span></div>`;
    let body;
    if (tab==='summary') {
      const {tickets,controls,stats,today}=collect();
      body=Governance.dashboard(tickets,controls,stats,today,example);
    } else if (tab==='brief') {
      const {stats,today}=collect();
      const key=JSON.stringify(Governance.facts(stats));
      body=Governance.brief(stats,today,!example && draft?.key===key?draft.text:'',example);
    } else if (tab==='inventory') {
      const snapshots=active('inventory').map(row=>row.data).sort((a,b)=>b.importedAt.localeCompare(a.importedAt));
      body=Components.view(snapshots,example);
    } else if (tab==='assets') {
      const data=byId('registers')?.data;
      body=Registers.view({registry:data?.registry||'',release:data?.release||''},example);
    } else if (tab==='files') body=filesView();
    else body=listView();
    return heading+body;
  }
  function listView() {
    const isTicket=tab==='ticket';
    const all=active(tab);
    const filters={all:'모든 상태',...states[tab]};
    if (isTicket) Object.assign(filters,{overdue:'기한 초과',soon:'7일 이내 마감',missing:'기한 미지정'});
    Object.assign(filters,{unassigned:'담당자 미지정',noEvidence:'근거 미입력'});
    if(!Object.hasOwn(filters,state))state='all';
    const linked=new Set(all.map(r=>r.data.reportId).filter(Boolean));
    const sources=records.filter(r=>linked.has(r.id));
    if (report && !sources.some(r=>r.id===report)) report='';
    const subtitle=isTicket?'확인된 문제의 담당자, 기한, 패치 내역과 완료 근거를 관리합니다.':
      '사내 기준이나 OWASP ASVS 등에서 검토할 항목을 등록하고, 판정과 근거를 기록합니다.';
    const create=example?'':act('new',isTicket?'조치 등록':'기준 등록',tab,'primary','plus');
    return `<section class="panel mg-list"><div class="row wrap"><h2>${tabs[tab]} · ${number(all.length)}건</h2>
      <div class="line wrap">${act('csv','CSV','','small','download')}${create}</div></div>
      <p class="minor">${subtitle}</p>
      <div class="line wrap mg-tools">
      <input id="mg-search" type="search" placeholder="제목, 번호, 담당자, 메모" aria-label="관리 기록 검색" value="${esc(search)}">
      <select id="mg-filter" aria-label="상태 필터">${Object.entries(filters).map(([k,v])=>option(k,v,state)).join('')}</select>
      ${sources.length?`<select id="mg-report" aria-label="연결 보고서 필터">${option('','모든 보고서',report)+sources.map(r=>option(r.id,label(r),report)).join('')}</select>`:''}
      </div><div id="mg-rows">${table()}</div></section>`;
  }
  function matches(row,today) {
    const unresolved=row.status!=='closed';
    switch (state) {
      case 'all': return true;
      case 'overdue': return Governance.isOverdue(row,today);
      case 'soon': return unresolved && row.due>=today && Date.parse(row.due)-Date.parse(today)<=7*86400000;
      case 'unassigned': return unresolved && !row.owner;
      case 'missing': return unresolved && !row.due;
      case 'noEvidence': return !row.evidence;
      default: return row.status===state;
    }
  }
  function filtered() {
    const q=search.toLowerCase().trim(),today=Ledger.today();
    return active(tab).map(r=>r.data).filter(r=>{
      if (!matches(r,today) || (report && r.reportId!==report)) return false;
      return !q || [r.title,r.ref,r.owner,r.patch,r.framework,r.evidence,r.note].some(v=>v?.toLowerCase().includes(q));
    }).sort((a,b)=>b.updatedAt.localeCompare(a.updatedAt));
  }
  function table() {
    const list=filtered(), today=Ledger.today(), ticket=tab==='ticket';
    const last=Math.max(0, Math.ceil(list.length/pageSize)-1);
    position=Math.min(Math.max(0,position),last);
    const cells=list.slice(position*pageSize, (position+1)*pageSize).map(r=>{
      const sub=[r.ref,r.reportId?'보고서 연결':'',r.history.length+'회 기록'].filter(Boolean).join(' · ');
      const first=`<div class="mg-title">${act('edit',r.title,r.id,'text-btn')}<small>${esc(sub)}</small></div>`;
      const cols=[first,status(tab,r.status),esc(r.owner||'미지정')];
      if(ticket){
        const late=Governance.isOverdue(r,today);
        cols.push(`<span class="${late?'mg-late':''}">${r.due||'—'}${late?' · 초과':''}</span>`,
          r.score===null?'—':r.score.toFixed(1));
      } else cols.push(esc(r.framework||'—'));
      cols.push(r.evidence?'기록됨':'—');
      if(!example) cols.push(act('toggleArchive','보관 처리',r.id,'small'));
      return cols;
    });
    const head=['항목','상태','담당자',...(ticket?['기한','CVSS']:['기준']),'근거'];
    if(!example)head.push('관리');
    return columns(head,cells,'해당하는 기록이 없습니다.')+
      `<div class="row bar wrap"><span role="status">${number(list.length)}건 · ${position+1} / ${last+1}쪽</span><div class="line">
      ${position?act('page','이전','-1','small'):''}${position<last?act('page','다음','1','small'):''}</div></div>`;
  }
  function exportList() {
    const fields=tab==='ticket'?['ref','title','status','owner','opened','due','closedOn','score','patch','evidence','note','reportId']:
      ['ref','title','framework','status','owner','evidence','note','reportId'];
    const result=filtered();
    if (!result.length) return toast('내보낼 항목이 없습니다.');
    const data=result.map(r=>fields.map(k=>k==='status'?states[tab][r.status]:r[k]));
    exportCSV(tab==='ticket'?'Remediation':'Controls',[fields.map(k=>captions[k]),...data]);
  }
  function filesView() {
    const archived=rows().filter(r=>r.archived);
    const data=archived.map(({kind,data})=>[esc(archivedName[kind]),esc(data.title||data.name),act('toggleArchive','복원',data.id,'small','back')]);
    return `<div class="panel">
      <h2>보안 관리 백업</h2>
      <p>조치 이력, 준수 기준, 자산 대장, 구성품 명세와 보관 처리한 항목을 한 파일에 저장합니다. 복원할 때 기존 항목과 겹치는 기록은 건너뜁니다.</p>
      <div class="line wrap">${example?'예시 데이터':act('backup','관리 기록 백업','','primary','download')+act('restore','백업 가져오기','','','plus')}</div>
      <p class="minor">보고서 요약과 메모는 기존 보관함에서 따로 백업합니다. 두 백업을 같은 브라우저에 가져오면 보고서와 조치 기록이 다시 연결됩니다.</p>
      ${button('nav','보고서 보관함','box','link','box')}</div>
      <article class="panel"><h2>보관 처리한 항목 · ${number(archived.length)}건</h2>
      ${columns(['유형','제목','관리'],data,'보관 처리한 항목이 없습니다.')}</article>`;
  }
  async function importData(data,name) {
    if (data?.format===CaseStore.format) {
      const {inserted,skipped}=await CaseStore.restore(data);
      return {tab:'files',message:`관리 기록 ${inserted}건 복원 · 기존 ${skipped}건 유지`};
    }
    const snapshot=await CaseStore.inventory(name,Inventory.read(data));
    await CaseStore.put('inventory', snapshot);
    return {tab:'inventory',message:`구성품 ${snapshot.items.length}건 · ${snapshot.format}`};
  }
  async function finishImports(target) {
    saved=null;
    tab=target;
    await refresh();
    changeTab(target);
  }

  function showDraft(message,key) {
    draft={text:message,key};
    const pane=$('mg-narrative');
    if(!example && pane && key===JSON.stringify(Governance.facts(collect().stats)))pane.textContent=message;
  }
  async function narrateManagement(summary) {
    if(example || !prefs.ai || !session || (!summary.total&&!summary.assessed))return;
    if (job) return toast('진행 중인 요약을 마친 후 다시 요청하세요.');
    const facts=Governance.facts(summary),key=JSON.stringify(facts);
    if(cache.has(key)){
      stats.hits++;
      return showDraft(cache.get(key),key);
    }
    showDraft('로컬 모델이 집계 수치로 보고 문안을 작성하고 있습니다.', key);
    const show = text => showDraft('로컬 AI 초안 · '+text, key);
    try {
      const result=await modelText(facts, show);
      const counts=Object.values(facts).filter(Number.isInteger);
      const numerals=result.replace(/(\d),(?=\d{3}\b)/g,'$1').match(/-?\d+(?:\.\d+)?/g)||[];
      if (numerals.some(n=>!counts.includes(Number(n))) || /[%％]/.test(result)) {
        return showDraft('집계와 대조할 수 없는 숫자가 있어 AI 문안을 제외했습니다.',key);
      }
      const message='로컬 AI 초안 · '+result;
      cache.set(key,message);
      showDraft(message,key);
    } catch(error) {
      showDraft(error.name==='AbortError'?'요약을 취소했습니다.':error.message,key);
    } finally {
      if(route==='manage' && tab==='brief')render();
    }
  }
  function openRecord(id) {
    const row=byId(id);
    if (!row) throw Error('기록을 다시 불러와 주세요.');
    RecordForm.open(row.kind,row,example||row.archived);
  }
  async function action(name,value) {
    switch(name) {
      case 'tab': changeTab(value);break;
      case 'jump': changeTab(value==='fail'?'control':'ticket',value);break;
      case 'refresh': await refresh();break;
      case 'edit': openRecord(value);break;
      case 'new': if (!example) RecordForm.open(value,null,false,report);break;
      case 'link':
        if (!example && curr) {
          const id=curr.id;
          await refresh();
          changeTab('ticket');
          if(!problem) RecordForm.open('ticket',null,false,id);
        }
        break;
      case 'page': position+=Number(value);$('mg-rows').innerHTML=table();break;
      case 'csv': exportList();break;
      case 'monthly': {
        const months=Ledger.monthlyTrend(collect().stats.months);
        exportCSV('Remediation_Monthly',[['월','접수','완료','재개','미완료','누적 완료율(%)'],
          ...months.map(m=>[m.month,m.opened,m.closed,m.reopened,m.outstanding,m.rate?.toFixed(1)])]);
        break;
      }
      case 'print': window.print();break;
      case 'text': {
        const {stats,today}=collect();
        const text=Governance.memo(stats,today);
        const ai=example ? '' : cache.get(JSON.stringify(Governance.facts(stats)));
        download(text+(ai?'\n\n'+ai:''),'Management_'+today+'.txt','text/plain;charset=utf-8');
        break;
      }
      case 'toggleArchive': {
        const row=byId(value);
        if(example || !row)return;
        await commit(row.kind,row.data,row,!row.archived);
        toast(row.archived?'복원했습니다.':'백업·복원 탭에서 다시 열 수 있습니다.');
        break;
      }
      case 'backup': {
        if (example)return;
        const data=await CaseStore.backup();
        download(data,'Report_Management_'+Ledger.today()+'.json','application/json');
        break;
      }
      case 'restore':case 'importInventory':
        if (!loading && !example) $('files').click();
        break;
      case 'narrate': await narrateManagement(collect().stats);break;
    }
  }
  document.addEventListener('input',event=>{
    if(event.target.id!=='mg-search')return;
    search=event.target.value;
    position=0;
    $('mg-rows').innerHTML=table();
  });
  document.addEventListener('change',event=>{
    if(event.target.id==='mg-filter')state=event.target.value;
    else if(event.target.id==='mg-report')report=event.target.value;
    else return;
    position=0;
    $('mg-rows').innerHTML=table();
  });
  globalThis.Management=Object.freeze({view,action,commit,saveAssets,importData,finishImports,clearDraft(){draft=null;}});
})();
