// Local, manual records. No storage or external data sources.
(() => {
  'use strict';

  const DAY = 86400000;
  const statuses = {ticket: ['open', 'working', 'verify', 'closed'], control: ['pending', 'pass', 'fail', 'na']};
  const fields = {
    title: ['제목', 160], ref: ['참조 번호', 120], owner: ['담당자', 80],
    evidence: ['근거', 2000, true], note: ['메모', 5000, true], reportId: ['보고서 식별자', 64]
  };
  const strings = {
    ticket: {...fields, patch: ['조치 내용', 2000, true]},
    control: {...fields, framework: ['기준', 100]}
  };
  const own = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  function check(ok, message) {
    if (!ok) throw Error(message);
  }
  function stamp(date) {
    check(date instanceof Date && Number.isFinite(date.valueOf()), '변경 시각을 확인해 주세요.');
    return date.toISOString();
  }
  function today(now = new Date()) {
    return stamp(new Date(now.getTime() + 9 * 3600000)).slice(0, 10);
  }
  function dateField(value, label) {
    if (value === '') return '';
    check(typeof value === 'string' && /^\d{4}-\d\d-\d\d$/.test(value) &&
      !value.startsWith('0000') && Number.isFinite(Date.parse(value)) &&
      new Date(value).toISOString().slice(0, 10) === value, label + ' 날짜를 확인해 주세요.');
    return value;
  }
  function readText(value, [label, max, multiline]) {
    check(typeof value === 'string' && value.length <= max &&
      !/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(value) && (multiline || !/[\r\n\t]/.test(value)),
      label + ' 입력값을 확인해 주세요. 최대 ' + max + '자입니다.');
    return value.trim();
  }

  // Accept partial edits, but restore each backup snapshot from its own fields.
  function clean(kind, input, day, previous = null) {
    check(object(input), '입력 형식이 잘못되었습니다.');
    const get = (key, initial = '') => own(input, key) ? input[key] : previous ? previous[key] : initial;
    const row = {};
    for (const [key, rules] of Object.entries(strings[kind])) row[key] = readText(get(key), rules);
    check(row.title, '제목을 입력해 주세요.');
    check(!row.reportId || /^[0-9a-f]{64}$/i.test(row.reportId), '보고서 식별자를 확인해 주세요.');
    row.reportId = row.reportId.toLowerCase();
    row.status = get('status', statuses[kind][0]);
    check(statuses[kind].includes(row.status), '허용되지 않은 상태입니다.');
    if (kind === 'control') {
      if (row.status === 'pass' || row.status === 'na') check(row.evidence, '충족 또는 해당 없음 판정에는 근거가 필요합니다.');
      return row;
    }
    row.score = get('score', null);
    check(row.score === null || (typeof row.score === 'number' && row.score >= 0 &&
      row.score <= 10 && Number.isInteger(row.score * 10)), '점수는 0~10 범위에서 소수점 첫째 자리까지 입력해 주세요.');
    row.opened = dateField(get('opened'), '등록일');
    row.due = dateField(get('due'), '기한');
    row.closedOn = dateField(get('closedOn'), '완료일');
    check(row.opened && row.opened <= day, '등록일은 오늘 또는 이전 날짜여야 합니다.');
    check(!row.due || row.due >= row.opened, '기한은 등록일보다 빠를 수 없습니다.');
    if (row.status === 'closed') {
      check(row.closedOn && row.closedOn >= row.opened && row.closedOn <= day, '완료일은 등록일부터 오늘 사이여야 합니다.');
      check(row.evidence, '완료하려면 조치 근거를 입력해 주세요.');
    } else {
      if (previous?.status === 'closed' && row.closedOn === previous.closedOn) row.closedOn = '';
      check(!row.closedOn, '완료 상태에서만 완료일을 지정할 수 있습니다.');
    }
    return row;
  }

  // An edit to an existing completion corrects its date, not the number of completions.
  function cycles(history) {
    const closed = [], reopened = [];
    let last = null;
    for (const row of history) {
      if (last?.status === 'closed' && row.status !== 'closed') reopened.push(today(new Date(row.at)));
      if (row.status === 'closed') {
        if (last?.status === 'closed') closed[closed.length - 1] = row.closedOn;
        else closed.push(row.closedOn);
      }
      last = row;
    }
    return {closed, reopened};
  }
  function append(history, row, at) {
    const prior = history.at(-1);
    const changed = Object.keys(row).filter(key => !prior || prior[key] !== row[key]);
    if (!changed.length) return false;
    check(!prior || prior.at <= at, '변경 시각이 이전 기록보다 빠릅니다.');
    history.push({at, changed, ...row});
    return true;
  }
  function finish(kind, id, row, history) {
    if (kind === 'ticket') {
      const {closed, reopened} = cycles(history);
      check(closed.every((day, i) => day >= row.opened && (!i || day >= reopened[i - 1])),
        '등록일, 재개일과 완료일의 순서를 확인해 주세요.');
    }
    return {id, ...row, updatedAt: history.at(-1).at, history};
  }
  function restore(kind, data) {
    check(object(data) && typeof data.id === 'string' &&
      /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(data.id),
      '관리 기록 식별자가 올바르지 않습니다.');
    check(Array.isArray(data.history) && data.history.length, '변경 이력이 없습니다.');
    const history = [];
    for (const event of data.history) {
      check(object(event) && typeof event.at === 'string' && stamp(new Date(event.at)) === event.at,
        '변경 이력의 시각이 올바르지 않습니다.');
      const snapshot = clean(kind, event, today(new Date(event.at)));
      check(Object.keys(snapshot).every(key => own(event, key)), '변경 이력에 누락된 필드가 있습니다.');
      check(append(history, snapshot, event.at), '중복된 변경 이력이 있습니다.');
    }
    const last = history.at(-1);
    const current = clean(kind, data, today(new Date(last.at)));
    check(data.updatedAt === last.at && Object.keys(current).every(key => own(data, key) && current[key] === last[key]),
      '현재 값과 최종 이력이 일치하지 않습니다.');
    return finish(kind, data.id, current, history);
  }
  function build(kind, input, previous, now) {
    const at = stamp(now);
    const prior = previous === null ? null : restore(kind, previous);
    const row = clean(kind, input, today(now), prior);
    const history = prior?.history || [];
    append(history, row, at);
    return finish(kind, prior?.id || globalThis.crypto.randomUUID(), row, history);
  }

  function band(score) {
    if (score == null) return 'unscored';
    if (score >= 9) return 'critical';
    if (score >= 7) return 'high';
    if (score >= 4) return 'medium';
    return score > 0 ? 'low' : 'none';
  }
  const pct = (count, base) => base ? 100 * (count / base) : null;
  // Count a re-opened item in the outstanding balance until its next completion.
  function monthlyTrend(months) {
    let received = 0, completed = 0;
    return months.map(month => {
      received += month.opened;
      completed += month.closed - month.reopened;
      return {...month, outstanding:received - completed, rate:pct(completed, received)};
    });
  }
  function summary(tickets, controls, day = today()) {
    check(Array.isArray(tickets) && Array.isArray(controls), '집계할 목록을 확인해 주세요.');
    check(dateField(day, '집계일'), '집계일을 입력해 주세요.');
    const bands = {critical: 0, high: 0, medium: 0, low: 0, none: 0, unscored: 0};
    const calendar = new Map();
    function count(day, key) {
      const month = day.slice(0, 7);
      if (!calendar.has(month)) calendar.set(month, {month, opened: 0, closed: 0, reopened: 0});
      calendar.get(month)[key]++;
    }
    const total = tickets.length;
    let closed = 0, overdue = 0, unassigned = 0, awaiting = 0, reopened = 0, highOpen = 0;
    let elapsed = 0, everClosed = 0;
    for (const row of tickets) {
      bands[band(row.score)]++;
      count(row.opened, 'opened');
      const events = cycles(row.history || [row]);
      if (events.closed.length) everClosed++;
      if (events.reopened.length) reopened++;
      for (const date of events.closed) count(date, 'closed');
      for (const date of events.reopened) count(date, 'reopened');
      if (row.status === 'closed') {
        closed++;
        elapsed += (Date.parse(row.closedOn) - Date.parse(row.opened)) / DAY;
      } else {
        if (row.due && row.due < day) overdue++;
        if (!row.owner) unassigned++;
        if (row.status === 'verify') awaiting++;
        if (row.score >= 7) highOpen++;
      }
    }
    const passed = controls.filter(row => row.status === 'pass').length;
    const assessed = passed + controls.filter(row => row.status === 'fail').length;
    return {
      total, closed, overdue, unassigned, awaiting, reopened, highOpen, assessed, passed,
      averageDays: closed ? elapsed / closed : null, closureRate: pct(closed, total),
      reopenRate: pct(reopened, everClosed), bands,
      months: [...calendar.values()].sort((a, b) => a.month.localeCompare(b.month))
    };
  }
  globalThis.Ledger = Object.freeze({
    today, summary, monthlyTrend,
    ticket: (input, previous = null, now = new Date()) => build('ticket', input, previous, now),
    control: (input, previous = null, now = new Date()) => build('control', input, previous, now),
    restoreTicket: record => restore('ticket', record),
    restoreControl: record => restore('control', record)
  });
})();
