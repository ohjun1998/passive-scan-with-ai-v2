// Local document selection and comparison. The parent owns imports and archiving.
(() => {
  'use strict';
  const pageSize = 30;
  const names = {added:'추가', removed:'제외', changed:'변경', same:'동일'};
  const fields = ['name','version','supplier','license','ref'];
  const headings = ['구성품','버전','공급자','라이선스','문서 참조'];
  let documents = [], current, previous, difference, demo = false;
  let compare = false, query = '', page = 0, entries = [], filtered = [];

  function control(key, label, cls = 'small', symbol = '', attributes = '') {
    return `<button type="button" data-component="${key}" class="${cls}" ${attributes}>
      ${symbol ? icon(symbol, 16) : ''}${esc(label)}</button>`;
  }
  function picker(key, label, chosen) {
    const options = documents.map(doc => option(doc.id,
      doc.name + ' · ' + date({date:doc.importedAt}) + ' · ' + number(doc.items.length) + '건', chosen.id));
    return `<label>${label}<select id="component-${key}" data-component="${key}">
      ${options.join('')}</select><small>${esc(chosen.format)} · ${number(chosen.items.length)}건</small></label>`;
  }

  function prepare() {
    const values = item => fields.map(key => item?.[key] || '').join(' ');
    if (compare && difference) {
      entries = [
        ...difference.added.map(after => ({type:'added',after})),
        ...difference.removed.map(before => ({type:'removed',before})),
        ...difference.changed.map(row => ({...row,type:'changed'}))
      ];
    } else {
      entries = current.items.map(after => ({after}));
    }
    for (const row of entries) {
      row.search = [names[row.type], values(row.before), values(row.after)].join(' ').toLowerCase();
    }
    page = 0;
  }

  function field(value) {
    return value?.length > 18 ? `<span class="tags">${esc(value)}</span>` : esc(value || '—');
  }
  function display({type, before, after}) {
    if (!type) return fields.map(key => field(after[key]));
    const item = after || before;
    const value = key => {
      if (!before || !after || before[key] === after[key]) return field(item[key]);
      return `<small class="tags">이전 · ${esc(before[key] || '—')}</small>
        <b class="tags">현재 · ${esc(after[key] || '—')}</b>`;
    };
    const tone = type === 'added' ? 'done' : type === 'changed' ? 'reading' : '';
    return [`<span class="chip ${tone}">${names[type]}</span>`, field(item.name),
      value('version'), value('supplier'), value('license')];
  }

  function results() {
    const search = query.trim().normalize('NFC').toLowerCase();
    filtered = search ? entries.filter(row => row.search.includes(search)) : entries;
    const pages = Math.max(1, Math.ceil(filtered.length/pageSize));
    page = Math.min(Math.max(page, 0), pages - 1);
    const slice = filtered.slice(page * pageSize, (page + 1) * pageSize);
    const columns = compare ? ['구분', ...headings.slice(0,4)] : headings;
    const message = search ? '검색어와 일치하는 항목이 없습니다.' :
      compare ? '두 명세의 구성품 선언이 모두 같습니다.' : '등록된 구성품이 없습니다.';
    const pager = pages <= 1 ? '' : `<div class="line bar center">
      ${control('prev','이전','small','back',page ? '' : 'disabled')}
      <select aria-label="구성품 페이지" data-component="page">
        ${Array.from({length:pages}, (_, i) => option(i, (i+1)+' / '+pages, page)).join('')}
      </select>${control('next','다음','small','arrow',page+1 === pages ? 'disabled' : '')}</div>`;
    return `<div class="row wrap bar"><b role="status">${search ? '검색 결과' : compare ? '변경 내역' : '현재 구성품'}
      ${number(filtered.length)}건</b>
      ${demo || !filtered.length ? '' : control('csv',search ? '검색 결과 CSV' : compare ? '변경 내역 CSV' : '현재 명세 CSV','small','download')}</div>
      ${Governance.columns(columns, slice.map(display), message)}${pager}`;
  }

  function exportRows() {
    const values = item => fields.map(key => item?.[key] || '');
    if (compare) {
      const titles = ['구분', ...['이전','현재'].flatMap(side => headings.map(h => side+' '+h))];
      Governance.exportCSV('component-changes', [titles, ...filtered.map(row =>
        [names[row.type], ...values(row.before), ...values(row.after)])]);
    } else {
      Governance.exportCSV('component-inventory', [headings, ...filtered.map(row => values(row.after))]);
    }
  }

  function content() {
    const add = demo ? '' : Governance.act('importInventory','명세 가져오기','','primary','plus');
    const hint = 'CycloneDX JSON, SPDX 2.x JSON, npm package-lock v2·v3를 지원합니다. 문서당 최대 10,000개를 읽습니다.';
    if (!current) return `<section class="panel welcome"><div class="mark">${icon('layers',30)}</div>
      <h2>소프트웨어 구성품 명세</h2><p>${hint}<br>명세 두 건을 선택하면 구성품의 버전, 공급자, 라이선스 변화를 확인할 수 있습니다.</p>${add}</section>`;
    const selectors = previous ? `<div class="selectors">
      ${picker('previous','이전 명세',previous)}
      <button data-component="swap" type="button" class="small" title="순서 바꾸기" aria-label="순서 바꾸기">
        <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
          <path d="M3 7h18l-4-4m4 14H3l4 4"/>
        </svg>
      </button>
      ${picker('current','현재 명세',current)}</div>` : picker('current','현재 명세',current);
    const cards = difference ? `<div class="cards mg-cards" id="component-counts">
      ${Object.entries(names).map(([k, label]) => `<article class="panel kpi"><b>${label}</b>
        <div class="num">${number(k === 'same' ? difference.same : difference[k].length)}<small>건</small></div></article>`).join('')}</div>` : '';
    const tabs = previous ? `<div class="segments">
      ${control('diff','변경 내역',compare?'on':'','', 'aria-pressed="'+compare+'"')}
      ${control('current-list','현재 명세',compare?'':'on','', 'aria-pressed="'+(!compare)+'"')}</div>`
      : '<h2>구성품 목록</h2>';
    return `<section class="panel"><div class="row wrap"><h2>구성품 명세 ${number(documents.length)}건</h2>${add}</div>
      ${selectors}
      <div class="row wrap bar"><p class="minor">${previous ? '이름, 버전, 공급자, 라이선스가 모두 같은 항목은 하나로 셉니다.' :
         '다른 명세를 가져오면 두 문서를 비교할 수 있습니다.'}</p>
      ${demo ? '' : '<div class="line"><span class="minor">현재 명세</span>' +
        Governance.act('toggleArchive','보관 처리',current.id,'small')+'</div>'}</div>
      <details class="minor"><summary>지원 형식 및 한도</summary><p>${hint}</p></details></section>${cards}
      <section class="panel"><div class="row wrap">${tabs}
        <input type="search" id="component-search" data-component="search" aria-label="구성품 검색"
          value="${esc(query)}" placeholder="이름, 버전, 공급자, 라이선스">
        </div><div id="component-results">${results()}</div>
      </section>`;
  }

  function selectPair(a, b) {
    current = a;
    previous = b;
    difference = b ? Inventory.diff(b.items, a.items) : null;
    if (!b) compare = false;
    query = '';
    prepare();
  }

  function view(snapshots, isDemo) {
    const reset = demo !== isDemo || documents[0]?.id !== snapshots[0]?.id;
    demo = isDemo;
    documents = snapshots;
    if (!documents.length) {
      current = previous = difference = null;
      entries = filtered = [];
    } else {
      const a = (!reset && documents.find(x => x.id === current?.id)) || documents[0];
      const b = (!reset && documents.find(x => x.id === previous?.id && x.id !== a.id)) ||
        documents.find(x => x.id !== a.id);
      if (reset) compare = !!b;
      if (reset || a !== current || b !== previous) selectPair(a,b);
    }
    return `<div id="component-view" class="stack">${content()}</div>`;
  }

  function handle(event) {
    const target = event.target.closest('#component-view [data-component]');
    if (!target || !current) return;
    const key = target.dataset.component;
    const root = $('component-view');
    const redraw = () => {
      root.innerHTML = content();
      root.querySelector('[data-component="'+key+'"]')?.focus({preventScroll:true});
    };
    if (event.type === 'input' && key === 'search') {
      query = target.value;
      page = 0;
      $('component-results').innerHTML = results();
    } else if (event.type === 'change' && (key === 'current' || key === 'previous')) {
      const chosen = documents.find(doc => doc.id === target.value);
      if (!chosen) return;
      if (key === 'current') selectPair(chosen, chosen === previous ? current : previous);
      else selectPair(chosen === current ? previous : current, chosen);
      redraw();
    } else if ((event.type === 'click' && ['prev','next'].includes(key)) || (event.type === 'change' && key === 'page')) {
      page = key === 'page' ? Number(target.value) : page + (key === 'next' ? 1 : -1);
      $('component-results').innerHTML = results();
      $('component-search').focus({preventScroll:true});
      $('component-results').scrollIntoView({block:'start'});
    } else if (event.type === 'click') {
      if (key === 'swap' && previous) {
        selectPair(previous, current);
        redraw();
      } else if (key === 'diff' || key === 'current-list') {
        compare = key === 'diff' && !!previous;
        prepare();
        redraw();
      } else if (key === 'csv' && !demo && filtered.length) exportRows();
    }
  }
  for (const event of ['input','change','click']) document.addEventListener(event, handle);
  globalThis.Components = Object.freeze({view});
})();
