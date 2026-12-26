(() => {
  'use strict';

  const FORMAT = 'report-center-3';
  const STORE = 'reports';
  const has = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);
  const isObject = value => value !== null && typeof value === 'object' && !Array.isArray(value);

  function idOf(id) {
    if (typeof id !== 'string' || !/^[a-f0-9]{64}$/i.test(id)) {
      throw new Error('보고서 식별자가 올바르지 않습니다.');
    }
    return id.toLowerCase();
  }

  function defaults(report) {
    return {
      title: report.run ? '보고서 #' + report.run : '보고서 ' + report.date.slice(0, 10),
      folder: '', tags: [], note: '', star: false, trash: false, state: 'unread', owner: ''
    };
  }

  function text(value, limit, label, multiline = false) {
    if (typeof value !== 'string' || value.length > limit || value.includes('\0') ||
        (!multiline && /[\r\n]/.test(value))) {
      throw new Error(label + ' 입력값을 확인해 주세요. 최대 ' + limit + '자입니다.');
    }
    return multiline ? value : value.trim();
  }

  // Never merge arbitrary input keys into a stored summary.
  function metadata(changes) {
    if (!isObject(changes)) throw new Error('보고서 관리 정보의 형식이 잘못되었습니다.');
    const patch = {};
    for (const [key, value] of Object.entries(changes)) {
      switch (key) {
        case 'title':
          patch.title = text(value, 160, '제목');
          if (!patch.title) throw new Error('보고서 제목을 입력해 주세요.');
          break;
        case 'folder': patch.folder = text(value, 80, '폴더'); break;
        case 'owner': patch.owner = text(value, 80, '담당자'); break;
        case 'note': patch.note = text(value, 10000, '메모', true); break;
        case 'tags':
          if (!Array.isArray(value) || value.length > 8) throw new Error('태그는 최대 8개까지 입력할 수 있습니다.');
          patch.tags = [...new Set(Array.from(value, tag => text(tag, 40, '태그')))];
          if (patch.tags.includes('')) throw new Error('빈 태그는 저장할 수 없습니다.');
          break;
        case 'star':
        case 'trash':
          if (typeof value !== 'boolean') throw new Error('즐겨찾기 또는 휴지통 값이 잘못되었습니다.');
          patch[key] = value;
          break;
        case 'state':
          if (!['unread', 'reading', 'done'].includes(value)) throw new Error('읽기 상태가 잘못되었습니다.');
          patch.state = value;
          break;
        default: throw new Error('변경할 수 없는 항목이 포함되어 있습니다.');
      }
    }
    return patch;
  }

  function storageError(error) {
    return error?.name === 'QuotaExceededError'
      ? new Error('브라우저 저장 공간이 부족합니다. 여유 공간을 확보한 뒤 다시 시도해 주세요.')
      : new Error('이 브라우저의 로컬 보관함을 사용할 수 없습니다. 저장 권한을 확인해 주세요.');
  }

  function open() {
    return new Promise((resolve, reject) => {
      let request;
      try { request = indexedDB.open(FORMAT, 1); }
      catch (error) { reject(storageError(error)); return; }
      let blocked = false;
      request.onblocked = () => {
        blocked = true;
        reject(new Error('보관함을 사용 중인 다른 탭을 닫고 다시 시도해 주세요.'));
      };
      request.onupgradeneeded = () => request.result.createObjectStore(STORE, {keyPath: 'id'});
      request.onerror = () => reject(storageError(request.error));
      request.onsuccess = () => {
        const db = request.result;
        db.onversionchange = () => db.close();
        if (blocked) db.close();
        else resolve(db);
      };
    });
  }

  // Resolve only on commit, including any writes queued from read callbacks.
  async function transact(mode, work) {
    const db = await open();
    try {
      return await new Promise((resolve, reject) => {
        let tx, result, failure;
        try {
          tx = db.transaction(STORE, mode);
          tx.oncomplete = () => resolve(result);
          tx.onabort = () => reject(failure || storageError(tx.error));
          work(tx.objectStore(STORE), value => { result = value; }, error => {
            failure = error;
            tx.abort();
          });
        } catch (error) {
          if (tx) tx.abort();
          reject(storageError(error));
        }
      });
    } finally {
      db.close();
    }
  }

  function load() {
    return transact('readonly', (store, done) => {
      const request = store.getAll();
      request.onsuccess = () => done(request.result);
    });
  }

  async function insert(reports, restoreMetadata) {
    if (!Array.isArray(reports)) throw new Error('보고서 목록의 형식이 잘못되었습니다.');
    // Complete hashing and validation before opening a single atomic transaction.
    const items = new Map();
    for (const raw of reports) {
      if (!isObject(raw)) throw new Error('잘못된 보고서가 포함되어 있습니다.');
      const id = idOf(raw.id);
      let report;
      try { report = await globalThis.Metrics.restore(raw); }
      catch { throw new Error('보고서 요약을 검증하지 못했습니다. 원본 파일을 확인해 주세요.'); }
      if (!report || id !== idOf(report.id)) throw new Error('보고서 식별자가 내용과 일치하지 않습니다.');
      const fields = defaults(report);
      if (restoreMetadata) {
        for (const key of Object.keys(fields)) if (has(raw, key)) fields[key] = raw[key];
      }
      const clean = {...report, id, ...metadata(fields)};
      if (!items.has(id)) items.set(id, clean);
    }
    if (!items.size) return 0;
    return transact('readwrite', (store, done) => {
      let inserted = 0;
      for (const item of items.values()) {
        const request = store.getKey(item.id);
        request.onsuccess = () => {
          if (request.result === undefined) {
            store.add(item);
            inserted++;
          }
          done(inserted);
        };
      }
    });
  }

  async function edit(id, changes) {
    const key = idOf(id);
    const patch = metadata(changes);
    return transact('readwrite', (store, done, abort) => {
      const request = store.get(key);
      request.onsuccess = () => {
        if (!request.result) return abort(new Error('보관함에서 보고서를 찾지 못했습니다.'));
        const updated = {...request.result, ...patch};
        store.put(updated);
        done(updated);
      };
    });
  }

  async function backup(ids = null) {
    if (ids !== null && !Array.isArray(ids) && !(ids instanceof Set)) {
      throw new Error('백업할 보고서 목록을 확인해 주세요.');
    }
    const selected = ids === null ? null : new Set(Array.from(ids, idOf));
    const all = await load();
    const reports = selected ? all.filter(item => selected.has(item.id)) : all;
    if (selected && reports.length !== selected.size) throw new Error('선택한 보고서 중 일부를 찾지 못했습니다.');
    return JSON.stringify({format: FORMAT, reports});
  }

  async function restore(jsonString) {
    let data;
    try { if (typeof jsonString === 'string') data = JSON.parse(jsonString); }
    catch { throw new Error('백업 파일을 읽을 수 없습니다. JSON 형식을 확인해 주세요.'); }
    if (!isObject(data) || data.format !== FORMAT || !Array.isArray(data.reports)) {
      throw new Error('지원하지 않는 보관함 백업 형식입니다.');
    }
    return insert(data.reports, true);
  }

  globalThis.Shelf = Object.freeze({load, add: reports => insert(reports, false), edit, backup, restore});
})();
