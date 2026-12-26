const {test} = require('node:test');
const assert = require('node:assert/strict');
require('../assets.js');
const {compare, validate, view} = Registers;

const sample = {
  registry:'APP-207,정산 관리,운영팀\nAPP-208,예약 관리,\nAPP-209,사내 교육,교육팀\nAPP-209,사내 교육,교육팀',
  release:'APP-207,정산 관리\nAPP-208,일정 관리\nAPP-210,비품 신청'
};

test('overlapping issues count IDs once, keeping both source rows of duplicates',()=>{
  const {rows,counts}=compare(sample);
  assert.deepEqual(counts,{registry:3,release:3,total:4,matched:2,missingRegistry:1,
    missingRelease:1,unassigned:1,duplicate:1,conflict:1,clean:1});
  assert.deepEqual(rows.find(r=>r.id==='APP-208').issues,['unassigned','conflict']);
  const training=rows.find(r=>r.id==='APP-209');
  assert.deepEqual(training.issues,['missingRelease','duplicate']);
  assert.deepEqual(training.registry.map(e=>e.line),[3,4]);
});

test('Excel tabs preserve commas, headers, source lines, case and blanks',()=>{
  const data={registry:'ID\tname\towner\r\n\r\nA_1\t팀, 운영\t기획팀\r\na_1\t부서\t',
              release:'ID,name\nA_1\t팀, 운영\na_1,부서'};
  assert.deepEqual(validate(data),data);
  assert.notEqual(validate(data),data);
  const {rows,counts}=compare(data);
  assert.equal(rows[0].registry[0].name,'팀, 운영');
  assert.equal(rows[0].registry[0].line,3);
  assert.equal(counts.matched,2);
  assert.equal(counts.unassigned,1);
  assert.equal(counts.conflict,0);
});

test('explicit conflicting owners are reported without copying over a blank name',()=>{
  const result=compare({registry:'B2,팀 일정,기획팀\nB2,팀 일정,',release:'B2,팀 일정,총무팀'});
  assert.deepEqual(result.rows[0].issues,['unassigned','duplicate','conflict']);
  assert.equal(result.rows[0].registry[1].owner,'');
  assert.equal(result.counts.clean,0);
});

test('exact IDs, correct register and row appear in validation errors',()=>{
  for(const bad of ['a!','a b','x'.repeat(65),'',' a','a.b']) {
    assert.throws(()=>compare({registry:'',release:'B1,월간 보고\n'+bad+',영업'}),/배포 대장 2행.*ID/);
  }
  assert.throws(()=>validate({...sample,registry:'A1,'}),/사내 대장 1행.*서비스명/);
  assert.throws(()=>validate({...sample,registry:'A1,월간 보고,홍보팀,처리'}),/사내 대장 1행.*담당자/);
  assert.throws(()=>validate({...sample,registry:'A1,월간 보고\x00'}),/표시할 수 없는/);
  assert.equal(compare({registry:'__proto__,기록',release:''}).counts.total,1);
});

test('reject extra fields, non-text data and oversize input, never truncate',()=>{
  assert.equal(compare({registry:'',release:''}).counts.total,0);
  const text=Array.from({length:2000},(_,i)=>'A'+i+',사내 교육').join('\n');
  assert.equal(compare({registry:text,release:text}).counts.matched,2000);
  assert.throws(()=>validate({registry:text+'\nB,교육',release:''}),/2,001|2001행/);
  for(const bad of [null,[],{}, {...sample,other:5}, {...sample,release:1},
      {...sample,registry:' '.repeat(600001)}]) assert.throws(()=>validate(bad));
});

test('read-only examples, safely escaped text, paging and edit mode',()=>{
  globalThis.esc=text=>String(text).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
  const data={registry:'A1,</textarea>,담당팀',release:''};
  const example=view(data,true);
  assert.equal((example.match(/readonly/g)||[]).length,2);
  assert.doesNotMatch(example,/type="submit"/);
  assert.match(example,/&lt;\/textarea&gt;/);
  assert.equal((example.match(/<\/textarea>/g)||[]).length,2);
  const html=view({registry:Array.from({length:26},(_,i)=>'D'+i+',검토').join('\n'),release:''},false);
  assert.match(html,/저장하고 대조/);
  assert.match(html,/1 \/ 2쪽/);
  assert.equal((html.match(/<tr>/g)||[]).length,26);
  delete globalThis.esc;
});
