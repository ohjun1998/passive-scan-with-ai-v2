// Presentation helpers shared by the management screens and printable report.
(() => {
  'use strict';
  const states = {
    ticket: {open:'접수', working:'조치 중', verify:'검토 대기', closed:'완료'},
    control: {pending:'미평가', pass:'충족', fail:'미충족', na:'해당 없음'}
  };
  const captions = {
    title:'제목', owner:'담당자', ref:'관리 번호', status:'상태', score:'CVSS',
    due:'조치 기한', opened:'등록일', closedOn:'완료일', patch:'패치 및 조치 내역',
    evidence:'근거', note:'메모', reportId:'연결 보고서', framework:'기준'
  };
  const grades = {critical:'심각',high:'높음',medium:'중간',low:'낮음',none:'없음',unscored:'미입력'};
  const pct = value => value == null ? '—' : number(Math.round(value * 10) / 10) + '%';
  const count = value => number(value) + '건';
  const day = value => value == null ? '—' : number(Math.round(value * 10) / 10) + '일';

  function act(action, text, value = '', className = '', symbol = '') {
    return button('mg-' + action, text, symbol, className, value);
  }
  function columns(headings, rows, message = '표시할 항목이 없습니다.') {
    if (!rows.length) return `<p class="mg-empty">${esc(message)}</p>`;
    return `<div class="scroll"><table class="mg-table">
      <thead><tr>${headings.map(h => '<th scope="col">' + esc(h) + '</th>').join('')}</tr></thead>
      <tbody>${rows.map(cells => '<tr>' + cells.map((value,i) => '<td data-field="' + esc(headings[i]) + '">' + value + '</td>').join('') + '</tr>').join('')}</tbody>
    </table></div>`;
  }
  function status(kind, value) {
    const tone = {closed:'done', pass:'done', verify:'reading', working:'reading', fail:'mg-red'};
    return `<span class="chip ${tone[value] || ''}">${esc(states[kind][value])}</span>`;
  }
  function isOverdue(r, today) {
    return Boolean(r.status !== 'closed' && r.due && r.due < today);
  }
  function indicators(stats) {
    const cards = [
      ['미완료',count(stats.total - stats.closed),`전체 ${count(stats.total)} · 완료 ${count(stats.closed)}`],
      ['기한 초과',count(stats.overdue),'오늘이 기한인 항목은 제외'],
      ['조치 완료율',pct(stats.closureRate),'평균 소요 ' + day(stats.averageDays)],
      ['기준 충족률',pct(stats.assessed ? 100 * stats.passed / stats.assessed : null),
        `평가 ${count(stats.assessed)} 중 ${count(stats.passed)} 충족`]
    ];
    return `<div class="cards mg-cards">${cards.map(([name,value,note])=>`
      <article class="panel kpi"><b>${name}</b><div class="num">${value}</div>
      <div class="minor">${note}</div></article>`).join('')}</div>`;
  }
  function monthly(stats) {
    const months = Ledger.monthlyTrend(stats.months).reverse();
    const limit = 12;
    const lines = months.slice(0,limit).map(m=>[m.month, number(m.opened), number(m.closed), number(m.reopened), number(m.outstanding), pct(m.rate)]);
    return `<article class="panel mg-months"><div class="row"><h2>월별 조치 이력</h2>
      ${months.length ? act('monthly','CSV','','small','download') : ''}</div>
      ${columns(['월','접수','완료','재개','미완료','누적 완료율'],lines,'조치 항목을 등록하면 월별 기록이 표시됩니다.')}
      <p class="minor">활동이 있었던 최근 12개월입니다. 미완료 건수와 누적 완료율은 해당 월말까지의 재개 건을 반영합니다. 이번 달은 오늘까지 집계합니다.</p>
    </article>`;
  }
  function bands(stats) {
    const bars = Object.entries(grades).map(([key,text]) => {
      const n = stats.bands[key];
      const percent = stats.total ? 100*n/stats.total : 0;
      return `<div class="mg-grade"><span>${text}</span><div aria-hidden="true"><i class="${key}" style="width:${percent}%"></i></div><b>${count(n)}</b></div>`;
    });
    return `<article class="panel"><h2>CVSS 등급별 분포</h2>${bars.join('')}
      <p class="minor">완료 항목을 포함한 전체 조치 건수입니다. 미입력과 0점을 구분합니다.</p></article>`;
  }
  function dashboard(tickets, controls, stats, today, demo) {
    const queue = tickets.filter(t=>t.status !== 'closed').sort((a,b)=>
      (a.due || '9999-12-31').localeCompare(b.due || '9999-12-31') || a.opened.localeCompare(b.opened));
    const shortcuts = [
      ['overdue','기한 초과',stats.overdue], ['soon','7일 이내 마감',queue.filter(t=>t.due && t.due >= today && Date.parse(t.due)-Date.parse(today)<=7*86400000).length],
      ['verify','검토 대기',stats.awaiting], ['unassigned','담당자 미지정',stats.unassigned],
      ['missing','기한 미지정',queue.filter(t=>!t.due).length], ['fail','기준 미충족',stats.assessed-stats.passed]
    ];
    const rows = queue.slice(0,6).map(t=>[
      act('edit',t.title,t.id,'text-btn'), status('ticket',t.status), esc(t.owner||'미지정'),
      `<span class="${isOverdue(t,today)?'mg-late':''}">${t.due || '미지정'}${isOverdue(t,today)?' · 초과':''}</span>`
    ]);
    const starter = !tickets.length && !controls.length ?
      `<section class="panel mg-get-started"><div><h2>첫 번째 조치 기록을 등록하세요</h2>
      <p>확인된 항목의 담당자, 패치 내역과 완료 근거를 한곳에 기록합니다.</p></div>
      ${act('new','조치 등록','ticket','primary','plus')}</section>`:'';
    const actions = demo || starter ? '' : act('new','조치 등록','ticket','primary','plus');
    return starter + indicators(stats) + `<div class="mg-split">
      <article class="panel mg-due"><div class="row wrap"><h2>조치 기한</h2>${actions}</div>
      ${columns(['제목','상태','담당자','기한'], rows,'미완료 항목이 없습니다.')}
      ${act('jump','조치 대장 열기','all','link','arrow')}</article>
      <article class="panel"><h2>확인할 업무</h2>
      ${shortcuts.map(([key,name,n])=>`<button class="mg-filter" data-do="mg-jump" data-v="${key}">
        <span>${name}</span><strong>${count(n)} ${icon('arrow',14)}</strong></button>`).join('')}</article>
      ${monthly(stats)}${bands(stats)}
    </div>`;
  }

  function facts(stats) {
    const result = {style:'management'};
    for (const k of ['total','closed','overdue','unassigned','awaiting','reopened','highOpen','assessed','passed']) result[k]=stats[k];
    return result;
  }
  function memo(stats, today) {
    const lines=[`보안 조치 현황 · ${today} KST`,
      stats.total ? `전체 ${count(stats.total)} 중 ${count(stats.closed)}을 완료했습니다. 남은 항목은 ${count(stats.total - stats.closed)}이며 이 중 ${count(stats.overdue)}이 기한을 넘겼습니다.` : '등록된 조치 항목이 없습니다.'];
    if (stats.closed) lines.push(`등록부터 최종 완료까지 평균 ${day(stats.averageDays)}이 걸렸습니다.`);
    if (stats.reopened) lines.push(`완료 후 다시 연 항목은 ${count(stats.reopened)}으로, 한 번이라도 완료한 항목의 ${pct(stats.reopenRate)}입니다.`);
    if (stats.assessed) lines.push(`평가한 기준 ${count(stats.assessed)} 중 ${count(stats.passed)}을 충족했습니다.`);
    const tasks=[];
    if (stats.overdue) tasks.push('기한을 초과한 항목의 변경 사유와 새 완료 예정일을 기록하세요.');
    if (stats.unassigned) tasks.push(`담당자가 없는 ${count(stats.unassigned)}에 담당자를 배정하세요.`);
    if (stats.awaiting) tasks.push(`검토 대기 ${count(stats.awaiting)}의 완료 근거를 확인하세요.`);
    if (stats.assessed>stats.passed) tasks.push('미충족 기준에 개선 계획과 책임자를 기록하세요.');
    return lines.join('\n')+(tasks.length?'\n\n후속 업무\n'+tasks.map(s=>'• '+s).join('\n'):'');
  }
  function brief(stats, today, ai, demo) {
    const summaries = [
      ['완료 후 재개',count(stats.reopened)], ['재개율',pct(stats.reopenRate)],
      ['미완료 중 CVSS 7점 이상',count(stats.highOpen)], ['담당자 미지정',count(stats.unassigned)],
      ['검토 대기',count(stats.awaiting)], ['기준 미충족',count(stats.assessed-stats.passed)]
    ];
    const canUseModel = session && prefs.ai && !demo && (stats.total || stats.assessed);
    const model = canUseModel ? act('narrate','로컬 AI로 보고 문안 작성','','small','chat')
      : !session?'Python 뷰어에서 로컬 AI 요약을 사용할 수 있습니다.'
      : demo?'예시 데이터로 계산한 보고서입니다.'
      : !prefs.ai?button('nav','로컬 AI 설정','settings','link','settings'):'집계할 기록을 먼저 등록하세요.';
    return indicators(stats)+`<div class="mg-split">
      <section class="panel"><div class="row wrap"><h2>경영진 보고 초안</h2><div class="line">
      ${act('text','텍스트 저장','','small','download')}${act('print','인쇄 · PDF','','small')}</div></div>
      <p class="pre">${esc(memo(stats,today))}</p>
      <hr><div class="mg-noprint">${model} ${button('cancel','취소','close','small mg-stop')}</div>
      <div id="mg-narrative" class="pre" role="status">${esc(ai)}</div>
      <p class="minor">재개율은 한 번 이상 완료한 항목 중 다시 열린 항목의 비율입니다. 미평가와 해당 없음은 기준 충족률에서 제외합니다.</p></section>
      <section class="panel"><h2>집계 근거</h2>
      ${summaries.map(([k,v])=>`<div class="row sub">${k}<b>${v}</b></div>`).join('')}
      <p class="minor">조치 대장과 준수 기준 전체 · 보관 처리한 항목 제외</p></section>
      ${monthly(stats)}${bands(stats)}</div>`;
  }
  function exportCSV(name, rows) {
    const field = v => {
      let text = String(v ?? '');
      if (/^\s*[=+\-@]/.test(text)) text = "'" + text;
      return '"' + text.replaceAll('"','""') + '"';
    };
    download('\ufeff'+rows.map(row=>row.map(field).join(',')).join('\r\n'),name+'.csv','text/csv;charset=utf-8');
  }
  globalThis.Governance=Object.freeze({
    states,captions,act,columns,status,isOverdue,dashboard,facts,memo,brief,exportCSV
  });
})();
