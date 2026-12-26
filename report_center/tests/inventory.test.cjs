const {test} = require('node:test');
const assert = require('node:assert/strict');
require('../inventory.js');

const cdx = components => Inventory.read({bomFormat: 'CycloneDX', specVersion: '1.5', components});
const item = (name, version = '', extra = {}) =>
  ({name, version, supplier: '', license: '', ref: '', ...extra});

test('CycloneDX includes nested declarations, labels, and license expressions only', () => {
  const doc = cdx([{
    name:'ui', group:'@studio', version:'3', supplier:{name:'Studio', url:['https://example.invalid/']},
    licenses:[{expression:'MIT OR Apache-2.0'}],
    'bom-ref':'a-3', components:[{
      name:'widget', version:'1.2.3',
      purl:'pkg:npm/widget@1.2.3?repository_url=https://example.invalid/repo',
      licenses:[{license:{name:'MIT'}}, {license:{id:'Apache-2.0'}}, {license:{id:'MIT'}}]
    }]
  }]);
  assert.equal(doc.format, 'CycloneDX');
  assert.deepEqual(doc.items, [
    item('@studio/ui','3',{supplier:'Studio',license:'MIT OR Apache-2.0',ref:'a-3'}),
    item('widget','1.2.3',{license:'Apache-2.0 / MIT',ref:'pkg:npm/widget@1.2.3'})
  ]);
  assert.doesNotMatch(JSON.stringify(doc), /example\.invalid/);
});

test('SPDX 2.x respects declared licenses and ignores download references and unrelated metadata', () => {
  const r = Inventory.read({
    spdxVersion:'SPDX-2.3', documentNamespace:'https://example.invalid/repo',
    packages:[
      {name:'a', versionInfo:'2.9', supplier:'Organization: Example', licenseDeclared:'MIT',
       licenseConcluded:'Apache-2.0', SPDXID:'SPDXRef-1', downloadLocation:'https://example.invalid/file'},
      {name:'b', supplier:'NOASSERTION', licenseDeclared:'NOASSERTION', licenseConcluded:'BSD-3-Clause'},
      {name:'c', SPDXID:'https://example.invalid/', supplier:'192.0.2.5'}
    ]
  });
  assert.equal(r.format, 'SPDX 2.3');
  assert.deepEqual(r.items, [
    item('a','2.9',{supplier:'Organization: Example',license:'MIT',ref:'SPDXRef-1'}),
    item('b','',{license:'BSD-3-Clause'}), item('c')
  ]);
});

for (const lockfileVersion of [2,3]) {
  test('package-lock v' + lockfileVersion + ' preserves scoped and nested versions without root or link copies', () => {
    const r = Inventory.read({lockfileVersion, packages:{
      '':{name:'application'}, 'node_modules/root':{version:'1',license:'MIT'},
      'node_modules/root/node_modules/@team/button':{version:'3'},
      'node_modules/@team/button':{version:'2',resolved:'https://example.invalid/repo'},
      'node_modules/other/node_modules/@team/button':{version:'2'},
      'node_modules/local':{link:true,resolved:'workspaces/lib'},
      'workspaces/lib':{name:'local',version:'1',license:{type:'ISC'}},
    }});
    assert.equal(r.format, 'npm package-lock v' + lockfileVersion);
    assert.deepEqual(r.items, [
      item('@team/button','2'),item('@team/button','3'),item('local','1',{license:'ISC'}),
      item('root','1',{license:'MIT'})
    ]);
  });
}

test('duplicates collapse deterministically, including changed document IDs', () => {
  const data = ['z-ref', '', 'a-ref'].map(ref => ({name:'a',version:'1','bom-ref':ref}));
  const first = cdx(data), reversed = cdx(data.slice().reverse());
  assert.deepEqual(first, reversed);
  assert.deepEqual(first.items, [item('a','1',{ref:'a-ref'})]);
  assert.deepEqual(Inventory.diff(first.items, [item('a','1'),item('a','1',{ref:'b-ref'})]),
    {added:[],removed:[],changed:[],same:1});
});

test('diff pairs same versions first, keeps unchanged versions and reports unmatched extras', () => {
  const left = [
    item('keep','1'),item('lib','1'),item('lib','2',{supplier:'Core'}),
    item('lib','3'),item('gone','1'),item('drop','1'),item('drop','3')
  ];
  const right = [
    item('keep','1'),item('lib','3'),item('lib','2',{supplier:'New'}),
    item('lib','4'),item('drop','1'),item('extra','1'),item('extra','2')
  ];
  const result = Inventory.diff(left, right);
  assert.deepEqual(result, {
    same:3,
    added:[item('extra','1'),item('extra','2')],
    removed:[item('drop','3'),item('gone','1')],
    changed:[
      {before:item('lib','1'),after:item('lib','4')},
      {before:item('lib','2',{supplier:'Core'}),after:item('lib','2',{supplier:'New'})}
    ]
  });
  assert.deepEqual(Inventory.diff(left.slice().reverse(), right.slice().reverse()), result);
  assert.equal(left[0].name, 'keep');
});

test('malformed input, invalid field sizes and excessive lists fail with readable errors', () => {
  for (const source of [null, [], {spdxVersion:'SPDX-3.0'}, {lockfileVersion:1}, {lockfileVersion:3,packages:[]}]) {
    assert.throws(() => Inventory.read(source), /[가-힣]/);
  }
  assert.throws(() => cdx([{}]), /이름/);
  assert.throws(() => cdx([{name:'a',components:{}}]), /중첩/);
  for (const [key,limit] of Object.entries({name:256,version:128,supplier:256,license:256,ref:512})) {
    assert.throws(() => Inventory.diff([item('a','',{[key]:'a'.repeat(limit+1)})],[]), new RegExp(String(limit)));
  }
  const many = Array(10000).fill({name:'a'});
  assert.deepEqual(cdx(many).items, [item('a')]);
  assert.throws(() => cdx([{name:'b',components:many}]), /10,000/);
});
