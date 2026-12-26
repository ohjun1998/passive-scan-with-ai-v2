const {test} = require('node:test');
const assert = require('node:assert/strict');
globalThis.crypto ??= require('node:crypto').webcrypto;
require('../ledger.js');

const {ticket, control, restoreTicket, restoreControl, summary, today} = Ledger;
const time = day => new Date(day + 'T03:00:00Z');
const initial = {title: '승인 기록 보관', opened: '2024-02-28'};
const open = input => ticket({...initial, ...input}, null, time('2024-02-28'));
const close = (row, day) => ticket({status: 'closed', closedOn: day, evidence: '승인 문서 A'}, row, time(day));
const wire = value => JSON.parse(JSON.stringify(value));

test('KST day switches at 15:00 UTC, including leap days', () => {
  const before = new Date('2024-02-28T14:59:59.999Z');
  const after = new Date('2024-02-28T15:00:00Z');
  assert.equal(today(before), '2024-02-28');
  assert.equal(today(after), '2024-02-29');
  const input = {...initial, opened: '2024-02-29'};
  assert.throws(() => ticket(input, null, before));
  assert.equal(ticket(input, null, after).opened, '2024-02-29');
  assert.equal(today(new Date('2024-12-31T15:00:00Z')), '2025-01-01');
});

test('manual score bounds, required fields, lengths and date order', () => {
  for (const invalid of [null, false, 1, ' ', [], {}, {title: '제목'}]) {
    assert.throws(() => ticket(invalid));
  }
  for (const score of [NaN, Infinity, -1, 10.1, 1.01, '6.8', false, '']) {
    assert.throws(() => open({score}));
  }
  for (const score of [null, 0, 0.1, 3.9, 4, 6.9, 7, 8.9, 9, 10]) {
    assert.equal(open({score}).score, score);
  }
  for (const input of [
    {title: '  '}, {title: '제\n목'}, {owner: 9}, {reportId: 'x'.repeat(64)}, {ref: null},
    {status: 'pending'}, {status: 'closed'}, {status: 'closed', closedOn: initial.opened, evidence: '   '},
    {status: 'closed', evidence: '기록'}, {status: 'closed', closedOn: '2024-02-26', evidence: '기록'},
    {status: 'closed', closedOn: '2024-02-29', evidence: '기록'}, {closedOn: initial.opened},
    {opened: ''}, {opened: '2023-02-29'}, {opened: '2024-2-1'}, {opened: '2024-02-30'},
    {due: '2024-02-27'}, {due: '2024-02-30'}
  ]) assert.throws(() => open(input));
  for (const [key, limit] of Object.entries({title:160, owner:80, ref:120, note:5000, patch:2000, evidence:2000})) {
    assert.equal(open({[key]:'한'.repeat(limit)})[key].length, limit);
    assert.throws(() => open({[key]:'한'.repeat(limit + 1)}));
  }
  const row = open({reportId:'A'.repeat(64), due:'2025-01-01', title:' 보관 ', extra:'ignored'});
  assert.equal(row.reportId, 'a'.repeat(64));
  assert.equal(row.title, '보관');
  assert.equal(row.extra, undefined);
  assert.equal(row.status, 'open');
  assert.equal(row.score, null);
});

test('revisions copy snapshots, skip cosmetic edits and reject backward timestamps', () => {
  const row = open({owner: '담당1'});
  const changed = ticket({owner:'담당2', status:'working', patch:'기록 수정', evidence:'근거', due:'2024-03-05'}, row, time('2024-02-29'));
  assert.equal(row.history.length, 1);
  assert.equal(changed.history.length, 2);
  assert.equal(changed.history[0].owner, '담당1');
  assert.equal(changed.id, row.id);
  assert.equal(changed.updatedAt, time('2024-02-29').toISOString());
  assert.deepEqual(changed.history[1].changed.sort(), ['due','evidence','owner','patch','status']);
  const unchanged = ticket({title: '  승인 기록 보관  ', owner:'담당2', extra:'ignored'}, changed, time('2024-03-01'));
  assert.deepEqual(unchanged, restoreTicket(wire(changed)));
  assert.throws(() => ticket({note:'이전 일자'}, changed, time('2024-02-28')));
});

test('checklist decisions require evidence and maintain an independent history', () => {
  const input = {title:'저장 절차 확인', framework:'문'.repeat(100)};
  assert.throws(() => control({...input, framework: '문'.repeat(101)}));
  assert.throws(() => control({...input, title:''}));
  assert.throws(() => control({...input, status:'closed'}));
  for (const status of ['pass','na']) {
    assert.throws(() => control({...input,status}));
    assert.throws(() => control({...input,status,evidence:' \n '}));
    assert.equal(control({...input,status,evidence:'확인 문서'}).status, status);
  }
  const first = control(input);
  const next = control({status:'fail',note:'보완 필요'}, first);
  assert.equal(first.status,'pending');
  assert.equal(next.history[0].status,'pending');
  assert.equal(next.history[1].status,'fail');
  assert.deepEqual(restoreControl(wire(next)), next);
  assert.throws(() => restoreTicket(next));
  assert.throws(() => restoreControl(open({})));
});

test('backups strip unknown fields, rebuild changes and reject inconsistent snapshots', () => {
  const final = close(open({score:7.6}), '2024-03-01');
  const dirty = wire(final);
  dirty.extra = {data:'ignored'};
  dirty.history[0].other = 'ignored';
  dirty.history[1].changed = ['ignored'];
  assert.deepEqual(restoreTicket(dirty), final);
  for (const mutate of [
    v => v.id = 'not an id', v => v.history = [], v => v.history[0].title = ' ',
    v => v.history[0].score = 20, v => v.history[0].at = 'not a date',
    v => v.history[0].at = time('2024-03-02').toISOString(),
    v => v.history.push(v.history.at(-1)), v => delete v.history[0].due,
    v => v.history[1].evidence = '', v => v.updatedAt = v.history[0].at,
    v => v.title = '마지막 이력과 다름', v => delete v.patch
  ]) {
    const copy = wire(final);
    mutate(copy);
    assert.throws(() => restoreTicket(copy));
  }
  const assessed = control({title:'항목',status:'pass',evidence:'기록'});
  const invalid = wire(assessed);
  invalid.history[0].evidence = '';
  assert.throws(() => restoreControl(invalid));
});

test('monthly counts distinguish events, corrections and distinct reopenings', () => {
  const a = close(open({score:9}), '2024-03-01');
  const corrected = ticket({closedOn:'2024-02-29'}, a, time('2024-03-01'));
  const b = ticket({status:'working'}, corrected, new Date('2024-03-31T15:00:00Z'));
  assert.equal(b.closedOn, '');
  assert.throws(() => ticket({status:'closed',closedOn:'2024-03-31'},b,time('2024-04-02')));
  const c = close(b, '2024-04-04');
  const reopened = ticket({...c, status:'verify'}, c, time('2024-04-06'));
  assert.equal(reopened.closedOn, '');
  const another = close(open({score:4}), '2024-03-02');
  const s = summary([reopened,another,open({score:7,owner:'지정',due:'2024-04-05'})], [],'2024-04-07');
  assert.equal(s.closed,1);
  assert.equal(s.reopened,1);
  assert.equal(s.reopenRate,50);
  assert.equal(s.averageDays,3);
  assert.equal(s.unassigned,1);
  assert.equal(s.overdue,1);
  assert.equal(s.awaiting,1);
  assert.equal(s.highOpen,2);
  assert.deepEqual(s.months,[
    {month:'2024-02',opened:3,closed:1,reopened:0},
    {month:'2024-03',opened:0,closed:1,reopened:0},
    {month:'2024-04',opened:0,closed:1,reopened:2}
  ]);
});

test('correct denominators and boundary conditions for manual aggregates', () => {
  const empty = summary([], []);
  for (const key of ['closureRate','reopenRate','averageDays']) assert.equal(empty[key], null);
  assert.deepEqual(empty.months,[]);
  assert.throws(() => summary([], [], '2024-02-30'));
  const items = [null,0,0.1,3.9,4,6.9,7,8.9,9,10].map(score => open({score,due:'2024-02-28'}));
  items[9] = close(items[9], '2024-02-28');
  const controls = ['pass','fail','pending','na'].map(status=>control({title:status,status,evidence:'기록'}));
  const s = summary(items, controls, '2024-02-28');
  assert.equal(s.total,10);
  assert.equal(s.closureRate,10);
  assert.equal(s.reopenRate,0);
  assert.equal(s.averageDays,0);
  assert.equal(s.overdue,0);
  assert.equal(s.highOpen,3);
  assert.equal(s.assessed,2);
  assert.equal(s.passed,1);
  assert.deepEqual(s.bands,{critical:2,high:2,medium:2,low:2,none:1,unscored:1});
});

test('monthly completion uses net closed items even after reopening an old ticket', () => {
  const first = close(open({}), '2024-02-29');
  const again = ticket({status:'verify'}, first, time('2024-03-04'));
  const last = close(again, '2024-05-02');
  const other = open({title:'다른 기록'});
  const stats = summary([last,other], [], '2024-05-03');
  const trend = Ledger.monthlyTrend(stats.months);
  assert.deepEqual(trend.map(m=>[m.month, m.outstanding, m.rate]), [
    ['2024-02',1,50], ['2024-03',2,0], ['2024-05',1,50]
  ]);
  assert.equal(trend.at(-1).rate, stats.closureRate);
  assert.deepEqual(Ledger.monthlyTrend([]), []);
});
