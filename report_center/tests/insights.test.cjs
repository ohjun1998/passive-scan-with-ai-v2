const {test} = require('node:test');
const assert = require('node:assert/strict');
require('../metrics.js');
require('../insights.js');

async function report(runId, recorded, extra = {}) {
  const head = {
    generated: '2026-01-10T23:13Z', runId, executionOptions: {mode: 'full'},
    urlCollection: {inputRows: 1250, uniqueUrls: 1000, mergedRows: 250},
    urlCoverage: {total: 1000, counts: {response: recorded}},
    scope: ['group-a'], ...extra
  };
  const json = JSON.stringify({schema: 2, runs: [{head, summary: {urlCount: 1000}}]});
  return (await Metrics.read(new Blob([
    '<script type="application/json" id="report-data">', json, '</script>'
  ])))[0];
}

test('aggregate replies distinguish input, unique, merged and recorded counts', async () => {
  const r = await report(10, 900);
  const ask = q => Insights.reply(q, r);
  assert.match(ask('전체 입력 건수').text, /전체 입력\s+1,250건/);
  assert.match(ask('중복 제거 후 몇 개인가요?').text, /고유 URL\s+1,000건/);
  assert.match(ask('중복은 몇 건?').text, /중복 병합\s+250건/);
  assert.match(ask('전체 HTTP 기록 수').text, /HTTP 기록\s+900건/);
  assert.match(ask('HTTP 기록률').text, /90%\n기록 900건 ÷ 고유 URL 1,000건/);
  assert.deepEqual(ask('요약').keys, Insights.keys);
  assert.equal(ask('날씨 알려줘'), null);
});

test('each ratio uses its own denominator and local evidence', async () => {
  const r = await report(10, 900);
  const prev = await report(9, 800);
  const missing = Insights.reply('미기록 비율을 이전과 비교', r, prev);
  assert.equal(missing.compare, true);
  assert.match(missing.text, /20% → 10%\s+\(10%p 감소\)/);
  assert.deepEqual(missing.keys, ['missing', 'unique']);
  const duplicated = Insights.reply('중복 비율', r);
  assert.match(duplicated.text, /전체 입력 기준\)\s+20%/);
  assert.doesNotMatch(duplicated.text, /HTTP 기록률/);
  assert.deepEqual(duplicated.keys, ['duplicates', 'total']);
});

test('comparison checks compatibility and reports percentage points', async () => {
  const r = await report(10, 900);
  const q = 'HTTP 기록률 증가했어?';
  const compare = Insights.reply(q, r, await report(9, 800));
  assert.equal(compare.compare, true);
  assert.match(compare.text, /80% → 90%\s+\(10%p 증가\)/);
  const blocked = Insights.reply(q, r, await report(8, 950, {scope: ['group-b']}));
  assert.equal(blocked.compare, false);
  assert.deepEqual(blocked.keys, []);
  assert.match(blocked.text, /집계 범위가 서로 다릅니다/);
  assert.equal(Insights.reply(q, r).compare, false);
  assert.equal(Insights.change('unique', 1234, 0), '1,234건 증가');
  assert.equal(Insights.change('unique', 0, 0), '변동 없음');
  assert.equal(Insights.change('rate', null, 0), '비교 불가');
  assert.equal(Insights.change('rate', 0, 0.001), '0.01%p 미만 감소');
});

test('missing evidence or skipped measurement never becomes zero percent', async () => {
  const unknown = await report(10, 900, {urlCollection: null});
  const skipped = await report(9, 900, {executionOptions: {mode: 'collect'}});
  const first = Insights.reply('고유 URL 기록률', unknown);
  assert.match(first.text, /미집계/);
  assert.match(first.text, /고유 건수가 확인되지 않아/);
  assert.doesNotMatch(first.text, /1,000|0%/);
  const second = Insights.reply('미기록 비율', skipped);
  assert.match(second.text, /생략했습니다/);
  assert.doesNotMatch(second.text, /0%/);
});

test('CSV preserves UTF-8 BOM, counts, blank values and shared rounding', async () => {
  const first = await report(10, 900);
  const second = await report(9, null);
  const third = await report(8, 1, {
    urlCollection: {inputRows: 32, uniqueUrls: 32, mergedRows: 0},
    urlCoverage: {total: 32, counts: {response: 1}}
  });
  const lines = Insights.csv([first, second, third]).split('\r\n');
  assert.equal(lines.length, 4);
  assert.ok(lines[0].startsWith('\ufeff"생성 시각(UTC)"'));
  assert.equal(lines[1], '"2026-01-10T23:13:00.000Z","10","final","1250","1000","250","900","100","90.00"');
  assert.ok(lines[2].endsWith('"250","","",""'));
  assert.ok(lines[3].endsWith('"3.13"'));
  assert.match(Insights.reply('기록률', third).text, /3\.13%/);
});

test('narrative numbers must agree with the displayed counts and rates', () => {
  const r={total:200000,unique:190000,duplicates:10000,recorded:180000};
  assert.equal(Insights.matchesCounts('전체 200,000건 중 중복은 5%입니다. 기록률은 94.74%입니다.',r),true);
  assert.equal(Insights.matchesCounts('전체 204,000건입니다.',r),false);
  assert.equal(Insights.matchesCounts('기록률은 92%입니다.',r),false);
});
