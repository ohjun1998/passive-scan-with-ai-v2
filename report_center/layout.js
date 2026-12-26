'use strict';
const $ = id => document.getElementById(id);
const session = document.querySelector('meta[name=session]').content;
const {labels,keys,number,format,change} = Insights;
const esc = v => String(v??'').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const paths = {
 manage:'M12 2l8 3v6q0 7-8 11-8-4-8-11V5zM8 11l3 3 5-6',
 home:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
 chart:'M3 3v18h18M7 13l4-5 4 4 6-7M16 5h5v5',
 box:'M4 9h16v12H4zM2 4h20v5H2zM9 13h6',
 chat:'M3 5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H9l-6 4zM7 9h10M7 13h6',
 settings:'M3 7h4m4 0h10M3 17h10m4 0h4M7 4h4v6H7zM13 14h4v6h-4z',
 sun:'M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19m0-14-1.5 1.5m-11 11L5 19',
 moon:'M21 13a9 9 0 1 1-10-10c-3 7 3 13 10 10Z',
 plus:'M12 5v14M5 12h14',close:'M5 5l14 14M5 19 19 5',
 star:'m12 2 3 6.5 7 .8-5.2 5 1.5 7.2-6.3-3.6-6.3 3.6 1.5-7.2-5.2-5 7-.8Z',
 arrow:'M5 12h14m-6-6 6 6-6 6',ext:'M10 5H4v15h15v-6M13 4h7v7M20 4l-9 9',
 download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',file:'M5 3h10l4 4v14H5zM14 3v6h5M8 12h8M8 16h6',
 edit:'M4 16 17 3l4 4L8 20l-5 1zM14 6l4 4',fold:'M3 4h18v16H3zM9 4v16',
 check:'M4 12l5 5L20 6',ring:'M20 12a8 8 0 1 1-8-8v8zM15 2v7h7a9 9 0 0 0-7-7Z',
 arrowup:'M12 20V4M5 11l7-7 7 7',copy:'M9 9h12v12H9zM15 6V3H3v12h3',
 layers:'m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
 back:'M20 12H4m6-6-6 6 6 6',trash:'M3 6h18m-12 0V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7'
};
const icon=(k,n=18)=>`<svg aria-hidden="true" width="${n}" height="${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="${paths[k]}"/></svg>`;
const button=(action,label,symbol='',style='',value='')=>`<button class="${style}" type="button" data-do="${action}" data-v="${esc(value)}" aria-label="${esc(label)}" title="${esc(label)}">${symbol?icon(symbol):''}<span>${esc(label)}</span></button>`;
const ib=(a,t,s,v='',extra='')=>button(a,t,s,'icon '+extra,v);
const option=(v,t,k)=>`<option value="${esc(v)}" ${String(v)===String(k)?'selected':''}>${esc(t)}</option>`;
const stages={basic:'기본판',final:'최종판',recovered:'복구본',unknown:'판본 미상'};
const states={unread:'읽기 전',reading:'검토 중',done:'검토 완료'};
const pages={home:'종합 현황',chart:'변경 이력',manage:'보안 관리',box:'보관함',chat:'집계 도우미',settings:'설정'};
const fmt = new Intl.DateTimeFormat('ko-KR',{timeZone:'Asia/Seoul',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const date = r=>fmt.format(new Date(r.date)).replace(/\.\s/g,'.').replace(/\.(\d\d:\d\d)$/,' $1');
const short = r=>date(r).slice(5,10).replace('.','/');
const title = r=>r.title+(r.run && !r.title.includes('#'+r.run)?' #'+r.run:'');
const label = r=>title(r)+' · '+date(r)+' · '+stages[r.stage];
const source = r=>`<span class="chip">${stages[r.stage]}</span><span class="muted">${date(r)} KST</span>`;
const dbkey='center3:';
function read(key,fallback){try{return JSON.parse(localStorage.getItem(dbkey+key))??fallback;}catch{return fallback;}}
function save(key,value){try{localStorage.setItem(dbkey+key,JSON.stringify(value));}catch{toast('화면 설정을 저장할 수 없습니다.');}}
let records=[],live=[],curr,prior,shown=[],example=false;
let route=read('page','home'),selected=read('current',''),base='',days=30,metric='rate',filter='',category='all',folder='',page=0;
if (!Object.hasOwn(pages,route))route='home';
const checked=new Set(),logs=new Map(),cache=new Map();
const prefs={dark:read('dark',false),fold:read('fold',false),ai:read('ai',false),compact:read('compact',false),chart:read('chart',true),recent:read('recent',true)};
const stats={calls:0,served:0,hits:0,ms:[],usage:[]};
let job=null,model=null,timer,loading=false,storageError='';
const archiveLink='https://passive-scan-report-archive.dhwns5285.chatgpt.site';
function sample(){
  return [162500,158400,153220,148190,141880,136300,133750,131700,128000,123220,118250,110100].map((unique,i)=>{
    const recorded=Math.round(unique*[.968,.951,.957,.922,.944,.917,.899,.908,.926,.887,.901,.865][i]);
    return {id:'demo'+i,date:new Date(Date.UTC(2026,11,26-i*2,1,30)).toISOString(),run:String(128-i),
      title:'데이터 품질 보고서 #'+(128-i),stage:'final',mode:'full',group:'demo',
      total:unique+27500-i*390,unique,duplicates:27500-i*390,recorded,warnings:[],tags:[],note:'',folder:'예시',state:i?'done':'reading',star:i===0,owner:'',trash:false};
  });
}
function toast(message,delay=3800){
  $('toast').textContent=message;$('toast').hidden=false;clearTimeout(timer);
  timer=setTimeout(()=>$('toast').hidden=true,delay);
}
function alertBox(heading,body){
  $('modal').innerHTML=`<div class="row"><h2 id="dialogtitle">${esc(heading)}</h2>${ib('close','닫기','close')}</div><p class="pre">${esc(body)}</p>`;
  if(!$('modal').open)$('modal').showModal();
}
function fail(err){if($('modal').open && $('formerror'))$('formerror').textContent=err.message;else toast(err.message||String(err),7000);}
function refreshSelection(){
  live=records.filter(r=>!r.trash);
  curr=live.find(r=>r.id===selected)||live[0];
  selected=curr?.id||'';
  const earlier=live.filter(r=>r.date<curr.date);
  prior=live.find(r=>r.id===base && r.id!==selected)||earlier.find(r=>!Metrics.reason(curr,r))||earlier[0]||live.find(r=>r.id!==selected);
  if(!example && selected)save('current',selected);
}
async function load(){
  records=example?sample():await Shelf.load();
  records.sort((a,b)=>b.date.localeCompare(a.date)||Number(b.stage==='final')-Number(a.stage==='final'));
  refreshSelection();
}
function navigate(where){
  if(!Object.hasOwn(pages,where))return;
  route=where;save('page',where);render();window.scrollTo(0,0);$('content').focus({preventScroll:true});
}
function picker(id,rows,chosen,caption) {
  return `<select aria-label="${caption}" id="${id}" ${!rows.length?'disabled':''}>${rows.length?rows.map(r=>option(r.id,label(r),chosen?.id)).join(''):option('','비교할 보고서 없음','')}</select>`;
}
function render(){
  document.documentElement.dataset.theme=prefs.dark?'dark':'light';
  document.body.classList.toggle('fold',prefs.fold);
  document.body.classList.toggle('dense',prefs.compact);
  $('nav').innerHTML=Object.entries(pages).map(([key,v])=>button('nav',v,key,key===route?'active':'',key)).join('');
  $('nav').querySelector('.active').setAttribute('aria-current','page');
  $('foot').innerHTML=`<a href="${archiveLink}" target="_blank" rel="noopener noreferrer">${icon('ext',16)}<span>기존 보고서 보관함</span></a>${button('fold',prefs.fold?'메뉴 펼치기':'메뉴 접기','fold')}`;
  $('top').innerHTML=`<div class="line"><b class="mobile-title">보고서 센터</b><span class="desk">보고서 센터</span><span class="desk slash">/</span><strong class="desk">${pages[route]}</strong>${example?button('exit','예시 종료','close','sample'):'<span class="chip local"><i></i>로컬</span>'}</div><div class="line">${ib('theme',prefs.dark?'밝은 화면':'어두운 화면',prefs.dark?'sun':'moon')}${button('import',loading?'읽는 중':'가져오기','plus','primary')}</div>`;
  const context=curr && !['box','settings','manage'].includes(route);
  const h=`<div class="heading"><div><h1>${pages[route]}</h1>${context?`<div class="line meta">${source(curr)}${example?'<b class="demo">예시 데이터</b>':''}</div>`:''}</div>
    ${context?`<div class="line pick">${picker('current',live,curr,'현재 보고서')}${example?'':ib('edit','메모 및 분류','edit',selected)}${!example&&route==='home'?Governance.act('link','조치 연결','','small','plus'):''}</div>`:''}</div>`;
  const issue=storageError?`<p class="warning">${esc(storageError)}</p>`:'';
  const note=context && curr.warnings.length?`<p class="warning">${curr.warnings.map(esc).join(' ')}</p>`:'';
  let body;
  if(route==='manage')body=Management.view();
  else if(route==='settings')body=settings();
  else if(route==='box' && records.length)body=archive();
  else if(!curr)body=empty();
  else if(route==='home')body=home();
  else if(route==='chart')body=historyPanel();
  else body=assistant();
  $('content').innerHTML=h+issue+note+body;
  if($('rows'))paintRows();
  if($('messages'))paintMessages();
}
function empty(){
  if(records.length)return `<section class="panel welcome"><h2>모든 보고서가 휴지통에 있습니다</h2>${button('bin','휴지통 열기','box','primary')}</section>`;
  return `<section class="panel welcome"><div class="mark">${icon('layers',32)}</div><h2>보고서의 변화를 한눈에 확인하세요</h2>
  <p>HTML 보고서, 구성품 명세 또는 백업 파일을 이곳에 놓으세요.<br>보고서 요약과 직접 등록한 기록을 이 브라우저에 보관합니다.</p>
  <div class="line center">${button('import','파일 선택','plus','primary')}${button('nav','보안 관리','manage','','manage')}${button('demo','예시 둘러보기','chart')}</div></section>
  <div class="empty-grid">${[['file','보고서 열기','요약이 포함된 형식 2 HTML을 지원합니다. 여러 파일을 함께 선택할 수 있습니다.'],['chart','이력 비교','같은 기준으로 집계된 최종 보고서 두 건을 선택해 변화량을 확인하세요.'],['chat','집계에 질문','건수와 비율은 바로 계산합니다. 로컬 AI 요약은 설정에서 선택할 수 있습니다.']].map(([i,t,d])=>`<article class="panel">${icon(i,22)}<h3>${t}</h3><p>${d}</p></article>`).join('')}</div>
  <a class="old" href="${archiveLink}" target="_blank" rel="noopener noreferrer">기존 보고서 보관함 열기 ${icon('ext',15)}</a>`;
}
