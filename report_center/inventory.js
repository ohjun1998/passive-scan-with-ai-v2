// Purely local declarations. Nothing here resolves packages or follows references.
(() => {
  'use strict';

  const LIMIT = 10000;
  const fields = {name: 256, version: 128, supplier: 256, license: 256, ref: 512};
  const labels = {name: '이름', version: '버전', supplier: '공급자', license: '라이선스', ref: '참조'};
  const object = x => x !== null && typeof x === 'object' && !Array.isArray(x);
  const compare = (a, b) => a < b ? -1 : a > b ? 1 : 0;
  const byDeclaration = (a, b) => compare(a.name, b.name) || compare(a.version, b.version) ||
    compare(a.supplier, b.supplier) || compare(a.license, b.license);
  const identity = x => JSON.stringify([x.name, x.version, x.supplier, x.license]);

  function checkCount(length) {
    if (length > LIMIT) throw Error('구성 요소는 한 문서에 10,000개까지 불러올 수 있습니다.');
  }

  function text(value) {
    if (typeof value !== 'string') return '';
    const s = value.trim().normalize('NFC');
    if (s === 'NOASSERTION' || /\/\/|\b(?:file|mailto|data):|(?:^|[<(\s])[^@\s:/]+@[^@\s:/]+\.[a-z]{2,}/i.test(s)) return '';
    return s.replace(/\s+/g, ' ');
  }

  function field(key, value) {
    const s = text(value);
    if ((key === 'supplier' || key === 'ref') && /^(?:\d{1,3}\.){3}\d{1,3}(?::\d+)?$/.test(s)) return '';
    if (key === 'name' && !s) throw Error('이름이 없는 구성 요소가 있습니다. 문서를 확인해 주세요.');
    if (s.length > fields[key]) throw Error(labels[key] + ' 항목은 ' + fields[key] + '자 이하여야 합니다.');
    return s;
  }

  // Multiple installation paths and changing document IDs do not change a declaration.
  function canonical(rows) {
    if (!Array.isArray(rows)) throw Error('구성 요소 목록이 배열 형식이어야 합니다.');
    checkCount(rows.length);
    const result = new Map();
    for (const row of rows) {
      if (!object(row)) throw Error('구성 요소 항목이 올바른 형식이 아닙니다.');
      const item = {};
      for (const key of Object.keys(fields)) item[key] = field(key, row[key]);
      const key = identity(item), old = result.get(key);
      if (!old || (item.ref && (!old.ref || item.ref < old.ref))) result.set(key, item);
    }
    return [...result.values()].sort(byDeclaration);
  }

  // A list of identifiers is displayed as a list. Only a declared expression
  // carries a logical operator such as AND or OR.
  function licenses(values) {
    const names = new Set();
    let length = 0;
    for (const value of values) {
      const license = value?.license ?? value;
      const name = field('license', text(value?.expression) || text(license?.id) ||
        text(license?.name) || text(license?.type) || text(license));
      if (!name || names.has(name)) continue;
      length += name.length + (names.size ? 3 : 0);
      if (length > fields.license) throw Error('라이선스 항목은 256자 이하여야 합니다.');
      names.add(name);
    }
    return [...names].sort().join(' / ');
  }

  function cycloneDX(components) {
    if (!Array.isArray(components)) throw Error('CycloneDX의 components 목록을 확인해 주세요.');
    checkCount(components.length);
    const work = components.slice(), rows = [];
    for (let i = 0; i < work.length; i++) {
      const c = work[i];
      if (!object(c)) throw Error('CycloneDX 구성 요소 형식을 확인해 주세요.');
      const name = field('name', c.name), group = text(c.group);
      const purl = value => typeof value === 'string' && value.startsWith('pkg:')
        ? value.split(/[?#]/, 1)[0] : '';
      rows.push({
        name: group && !name.startsWith(group + '/') ? group + '/' + name : name,
        version: c.version,
        supplier: text(c.supplier?.name) || text(c.supplier),
        license: licenses(Array.isArray(c.licenses) ? c.licenses : []),
        ref: purl(c['bom-ref']) || text(c['bom-ref']) || purl(c.purl)
      });
      if (c.components != null) {
        if (!Array.isArray(c.components)) throw Error('중첩된 구성 요소 목록을 확인해 주세요.');
        checkCount(work.length + c.components.length);
        work.push(...c.components);
      }
    }
    return rows;
  }

  function spdx(packages) {
    if (!Array.isArray(packages)) throw Error('SPDX의 packages 목록을 확인해 주세요.');
    checkCount(packages.length);
    return packages.map(p => ({
      name: p?.name,
      version: p?.versionInfo,
      supplier: p?.supplier,
      license: text(p?.licenseDeclared) || text(p?.licenseConcluded),
      ref: p?.SPDXID
    }));
  }

  function npm(packages) {
    if (!object(packages)) throw Error('package-lock의 packages 항목을 확인해 주세요.');
    const rows = [];
    for (const path of Object.keys(packages)) {
      if (path === '') continue; // Root project, not a dependency.
      const p = packages[path];
      if (!object(p)) throw Error('package-lock 구성 요소 형식을 확인해 주세요.');
      if (p.link === true) continue; // The workspace declaration is listed separately.
      checkCount(rows.length + 1);
      const marker = '/node_modules/', key = '/' + path;
      const index = key.lastIndexOf(marker);
      const inferred = index < 0 ? '' : key.slice(index + marker.length);
      const license = p.license ?? p.licenses;
      rows.push({
        name: text(p.name) || inferred,
        version: p.version,
        license: licenses(Array.isArray(license) ? license : [license])
      });
    }
    return rows;
  }

  function read(data) {
    if (!object(data)) throw Error('JSON 객체로 저장한 구성 요소 명세서를 선택해 주세요.');
    if (data.bomFormat === 'CycloneDX')
      return {format: 'CycloneDX', items: canonical(cycloneDX(data.components))};
    if (typeof data.spdxVersion === 'string' && /^SPDX-2\.\d{1,2}$/.test(data.spdxVersion))
      return {format: data.spdxVersion.replace('-', ' '), items: canonical(spdx(data.packages))};
    if ([2, 3].includes(data.lockfileVersion))
      return {format: 'npm package-lock v' + data.lockfileVersion, items: canonical(npm(data.packages))};
    throw Error('CycloneDX JSON, SPDX 2.x JSON 또는 npm package-lock v2·v3 문서를 선택해 주세요.');
  }

  function diff(previousItems, currentItems) {
    let removed = canonical(previousItems), added = canonical(currentItems);
    const changed = [];
    let same = 0;

    // First cancel exact matches. Pair remaining versions without collapsing
    // multiple declarations of a single package to one Map entry.
    function match(key, exact = false) {
      const buckets = new Map(), used = new Set();
      for (let i = added.length - 1; i >= 0; i--) {
        const k = key(added[i]);
        if (!buckets.has(k)) buckets.set(k, []);
        buckets.get(k).push(added[i]);
      }
      removed = removed.filter(before => {
        const after = buckets.get(key(before))?.pop();
        if (!after) return true;
        used.add(after);
        if (exact) same++;
        else changed.push({before, after});
        return false;
      });
      added = added.filter(item => !used.has(item));
    }
    match(identity, true);
    match(x => JSON.stringify([x.name, x.version]));
    match(x => JSON.stringify([x.name, x.supplier, x.license]));
    match(x => x.name);
    changed.sort((a, b) => byDeclaration(a.before, b.before));
    return {added, removed, changed, same};
  }

  globalThis.Inventory = Object.freeze({read, diff});
})();
