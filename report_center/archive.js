'use strict';

function archive(){
  const folders=[...new Set(records.map(r=>r.folder).filter(Boolean))].sort();
  if(!folders.includes(folder))folder='';
  return `<section class="panel"><div class="row wrap"><div class="segments">${[['all','전체'],['star','즐겨찾기'],['reading','검토 중'],['done','완료'],['trash','휴지통']].map(([v,t])=>button('cat',t,'',category===v?'on':'',v)).join('')}</div>
  <div class="line"><input type="search" value="${esc(filter)}" id="query" aria-label="보고서 검색" placeholder="제목, 실행 번호, 태그, 메모">
  <select id="folder" aria-label="폴더 선택">${option('','모든 폴더',folder)+folders.map(f=>option(f,f,folder)).join('')}</select></div></div>
  <div id="rows"></div></section>
  <div class="row wrap"><p class="minor">이 브라우저에 저장한 요약과 메모입니다. 가져오기를 눌러 백업 JSON을 복원할 수 있습니다.</p>
  <a href="${archiveLink}" class="old" target="_blank" rel="noopener noreferrer">기존 보고서 보관함 ${icon('ext',15)}</a></div>`;
}
const size=25;
function paintRows(){
  const q=filter.toLowerCase().trim();
  shown=records.filter(r=>(category==='trash' ? r.trash : !r.trash && (category==='all'||(category==='star'?r.star:r.state===category))) &&
    (!folder||r.folder===folder) && (!q||[title(r),r.run,r.folder,...r.tags,r.note,r.owner].join(' ').toLowerCase().includes(q)));
  const count=Math.max(1,Math.ceil(shown.length/size));
  page=Math.max(0,Math.min(page,count-1));
  const data=shown.slice(page*size,page*size+size);
  const checkAll=data.length&&data.every(r=>checked.has(r.id));
  const text=checked.size?checked.size+'건 백업':'보고서 전체 백업';
  $('rows').innerHTML=`<div class="row wrap bar"><b>${number(shown.length)}건</b><div class="line">
    ${checked.size?button('uncheck','선택 해제','','small'):''}${button('csv','검색 결과 CSV','download','small')}${example?'':button('backup',text,'box','small')}</div></div>
    <div class="scroll"><table><thead><tr>${example?'':`<th><input type="checkbox" id="all" aria-label="현재 페이지 선택" ${checkAll?'checked':''}></th>`}
    <th>보고서</th><th>생성 시각</th><th>판본</th><th>기록률</th><th>상태</th><th>관리</th></tr></thead><tbody>${data.map(r=>`<tr>
      ${example?'':`<td><input type="checkbox" class="pick-row" aria-label="${esc(r.title)} 선택" value="${r.id}" ${checked.has(r.id)?'checked':''}></td>`}
      <td><div class="line">${example||r.trash?'':ib('star',r.star?'즐겨찾기 해제':'즐겨찾기','star',r.id,r.star?'marked':'')}${r.trash?esc(title(r)):button('select',title(r),'','text-btn',r.id)}</div>
      <small class="minor tags">${[r.folder,...r.tags.map(t=>'#'+t),r.owner].filter(Boolean).map(esc).join(' · ')}</small></td>
      <td>${date(r)}</td><td>${stages[r.stage]}</td><td>${format('rate',Metrics.values(r).rate)}</td>
      <td><span class="chip ${r.state}">${states[r.state]}</span></td>
      <td>${example?'예시':r.trash?button('trash','복원','back','small',r.id):ib('edit','메모 및 분류','edit',r.id)+ib('trash','휴지통으로','trash',r.id)}</td></tr>`).join('')}
    </tbody></table></div>${data.length?'':'<p class="muted">일치하는 보고서가 없습니다.</p>'}
    <div class="line center bar">${page?ib('prev','이전 페이지','back'):''}${page+1} / ${count}${page+1<count?ib('next','다음 페이지','arrow'):''}</div>`;
}
function editDialog(r){
  const field=(k,n,max)=>`<label>${n}<input name="${k}" value="${esc(r[k])}" maxlength="${max}" ${k==='title'?'required':''}></label>`;
  $('modal').innerHTML=`<form id="edit-form" data-id="${r.id}"><div class="row"><h2 id="dialogtitle">메모 및 분류</h2>${ib('close','닫기','close')}</div>
    ${field('title','제목',160)}<div class="two">${field('folder','폴더',80)}${field('owner','담당자',80)}</div>
    <label>태그 · 쉼표로 구분, 최대 8개<input name="tags" value="${esc(r.tags.join(', '))}" maxlength="340"></label>
    <label>검토 상태<select name="state">${Object.entries(states).map(([k,v])=>option(k,v,r.state)).join('')}</select></label>
    <label>메모<textarea name="note" rows="6" maxlength="10000">${esc(r.note)}</textarea></label>
    <div id="formerror" role="alert"></div><button class="primary" type="submit">저장하기</button></form>`;
  $('modal').showModal();
}
function download(data,name,mime){
  const blob=new Blob([data],{type:mime}),link=document.createElement('a');
  link.href=URL.createObjectURL(blob);link.download=(example?'example-':'')+name;
  link.click();setTimeout(()=>URL.revokeObjectURL(link.href),15000);
}
async function readHeader(file){
  if(!window.Worker)return Metrics.read(file);
  const code=$('metrics').textContent+'\nonmessage=async event=>{try{postMessage({items:await Metrics.read(event.data)})}catch(e){postMessage({error:e.message})}}';
  const url=URL.createObjectURL(new Blob([code],{type:'text/javascript'}));
  let worker;
  try{
    worker=new Worker(url);
    return await new Promise((resolve,reject)=>{
      worker.onmessage=({data})=>data.error?reject(Error(data.error)):resolve(data.items);
      worker.onerror=()=>reject(Error('요약 읽기에 실패했습니다. 브라우저에서 로컬 작업을 허용해 주세요.'));
      worker.postMessage(file);
    });
  }finally{worker?.terminate();URL.revokeObjectURL(url);}
}
async function importFiles(files){
  if(loading||!files.length)return;
  loading=true;
  document.querySelectorAll('[data-do=import]').forEach(el=>el.disabled=true);
  const errors=[],management=[];
  let added=0, processed=0,first='';
  try{
    for(const [i,file] of files.entries()){
      toast(`불러오는 중 · ${i+1} / ${files.length}`,60000);
      try{
        if(/\.json$/i.test(file.name)){
          if(file.size>128*1024*1024)throw Error('JSON 파일은 128MiB까지 불러올 수 있습니다.');
          const raw=await file.text();
          let data;
          try { data=JSON.parse(raw); }
          catch { throw Error('JSON을 읽을 수 없습니다. 파일 형식과 저장 상태를 확인하세요.'); }
          if (data?.format!=='report-center-3') {
            management.push(await Management.importData(data,file.name));
            continue;
          }
          added+=await Shelf.restore(raw);
        }else{
          const rows=await readHeader(file);
          added+=await Shelf.add(rows);
          if(!first)first=rows[0].id;
        }
        processed++;
      }catch(error){errors.push(file.name+' · '+error.message);}
    }
    if(processed){
      if(example)selected='';
      example=false;base='';checked.clear();category='all';folder=filter='';page=0;
      selected=first;
      await load();loading=false;navigate(curr?'home':'box');
    }
    loading=false;
    if (management.length) {
      if (example) {
        example=false;
        await load();
      }
      await Management.finishImports(management.at(-1).tab);
    }
    const results=management.map(item=>item.message);
    if(processed) results.unshift(`보고서 파일 ${processed}개 처리 · 새 요약 ${added}건 저장`);
    const done=results.join(' · ') || '가져온 자료가 없습니다.';
    toast(done+(processed&&!added?' · 기존 항목은 유지했습니다.':''));
    if(errors.length)alertBox('가져오기 결과',done+'\n\n'+errors.join('\n'));
  }finally{
    loading=false;
    document.querySelectorAll('[data-do=import]').forEach(el=>el.disabled=false);
  }
}
