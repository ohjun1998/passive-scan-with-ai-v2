'use strict';
function settings(){
  const toggle=(id,label,desc,disabled=false)=>`<label class="setting"><span><b>${label}</b><small>${desc}</small></span><input type="checkbox" role="switch" data-pref="${id}" ${prefs[id]?'checked':''} ${disabled?'disabled':''}></label>`;
  const times=stats.ms, sum=k=>number(stats.usage.reduce((n,i)=>n+i[k],0));
  const usage=stats.usage.length?sum('inputTokens')+' / '+sum('outputTokens'):'제공 기록 없음';
  return `<div class="two"><div class="stack"><section class="panel"><h2>화면 설정</h2>
    ${toggle('dark','다크 모드','이 브라우저에 표시 방식을 저장합니다.')}
    ${toggle('chart','그래프 표시','종합 현황에서 기록 추이와 기록률을 확인합니다.')}
    ${toggle('recent','최근 보고서 표시','종합 현황에서 최근 다섯 건을 보여 줍니다.')}
    ${toggle('compact','간결한 목록','표의 행 간격을 줄입니다.')}
    ${toggle('fold','메뉴 접기','넓은 화면에서 아이콘만 표시합니다.')}</section>
    <section class="panel"><h2>로컬 보관함</h2>
    <p>브라우저와 포트에 따라 보관함이 구분됩니다. 브라우저 데이터를 지우기 전에 백업하세요. 복원할 때는 가져오기에서 JSON을 선택합니다.</p>
    <div class="row sub">${example?'예시 모드':'저장된 요약 · 휴지통 포함'} <b>${example?'—':number(records.length)+'건'}</b></div>
    <div class="row sub">보고서 요약과 메모의 JSON 크기 <b>${example?'—':number(Math.ceil(new Blob([JSON.stringify(records)]).size/1024))+' KB'}</b></div>
    ${!example&&records.length?button('backup-all','보고서 전체 백업','download','small'):''}</section></div>
    <div class="stack"><section class="panel"><h2>로컬 모델</h2>
    ${toggle('ai','필요할 때만 AI 요약 사용',session?'집계 도우미와 업무 보고에서 직접 요청할 때만 모델을 호출합니다.':'Python 로컬 뷰어에서 사용할 수 있습니다.',!session)}
    <p>${model?esc(model.model)+' · '+(model.connected?'포트 연결됨':'포트 응답 없음'):'기존 Halogen 설정을 사용합니다.'}</p>
    ${session?button('check','연결 확인','check','small'):''}
    <p class="minor">연결 확인은 로컬 포트의 응답만 확인합니다. 모델의 실제 답변 여부는 요약을 요청하면 확인할 수 있습니다.</p></section>
    <section class="panel"><h2>이 탭의 사용량</h2>
    ${[['내부 계산 응답',stats.served+'회'],['로컬 요약 요청',stats.calls+'회'],['저장된 요약 재사용',stats.hits+'회'],['평균 / 최장 응답',times.length?(times.reduce((a,b)=>a+b)/times.length/1000).toFixed(1)+'초 / '+(Math.max(...times)/1000).toFixed(1)+'초':'—'],['입력 / 출력 토큰',usage]].map(([k,v])=>`<div class="row sub">${k}<b>${v}</b></div>`).join('')}
    <p class="minor">토큰 수는 사용량을 반환한 완료 요청만 합산합니다.</p>${button('clear','요약 캐시 비우기','','small')}</section></div></div>`;
}

async function click(el){
  const a=el.dataset.do,v=el.dataset.v,r=records.find(x=>x.id===v);
  if (a.startsWith('mg-')) return Management.action(a.slice(3),v);
  switch(a){
    case 'nav':navigate(v);break;
    case 'import':if(!loading)$('files').click();break;
    case 'close':$('modal').close();break;
    case 'demo':example=true;selected=base='';await load();navigate('home');break;
    case 'exit':example=false;selected=base='';records=[];refreshSelection();await load();navigate('home');break;
    case 'theme':case 'fold':{
      const k=a==='theme'?'dark':'fold';prefs[k]=!prefs[k];save(k,prefs[k]);render();break;
    }
    case 'days':days=+v;render();break;
    case 'select':selected=v;base='';refreshSelection();navigate('home');break;
    case 'switch':if(prior){base=selected;selected=prior.id;refreshSelection();render();}break;
    case 'bin':category='trash';filter=folder='';navigate('box');break;
    case 'cat':category=v;page=0;checked.clear();render();break;
    case 'star':case 'trash':{
      if(example||!r)return;
      await Shelf.edit(v,{[a]:!r[a]});checked.delete(v);await load();render();
      if(a==='trash')toast(r.trash?'복원했습니다.':'휴지통으로 옮겼습니다.');break;
    }
    case 'next':case 'prev':page+=a==='next'?1:-1;paintRows();break;
    case 'edit':if(!example&&r)editDialog(r);break;
    case 'uncheck':checked.clear();paintRows();break;
    case 'backup':case 'backup-all':{
      if(example)return;
      const ids=a==='backup'&&checked.size?checked:null;
      const json=await Shelf.backup(ids);
      download(json,'Report_Center_Backup.json','application/json');break;
    }
    case 'csv':case 'csv-compare':{
      const rows=a==='csv'?shown:[prior,curr].filter(Boolean);
      if(!rows.length)return toast('내보낼 집계가 없습니다.');
      download(Insights.csv(rows),'Report_Center_Metrics.csv','text/csv;charset=utf-8');break;
    }
    case 'ask':ask(v);break;
    case 'ai':await narrate(v);break;
    case 'cancel':stop();break;
    case 'clear':cache.clear();Management.clearDraft();toast('저장된 요약을 비웠습니다.');break;
    case 'flag':{
      const m=logs.get(selected)[+v];m.flag=!m.flag;paintMessages();break;
    }
    case 'check':
      el.disabled=true;
      try{model=await (await api('status',{})).json();if(route==='settings')render();}
      finally{el.disabled=false;}
      break;
  }
}
document.addEventListener('click',e=>{
  const b=e.target.closest('[data-do]');
  if(b)click(b).catch(fail);
});
document.addEventListener('submit',e=>{
  e.preventDefault();
  if(e.target.id==='ask-form'){
    const q=$('question').value.trim();if(q)ask(q);$('question').value='';return;
  }
  if(e.target.id==='edit-form'){
    const data=Object.fromEntries(new FormData(e.target));
    data.tags=data.tags.split(',').map(t=>t.trim()).filter(Boolean);
    Shelf.edit(e.target.dataset.id,data).then(async()=>{
      $('modal').close();await load();render();toast('메모와 분류를 저장했습니다.');
    }).catch(fail);
  }
});
document.addEventListener('change',e=>{
  const t=e.target;
  if(t.id==='files'){
    const files=Array.from(t.files);t.value='';importFiles(files).catch(fail);
  }else if(t.id==='current'||t.id==='second'){
    selected=t.value;base=t.id==='second'&&prior?.id!==selected?prior?.id:'';refreshSelection();render();
  }else if(t.id==='base'){
    base=t.value;refreshSelection();render();
  }else if(t.id==='metric'){
    metric=t.value;render();
  }else if(t.id==='folder'){
    folder=t.value;page=0;checked.clear();paintRows();
  }else if(t.id==='all'||t.classList.contains('pick-row')){
    const ids=t.id==='all'?shown.slice(page*size,page*size+size).map(r=>r.id):[t.value];
    ids.forEach(id=>t.checked?checked.add(id):checked.delete(id));paintRows();
  }else if(t.dataset.pref){
    const k=t.dataset.pref;prefs[k]=t.checked;save(k,t.checked);
    if(k==='ai'&&!prefs.ai)stop();
    render();
  }
});
document.addEventListener('input',e=>{
  if(e.target.id==='query'){filter=e.target.value;page=0;checked.clear();paintRows();}
});
window.addEventListener('dragover',e=>{e.preventDefault();});
window.addEventListener('drop',e=>{
  e.preventDefault();
  if(!$('modal').open)importFiles(Array.from(e.dataTransfer.files)).catch(fail);
});
window.addEventListener('pagehide',()=>{
  if(job)fetch('/cancel',{method:'POST',headers:{'Content-Type':'application/json','X-Report-Center':session},
    body:JSON.stringify({job:job.id}),keepalive:true}).catch(()=>{});
});
load().catch(e=>{storageError=e.message;}).finally(render);
