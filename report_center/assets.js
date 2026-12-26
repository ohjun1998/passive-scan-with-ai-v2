/* Compare two user-provided office registers by exact internal ID only. */
(() => {
  'use strict';
  const sources = {registry:'사내 대장', release:'배포 대장'};
  const labels = {
    total:'전체 ID', matched:'양쪽 등록', missingRegistry:'사내 대장 누락',
    missingRelease:'배포 대장 누락', unassigned:'담당자 미지정', duplicate:'중복 ID',
    conflict:'내용 불일치', clean:'일치'
  };
  const headers = new Set(['ID\tname','ID\tname\towner','ID\t서비스명','ID\t서비스명\t담당자']);
  const pageSize = 25;

  function parse(text, key) {
    const source = sources[key];
    if (typeof text !== 'string' || text.length > 600000)
      throw Error(source+'에는 60만 자 이하의 텍스트를 넣어 주세요.');
    const entries = new Map();
    let count = 0;
    for (const [index,line] of text.split(/\r\n?|\n/).entries()) {
      if (line === '') continue;
      const fields = line.split(line.includes('\t') ? '\t' : ',');
      if (index === 0 && headers.has(fields.join('\t'))) continue;
      const failRow = message => { throw Error(source+' '+(index+1)+'행 · '+message); };
      if (++count > 2000) failRow('대장마다 자료는 최대 2,000행까지 넣을 수 있습니다.');
      if (fields.length !== 2 && fields.length !== 3)
        failRow('ID와 서비스명, 선택 항목인 담당자를 탭이나 쉼표로 구분해 주세요.');
      const [id,name,owner=''] = fields;
      if (!/^[A-Za-z0-9_-]{1,64}$/.test(id))
        failRow('ID는 영문, 숫자, 밑줄, 붙임표만 사용해 1~64자로 입력하세요.');
      if (!name.trim() || name.length > 120 || owner.length > 80)
        failRow('서비스명은 필수이며 최대 120자, 담당자는 최대 80자입니다.');
      if (/[\x00-\x1f\x7f]/.test(name+owner)) failRow('표시할 수 없는 문자가 있습니다.');
      if (!entries.has(id)) entries.set(id,[]);
      entries.get(id).push({line:index+1,name:name.trim(),owner:owner.trim()});
    }
    return entries;
  }

  function read(data) {
    if (!data || typeof data !== 'object' || Array.isArray(data) || Object.keys(data).length !== 2 ||
        !Object.hasOwn(data,'registry') || !Object.hasOwn(data,'release'))
      throw Error('사내 대장과 배포 대장 두 항목을 확인하세요.');
    return [parse(data.registry,'registry'),parse(data.release,'release')];
  }

  function validate(data) {
    read(data);
    return {registry:data.registry,release:data.release};
  }

  function compare(data) {
    const [registry,release] = read(data);
    const ids = new Set([...registry.keys(), ...release.keys()]);
    const counts = Object.fromEntries(Object.keys(labels).map(key=>[key,0]));
    Object.assign(counts,{registry:registry.size,release:release.size,total:ids.size});
    const rows = [];
    for (const id of ids) {
      const left=registry.get(id)||[], right=release.get(id)||[], entries=[...left,...right];
      const issues=[];
      if (!left.length) issues.push('missingRegistry');
      if (!right.length) issues.push('missingRelease');
      if (left.length && right.length) counts.matched++;
      if (left.some(entry=>!entry.owner)) issues.push('unassigned');
      if (left.length>1 || right.length>1) issues.push('duplicate');
      if (new Set(entries.map(entry=>entry.name)).size>1 ||
          new Set(entries.map(entry=>entry.owner).filter(Boolean)).size>1) issues.push('conflict');
      if (!issues.length) counts.clean++;
      for (const issue of issues) counts[issue]++;
      rows.push({id,registry:left,release:right,issues});
    }
    return {rows,counts};
  }

  function column(entries) {
    const text = entry => '<div>'+esc(entry.name)+' <small>· '+esc(entry.owner||'담당자 정보 없음')+
      ' · '+entry.line+'행</small></div>';
    if (!entries.length) return '—';
    if (entries.length===1) return text(entries[0]);
    return '<details><summary>'+entries.length+'행 · '+esc(entries[0].name)+'</summary>'+
      entries.map(text).join('')+'</details>';
  }

  function subset(result,kind,query) {
    const q=query.trim().toLowerCase();
    return result.rows.filter(row=>{
      if (kind==='clean' && row.issues.length) return false;
      if (kind==='matched' && (!row.registry.length||!row.release.length)) return false;
      if (!['total','clean','matched'].includes(kind) && !row.issues.includes(kind)) return false;
      return !q || row.id.toLowerCase().includes(q) || [...row.registry,...row.release].some(entry=>
        entry.name.toLowerCase().includes(q)||entry.owner.toLowerCase().includes(q));
    });
  }

  function table(items,page) {
    if (!items.length) return '<p class="minor" role="status">표시할 항목이 없습니다.</p>';
    const pages=Math.ceil(items.length/pageSize);
    const cells=items.slice(page*pageSize,(page+1)*pageSize).map(row=>{
      const status=row.issues.map(key=>'<span class="chip reading">'+labels[key]+'</span>').join(' ') ||
        '<span class="chip done">일치</span>';
      return '<tr><td data-field="ID"><b>'+esc(row.id)+'</b></td><td data-field="사내 대장">'+column(row.registry)+'</td><td data-field="배포 대장">'+
        column(row.release)+'</td><td data-field="대조 결과"><span class="tags">'+status+'</span></td></tr>';
    });
    return '<div class="scroll"><table class="mg-table" aria-label="대장 대조 결과"><thead><tr><th>ID</th>'+
      '<th>사내 대장</th><th>배포 대장</th><th>대조 결과</th></tr></thead><tbody>'+cells.join('')+
      '</tbody></table></div><div class="row bar wrap"><span role="status">'+items.length+
      '개 · '+(page+1)+' / '+pages+'쪽</span><div class="line">'+
      '<button type="button" data-assets-page="-1" '+(page===0?'disabled':'')+'>이전</button>'+
      '<button type="button" data-assets-page="1" '+(page+1>=pages?'disabled':'')+'>다음</button></div></div>';
  }

  let current,page;
  function view(data, example) {
    current=compare(data);
    page=0;
    const {counts,rows}=current;
    const fields=Object.entries(sources).map(([key,title])=>{
      const hint=key==='registry'?'APP-207,정산 관리,운영팀':'APP-207,정산 관리';
      return '<label class="stack" style="gap:6px"><b>'+title+' · '+counts[key]+'개 ID</b>'+
        '<textarea rows="6" name="'+key+'" spellcheck="false" placeholder="'+hint+'" '+
        (example?'readonly':'')+'>\n'+esc(data[key])+'</textarea></label>';
    });
    const options=Object.entries(labels).map(([k,title])=>
      '<option value="'+k+'">'+title+' · '+counts[k]+'</option>');
    const chips=Object.entries(labels).filter(([k])=>k!=='total'&&k!=='matched').map(([k,title])=>
      '<span class="chip '+(k==='clean'?'done':counts[k]?'reading':'')+'">'+title+' '+counts[k]+'</span>');
    return '<form id="assets-form" class="panel" data-example="'+Boolean(example)+'">'+
      '<h2>두 대장 대조</h2><p class="minor">대장마다 최대 2,000행입니다. ID, 서비스명, 담당자 순서로 '+
      '엑셀에서 붙여 넣거나 쉼표로 구분하세요. 담당자 열은 생략할 수 있습니다. '+
      '쉼표가 들어간 이름은 탭으로 구분하세요.</p><div class="two">'+fields.join('')+'</div>'+
      '<p class="minor">첫 행은 ID,name,owner 또는 ID,서비스명,담당자 형식의 열 제목을 쓸 수 있습니다. '+
      'ID는 대소문자를 구분하고, 서비스명과 담당자의 양끝 공백만 비교에서 제외합니다.</p>'+
      '<div id="assets-error" role="alert" style="color:var(--alert)"></div>'+
      '<div class="row wrap"><span class="minor" id="assets-note">'+
      (example?'예시 대장은 읽기 전용입니다.':'저장하면 아래 대조 결과도 갱신됩니다.')+'</span>'+
      (example?'':'<button class="primary" type="submit">저장하고 대조</button>')+'</div></form>'+
      '<section class="panel"><div class="row wrap"><h2>'+(example?'예시':'저장한')+' 대조 결과</h2>'+
      '<b>전체 '+counts.total+'개 · 양쪽 등록 '+counts.matched+'개</b></div><div class="line wrap">'+
      chips.join('')+'</div><p class="minor">건수는 고유 ID 기준이며 사유가 겹칠 수 있습니다. '+
      '담당자 미지정은 사내 대장 기준입니다. 같은 ID의 서비스명이나 명시된 담당자가 다르면 내용 불일치로 표시합니다.</p>'+
      '<div class="row wrap bar"><div class="line wrap"><select id="assets-kind" aria-label="대조 결과 필터">'+
      options.join('')+'</select><input type="search" id="assets-search" aria-label="대장 검색" placeholder="ID, 서비스명, 담당자 검색"></div>'+
      '<button type="button" id="assets-export" '+(rows.length?'':'disabled')+'>조회 결과 JSON</button></div>'+
      '<div id="assets-table">'+table(rows,page)+'</div></section>';
  }

  function refresh(delta=0,exporting=false) {
    const lookup=id=>document.getElementById('assets-'+id);
    const items=subset(current,lookup('kind').value,lookup('search').value);
    if (exporting) return download(JSON.stringify(items,null,2),'Register_Comparison.json','application/json');
    page=delta ? Math.max(0,Math.min(page+delta,Math.ceil(items.length/pageSize)-1)) : 0;
    lookup('table').innerHTML=table(items,page);
    lookup('export').disabled=!items.length;
  }

  if (typeof document!=='undefined') {
    document.addEventListener('submit',async event=>{
      const form=event.target;
      if (form.id!=='assets-form') return;
      event.preventDefault();
      if (form.dataset.example==='true' || form.dataset.busy) return;
      const note=form.querySelector('#assets-error');
      note.textContent='';
      try {
        const data=validate(Object.fromEntries(new FormData(form)));
        form.dataset.busy='true';
        form.querySelector('button').disabled=true;
        form.querySelectorAll('textarea').forEach(field=>field.readOnly=true);
        await Management.saveAssets(data);
        toast('두 대장을 저장했습니다.');
      } catch(error) {
        note.textContent=error.message;
        fail(error);
      } finally {
        delete form.dataset.busy;
        form.querySelector('button').disabled=false;
        form.querySelectorAll('textarea').forEach(field=>field.readOnly=false);
      }
    });
    document.addEventListener('input',event=>{
      if (event.target.id==='assets-search') refresh();
      if (event.target.matches('#assets-form textarea')) {
        document.getElementById('assets-error').textContent='';
        document.getElementById('assets-note').textContent='수정 중입니다. 아래에는 저장된 대조 결과가 표시됩니다.';
      }
    });
    document.addEventListener('change',event=>{ if(event.target.id==='assets-kind') refresh(); });
    document.addEventListener('click',event=>{
      const button=event.target.closest('[data-assets-page],#assets-export');
      if (button) refresh(Number(button.dataset.assetsPage||0),button.id==='assets-export');
    });
  }
  globalThis.Registers=Object.freeze({compare,validate,view});
})();
