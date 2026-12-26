// A single shared dialog for entering manual records and reading their revisions.
(() => {
  'use strict';

  function unavailable(id) {
    return '현재 보관함에 없는 보고서 · ' + id.slice(0, 12) + '…';
  }

  function reportOptions(reports, selected) {
    const options = [option('', '연결 안 함', selected)];
    if (selected && !reports.has(selected)) options.push(option(selected, unavailable(selected), selected));
    for (const [id, name] of reports) options.push(option(id, name, selected));
    return options.join('');
  }

  function revisions(kind, entries, reports) {
    if (!entries?.length) return '';
    const {captions, states} = Governance;
    function value(key, raw) {
      if (raw === '' || raw == null) return '미입력';
      if (key === 'status') return states[kind][raw];
      if (key === 'reportId') return reports.get(raw) || unavailable(raw);
      return String(raw);
    }
    const items = entries.map((entry, index) => {
      const previous = entries[index - 1];
      const fields = entry.changed.filter(key => Object.hasOwn(captions, key) &&
        (previous || (entry[key] !== '' && entry[key] != null)));
      const changes = fields.map(key => {
        const before = previous ? `<div class="mg-before">이전 · ${esc(value(key, previous[key]))}</div>` : '';
        return `<dt>${esc(captions[key])}</dt>
          <dd>${before}<div class="mg-after">${previous ? '변경 · ' : ''}${esc(value(key, entry[key]))}</div></dd>`;
      }).join('');
      const action = previous ? fields.map(key => captions[key]).join(', ') + ' 변경' : '최초 등록';
      return `<details class="mg-revision">
        <summary><time datetime="${esc(entry.at)}">${date({date:entry.at})} KST</time>
          · ${esc(states[kind][entry.status])} · ${esc(action)}</summary>
        <dl>${changes}</dl></details>`;
    });
    return `<details class="mg-history"><summary>변경 이력 · ${entries.length}건</summary>
      ${items.reverse().join('')}</details>`;
  }

  function open(kind, existing = null, readOnly = false, linkId = '') {
    if (!['ticket', 'control'].includes(kind) || (existing && existing.kind !== kind)) {
      throw Error('관리 항목의 종류를 확인해 주세요.');
    }
    const isTicket = kind === 'ticket';
    const locked = Boolean(readOnly || existing?.archived || example);
    const today = Ledger.today();
    const data = existing?.data || {
      opened: today, status: isTicket ? 'open' : 'pending', reportId: linkId
    };
    const {captions, states} = Governance;
    const reports = new Map(live.filter(r => /^[a-f0-9]{64}$/i.test(r.id)).map(r => [r.id, label(r)]));
    const heading = (isTicket ? '조치 기록' : '준수 기준') + (locked ? ' 보기' : existing ? ' 수정' : ' 등록');
    const required = '<span class="mg-required" aria-hidden="true">*</span>';
    const field = (key, body, needed = false) => `<label><span>${captions[key]} ${needed ? required : ''}</span>${body}</label>`;
    const input = (key, type, attrs = '', needed = false) => field(key,
      `<input name="${key}" type="${type}" value="${esc(data[key])}" ${attrs} ${needed ? 'required' : ''}>`, needed);
    const text = (key, max, needed = false) => input(key, 'text', `maxlength="${max}"`, needed);
    const area = (key, max) => field(key,
      `<textarea name="${key}" rows="3" maxlength="${max}">${esc(data[key])}</textarea>`);
    const status = field('status', `<select name="status" required>${Object.entries(states[kind])
      .map(([id, name]) => option(id, name, data.status)).join('')}</select>`, true);
    const link = field('reportId', `<select name="reportId">${reportOptions(reports, data.reportId)}</select>`);
    const dates = isTicket ? `<div class="two">
      ${input('opened', 'date', 'max="' + today + '"', true)}${input('due', 'date')}</div>
      <div class="two">${input('score', 'number', 'min="0" max="10" step="0.1" inputmode="decimal" placeholder="0~10"')}
      ${input('closedOn', 'date', 'max="' + today + '"')}</div>` : '';
    const instructions = locked ? (existing?.archived ? '보관한 기록입니다. 복원한 뒤 수정할 수 있습니다.' : '읽기 전용 기록입니다.')
      : isTicket ? '* 필수 항목입니다. 완료하려면 완료일과 근거를 입력하세요.'
      : '* 필수 항목입니다. 충족 또는 해당 없음으로 판정하려면 근거를 입력하세요.';
    const dialog = $('modal');
    dialog.innerHTML = `<form id="mg-entry" autocomplete="off">
      <div class="row"><h2 id="dialogtitle">${heading}</h2>${ib('close','닫기','close')}</div>
      <p class="minor">${instructions}</p>
      <fieldset class="mg-fields" ${locked ? 'disabled' : ''}>
        ${text('title', 160, true)}
        <div class="two">${text('ref', 120)}${isTicket ? text('owner', 80) : text('framework', 100)}</div>
        <div class="two">${status}${isTicket ? link : text('owner', 80)}</div>
        ${isTicket ? dates + area('patch', 2000) : link}
        ${area('evidence', 2000)}${area('note', 5000)}
      </fieldset>
      ${revisions(kind, data.history, reports)}
      <div id="formerror" role="alert" tabindex="-1"></div>
      ${locked ? '' : '<button type="submit" class="primary">저장하기</button>'}
    </form>`;

    const form = $('mg-entry');
    const error = $('formerror');
    const get = name => form.elements.namedItem(name);
    function markRequired(name, needed) {
      const control = get(name);
      control.required = needed;
      const caption = control.closest('label').querySelector('span');
      caption.innerHTML = captions[name] + (needed ? ' ' + required : '');
    }
    function updateFields() {
      const status = get('status').value;
      markRequired('evidence', isTicket ? status === 'closed' : ['pass', 'na'].includes(status));
      if (isTicket) {
        markRequired('closedOn', status === 'closed');
        get('closedOn').disabled = status !== 'closed';
        get('closedOn').min = get('due').min = get('opened').value;
      }
    }
    updateFields();
    get('status').addEventListener('change', updateFields);
    if (isTicket) get('opened').addEventListener('input', updateFields);
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (locked || form.getAttribute('aria-busy') === 'true') return;
      error.textContent = '';
      const submit = form.querySelector('[type=submit]');
      try {
        const values = Object.fromEntries(new FormData(form));
        if (isTicket) {
          values.score = values.score === '' ? null : Number(values.score);
          if (values.status !== 'closed') values.closedOn = '';
        }
        const record = Ledger[kind](values, existing?.data || null);
        form.setAttribute('aria-busy', 'true');
        submit.disabled = true;
        await Management.commit(kind, record, existing);
        if (dialog.contains(form)) dialog.close();
      } catch (err) {
        error.textContent = err.message || '저장하지 못했습니다. 입력 내용을 확인해 주세요.';
        error.focus();
      } finally {
        form.removeAttribute('aria-busy');
        submit.disabled = false;
      }
    });
    if (!dialog.open) dialog.showModal();
    dialog.scrollTop = 0;
  }

  globalThis.RecordForm = Object.freeze({open});
})();
