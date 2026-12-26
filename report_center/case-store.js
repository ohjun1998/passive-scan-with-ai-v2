// Management records use their own database so older report readers can still open Shelf v1.
(() => {
  'use strict';
  const database = 'report-center-management';
  const format = 'report-center-ledger-1';
  const table = 'entries';
  const conflict = '다른 창에서 이 항목을 변경했습니다. 새로고침한 후 다시 열어 주세요.';
  const duplicate = '같은 관리 번호 또는 같은 항목이 이미 있습니다. 기존 항목을 열어 수정하세요.';
  const normalize = value => value.normalize('NFC').trim().toLowerCase();

  function uniqueKey(kind, data) {
    if (kind === 'ticket') {
      return JSON.stringify(data.ref ? ['ref', normalize(data.ref)] :
        ['title', data.reportId, normalize(data.title), data.opened]);
    }
    if (kind === 'control') {
      return JSON.stringify([kind, normalize(data.framework), normalize(data.ref || data.title), data.reportId]);
    }
    return kind + ':' + data.id;
  }

  function entry(kind, data, archived = false) {
    const row = {kind, key: kind + ':' + data.id, data, archived, revision: crypto.randomUUID()};
    if (!archived) row.uniqueKey = uniqueKey(kind, data);
    return row;
  }

  function open() {
    return new Promise((resolve, reject) => {
      const request = indexedDB.open(database, 1);
      request.onupgradeneeded = () => {
        const store = request.result.createObjectStore(table, {keyPath: 'key'});
        store.createIndex('uniqueKey', 'uniqueKey', {unique: true});
      };
      request.onerror = () => reject(Error('조치 기록 저장소를 열 수 없습니다.'));
      request.onsuccess = () => {
        const db = request.result;
        db.onversionchange = () => db.close();
        resolve(db);
      };
    });
  }

  async function transaction(mode, run) {
    const db = await open();
    try {
      return await new Promise((resolve, reject) => {
        const tx = db.transaction(table, mode);
        let output, failure;
        tx.oncomplete = () => resolve(output);
        tx.onabort = () => {
          const message = tx.error?.name === 'ConstraintError' ? duplicate : '저장을 완료할 수 없습니다. 브라우저 저장 공간을 확인하세요.';
          reject(failure || Error(message));
        };
        run(tx.objectStore(table), result => {output = result;}, message => {
          failure = Error(message);
          tx.abort();
        });
      });
    } finally {
      db.close();
    }
  }

  function load() {
    return transaction('readonly', (store, finish) => {
      const request = store.getAll();
      request.onsuccess = () => finish(request.result);
    });
  }

  function put(kind, data, prior = null, archived = false) {
    const row = entry(kind, data, archived);
    return transaction('readwrite', (store, finish, abort) => {
      const request = store.get(row.key);
      request.onsuccess = () => {
        const saved = request.result;
        if (prior && (row.key !== prior.key || saved?.revision !== prior.revision)) return abort(conflict);
        if (!prior && saved) return abort('이미 등록된 자료입니다. 보관 처리한 항목도 확인해 주세요.');
        store.put(row);
        finish(row);
      };
    });
  }

  async function hash(items) {
    const bytes = new TextEncoder().encode(JSON.stringify(items));
    const digest = await crypto.subtle.digest('SHA-256', bytes);
    return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2,'0')).join('');
  }

  function field(value, max) {
    if (typeof value !== 'string' || value.length > max || /[\x00-\x1f]/.test(value)) {
      throw Error('구성품 정보의 길이나 형식을 확인하세요.');
    }
    return value;
  }

  async function inventory(name, collection, importedAt = new Date().toISOString()) {
    if (!Array.isArray(collection.items) || collection.items.length > 10000 ||
        new Date(importedAt).toISOString() !== importedAt) throw Error('구성품 명세 형식을 확인하세요.');
    const items = collection.items.map(item => ({
      name: field(item.name, 256), version: field(item.version, 128),
      supplier: field(item.supplier, 256), license: field(item.license, 256), ref: field(item.ref, 512)
    }));
    if (items.some(item => !item.name.trim())) throw Error('구성품 이름이 없습니다.');
    const id = await hash(items);
    return {id, name: field(name, 256), format: field(collection.format, 60), importedAt, items};
  }

  async function restoreEntry({kind, data, archived}) {
    if (typeof archived !== 'boolean') throw Error('보관 상태가 잘못되었습니다.');
    let clean;
    switch (kind) {
      case 'ticket': clean = Ledger.restoreTicket(data); break;
      case 'control': clean = Ledger.restoreControl(data); break;
      case 'assets':
        if (archived || data.id !== 'registers') throw Error('자산 대장 식별자를 확인하세요.');
        clean = {id:'registers', ...Registers.validate({registry:data.registry, release:data.release})};
        break;
      case 'inventory':
        clean = await inventory(data.name, data, data.importedAt);
        if (clean.id !== data.id) throw Error('구성품 명세의 저장 내용이 달라졌습니다.');
        break;
      default: throw Error('지원하지 않는 관리 항목입니다.');
    }
    return entry(kind, clean, archived);
  }

  async function backup() {
    const rows = (await load()).map(({kind, data, archived}) => ({kind, data, archived}));
    return JSON.stringify({format, rows, checksum:await hash(rows)});
  }

  // Validate the entire backup before writing. A retry never overwrites newer work.
  async function restore(payload) {
    if (payload?.format !== format || !Array.isArray(payload.rows) ||
        await hash(payload.rows) !== payload.checksum) throw Error('관리 백업의 형식 또는 파일 내용이 올바르지 않습니다.');
    const rows = [];
    for (const record of payload.rows) rows.push(await restoreEntry(record));
    return transaction('readwrite', (store, finish) => {
      const request = store.getAll();
      request.onsuccess = () => {
        const existing = new Set(request.result.map(row => row.key));
        const occupied = new Set(request.result.map(row => row.uniqueKey).filter(Boolean));
        let inserted = 0;
        for (const row of rows) {
          if (existing.has(row.key) || occupied.has(row.uniqueKey)) continue;
          store.add(row);
          existing.add(row.key);
          if (row.uniqueKey) occupied.add(row.uniqueKey);
          inserted++;
        }
        finish({inserted, skipped:rows.length - inserted});
      };
    });
  }

  globalThis.CaseStore = Object.freeze({format, load, put, inventory, backup, restore});
})();
