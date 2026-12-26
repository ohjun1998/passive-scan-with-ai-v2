const {test} = require('node:test');
const assert = require('node:assert/strict');
require('../metrics.js');

const openTag = '<script type="application/json" id="report-data">';
const closeTag = '</script>';
const sample = {
  generated: '2026-09-01T00:00:00Z', runId: 83,
  executionOptions: {mode: 'full'}, scope: ['dept-a', 'dept-b'],
  urlCollection: {inputRows: 12, uniqueUrls: 10, mergedRows: 2},
  urlCoverage: {total: 10, counts: {response: 9}},
};
function header(...heads) {
  return JSON.stringify({schema: 2, runs: heads.map(head => ({head, summary: {urlCount: 10}}))});
}
const load = (...heads) => Metrics.read(new Blob([openTag, header(...heads), closeTag]));
const one = async changes => (await load({...sample, ...changes}))[0];

test('counts keep input, deduplicated and recorded denominators separate', async () => {
  const current = await one({extraField: 'unrelated'});
  assert.deepEqual(Metrics.values(current), {
    total: 12, unique: 10, duplicates: 2, recorded: 9, missing: 1, rate: 90
  });
  assert.equal(current.stage, 'final');
  assert.equal(current.run, '83');
  assert.deepEqual(current.warnings, []);
  assert.doesNotMatch(JSON.stringify(current), /dept-a|dept-b|unrelated/);
  assert.equal(current.id, (await one({scope: ['dept-b', 'dept-a', 'dept-a']})).id);
});

test('schema-2 prefix read is bounded; tags and UTF-8 can straddle chunks', async () => {
  const blob = new Blob([openTag, header({...sample, note: '한글'}), closeTag]);
  const boundary = 64 * 1024;
  const inCharacter = (await blob.text()).indexOf('한') + 1;
  for (const offset of [10, blob.size - 4, inCharacter]) {
    let lastRead = 0;
    const whole = new Blob([' '.repeat(boundary - offset), blob, 'z'.repeat(boundary * 4)]);
    const file = {size: whole.size, slice(a, b) { lastRead = b; return whole.slice(a, b); }};
    const [data] = await Metrics.read(file);
    assert.equal(lastRead, 2 * boundary);
    assert.equal(data.unique, 10);
  }
  const large = await one({note: '가'.repeat(100000)});
  assert.equal(large.id, (await one({})).id);
  let bytes = 0;
  const emptyChunk = new Blob([' '.repeat(boundary)]);
  const bad = {size: 64 * 1024 * 1024, slice(a, b) { bytes += b - a; return emptyChunk; }};
  await assert.rejects(() => Metrics.read(bad), /16MB/);
  assert.equal(bytes, 16 * 1024 * 1024);
});

test('skipped or unavailable counts do not become unrecorded statistics', async () => {
  for (const changes of [
    {executionOptions: {mode: 'collect'}},
    {executionOptions: {}},
    {urlCoverage: {counts: {response: 1}}},
    {urlCoverage: {total: 9, counts: {response: 9}}},
    {urlCoverage: {total: 10, counts: {response: 11}}},
    {urlCoverage: {total: 10, counts: {response: -1}}},
    {urlCoverage: {total: 10, counts: {response: 2.2}}},
  ]) {
    const m = Metrics.values(await one(changes));
    assert.equal(m.recorded, null);
    assert.equal(m.missing, null);
    assert.equal(m.rate, null);
  }
  const empty = await one({urlCollection: {uniqueUrls: 0, inputRows: 0},
                           urlCoverage: {total: 0, counts: {response: 0}}});
  assert.equal(Metrics.values(empty).rate, null);
  assert.equal(Metrics.values(empty).missing, 0);
  const zero = await one({urlCoverage: {total: 10, counts: {response: 0}}});
  assert.equal(Metrics.values(zero).rate, 0);
});

test('fallback labels, invalid denominator, unsupported and incomplete records', async () => {
  const fallback = await one({urlCollection: null});
  assert.deepEqual(Metrics.values(fallback), {
    total: null, unique: null, duplicates: null, recorded: null, missing: null, rate: null
  });
  assert.match(fallback.warnings.join(' '), /고유 건수를 확인할 수 없습니다/);
  assert.deepEqual(await Metrics.restore(fallback), fallback);
  const partial = await one({urlCollection: {inputRows: 12}});
  assert.equal(partial.total, 12);
  assert.equal(partial.duplicates, null);
  assert.deepEqual(await Metrics.restore(partial), partial);
  const conflict = await one({urlCollection: {...sample.urlCollection, mergedRows: 33}});
  assert.equal(conflict.total, null);
  assert.equal(conflict.duplicates, null);
  assert.match(conflict.warnings.join(' '), /중복/);
  const [r] = await load({...sample, generated: '2026-02-30T00:00:00Z'},
                         {...sample, generated: '2026-12-15 02:00:00'});
  assert.equal(r.date, '2026-12-15T02:00:00.000Z');
  assert.match(r.warnings.join(' '), /UTC.*1건/);
  assert.deepEqual(await Metrics.restore(r), r);
  await assert.rejects(() => load({...sample, generated: ''}), /날짜/);
  await assert.rejects(() => Metrics.read(new Blob([openTag, '{}', closeTag])), /형식/);
  await assert.rejects(() => Metrics.read(new Blob([openTag, '{', closeTag])), /JSON/);
  await assert.rejects(() => Metrics.read(new Blob([openTag, '{'])), /끊겼/);
  await assert.rejects(() => Metrics.read(new Blob(['plain text'])), /요약/);
});

test('old minute precision timestamps preserve timezone information', async () => {
  const local = await one({generated: '2026-01-10T23:13'});
  assert.equal(local.date, '2026-01-10T23:13:00.000Z');
  assert.match(local.warnings.join(' '), /UTC/);
  const offset = await one({generated: '2026-01-10 23:13+09:00'});
  assert.equal(offset.date, '2026-01-10T14:13:00.000Z');
  assert.deepEqual(offset.warnings, []);
  await assert.rejects(() => load({...sample, generated: '2026-01-10T24:00'}), /날짜/);
});

test('comparison rejects ambiguous scope, incompatible stage or mode', async () => {
  const first = await one({});
  assert.equal(Metrics.reason(first, await one({runId: '84'})), '');
  assert.ok(Metrics.reason(first, first));
  for (const changes of [
    {executionOptions: {mode: 'collect'}}, {scope: []}, {scope: ['another group']},
    {reportStage: 'preliminary'}, {reportStage: 'recovered'}, {urlCollection: null}
  ]) assert.ok(Metrics.reason(first, await one(changes)));
});

test('backup restoration checks the data rather than trusting metadata or id', async () => {
  const r = await one({});
  assert.deepEqual(await Metrics.restore({...r, note: 'user note'}), r);
  for (const override of [
    {id: 'f'.repeat(64)}, {total: 1}, {duplicates: -1}, {recorded: 5}, {run: 'b'},
    {unique: 2}, {mode: 'collect'}, {date: '00'}, {warnings: ['unknown']}, {group: 'x'}
  ]) await assert.rejects(() => Metrics.restore({...r, ...override}));
});
