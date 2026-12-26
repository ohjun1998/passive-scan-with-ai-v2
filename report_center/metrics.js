// Only the precomputed summary is portable. Never load or evaluate the source page.
(() => {
  'use strict';
  const OPEN = '<script type="application/json" id="report-data">';
  const CLOSE = '<' + '/script>';
  const CHUNK = 64 * 1024, LIMIT = 16 * 1024 * 1024;
  const count = value => Number.isSafeInteger(value) && value >= 0;
  const nullable = value => count(value) ? value : null;
  const hash = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
  const stages = ['basic', 'final', 'recovered', 'unknown'];
  const modes = ['collect', 'full', 'unknown'];
  const warn = {
    date: '시간대가 없어 UTC로 해석한 뒤 한국 시각으로 표시합니다.',
    fallback: '고유 건수를 확인할 수 없습니다. 요약 행 수만으로는 중복 여부와 기록률을 계산할 수 없습니다.',
    input: '입력 건수를 확인할 수 없어 중복 건수를 계산하지 않았습니다.',
    totals: '입력 건수와 고유·중복 건수의 합이 달라 입력·중복 건수를 숨겼습니다.',
    coverage: '응답 집계의 분모 또는 기록 수가 맞지 않아 기록률을 표시할 수 없습니다.',
    missing: '응답 집계가 없어 기록률을 계산하지 않았습니다.',
    mode: '실행 방식을 확인할 수 없어 기록률을 계산하지 않았습니다.',
    stage: '보고서 종류를 확인할 수 없어 비교하지 않습니다.'
  };
  const messages = new Set(Object.values(warn));
  const skipped = n => '날짜 또는 집계 정보가 불완전한 기록 ' + n + '건을 건너뛰었습니다.';

  async function digest(data) {
    if (!globalThis.crypto?.subtle) {
      throw Error('브라우저의 로컬 파일 또는 로컬 서버에서 열어 주세요.');
    }
    const bytes = new TextEncoder().encode(JSON.stringify(data));
    const buffer = await globalThis.crypto.subtle.digest('SHA-256', bytes);
    return Array.from(new Uint8Array(buffer), n => n.toString(16).padStart(2, '0')).join('');
  }

  // Retain only a tag-length overlap. Repeatedly concatenating and scanning
  // the whole prefix would flatten large strings once per chunk.
  async function manifest(file) {
    const decoder = new TextDecoder();
    const parts = [];
    let overlap = '', opened = false;
    const end = Math.min(file.size, LIMIT);
    for (let start = 0; start < end; start += CHUNK) {
      const bytes = await file.slice(start, Math.min(end, start + CHUNK)).arrayBuffer();
      let text = overlap + decoder.decode(bytes, {stream: true});
      if (!opened) {
        const pos = text.indexOf(OPEN);
        if (pos < 0) {
          overlap = text.slice(1 - OPEN.length);
          continue;
        }
        text = text.slice(pos + OPEN.length);
        opened = true;
      }
      const close = text.indexOf(CLOSE);
      if (close < 0) {
        parts.push(text.slice(0, 1 - CLOSE.length));
        overlap = text.slice(1 - CLOSE.length);
        continue;
      }
      parts.push(text.slice(0, close));
      try {
        return JSON.parse(parts.join(''));
      } catch {
        throw Error('보고서 요약 데이터가 올바른 JSON 형식이 아닙니다.');
      }
    }
    if (file.size > LIMIT) throw Error('파일 앞부분 16MB 안에서 완전한 요약을 찾지 못했습니다.');
    throw Error(opened ? '보고서 요약이 중간에 끊겼습니다.' : '요약이 포함된 HTML 보고서를 선택해 주세요.');
  }

  function iso(date, warnings) {
    if (typeof date !== 'string') return null;
    const match = /^(\d{4}-\d\d-\d\d)[T ](?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d+)?)?(Z|[+-]\d\d:\d\d)?$/.exec(date);
    if (!match) return null;
    const day = Date.parse(match[1]);
    if (!Number.isFinite(day) || new Date(day).toISOString().slice(0, 10) !== match[1]) return null;
    if (!match[2]) warnings.push(warn.date);
    const ms = Date.parse(date.replace(' ', 'T') + (match[2] ? '' : 'Z'));
    return Number.isFinite(ms) ? new Date(ms).toISOString() : null;
  }

  async function normalize(entry) {
    const h = entry?.head, warnings = [];
    const date = iso(h?.generated, warnings);
    if (!date) return null;
    const run = count(h.runId) || (typeof h.runId === 'string' && /^\d{1,32}$/.test(h.runId))
      ? String(h.runId) : '';
    const stageValue = h.reportStage === 'preliminary' ? 'basic' : (h.reportStage ?? 'final');
    const stage = stages.includes(stageValue) ? stageValue : 'unknown';
    if (stage === 'unknown') warnings.push(warn.stage);
    const modeValue = h.executionOptions?.mode || h.requestLoad?.mode;
    const mode = modes.includes(modeValue) ? modeValue : 'unknown';
    const validGroup = Array.isArray(h.scope) && h.scope.length &&
      h.scope.every(v => typeof v === 'string' && v.trim());
    const group = validGroup ? await digest([...new Set(h.scope)].sort()) : '';
    const rows = h.urlCollection;
    const unique = nullable(rows?.uniqueUrls);
    let total = nullable(rows?.inputRows);
    let duplicates = null;
    if (unique === null) {
      // The row count in summary is neither an input nor a verified unique count.
      if (total === null && !count(entry.summary?.urlCount)) return null;
      warnings.push(warn.fallback);
    } else if (total === null) {
      warnings.push(warn.input);
    } else if (total < unique || (unique === 0 && total !== 0) || (rows.mergedRows != null && rows.mergedRows !== total - unique)) {
      total = null;
      warnings.push(warn.totals);
    } else {
      duplicates = total - unique;
    }
    const coverage = h.urlCoverage;
    let recorded = null;
    if (mode === 'unknown') warnings.push(warn.mode);
    if (mode === 'full' && unique !== null) {
      const n = coverage?.counts?.response;
      if (coverage?.total == null || n == null) warnings.push(warn.missing);
      else if (coverage.total !== unique || !count(n) || n > unique) warnings.push(warn.coverage);
      else recorded = n;
    }
    return {run, date, stage, mode, group, total, unique, duplicates, recorded, warnings};
  }

  async function read(file) {
    const data = await manifest(file);
    if (data?.schema !== 2 || !Array.isArray(data.runs)) {
      throw Error('요약 형식을 지원하지 않습니다. 형식 2의 HTML 보고서를 선택해 주세요.');
    }
    if (data.runs.length > 10000) throw Error('한 번에 불러올 수 있는 보고서는 1만 건입니다.');
    const results = [];
    for (const entry of data.runs) {
      const normalized = await normalize(entry);
      if (normalized) results.push(normalized);
    }
    if (!results.length) throw Error('날짜와 집계 정보가 모두 기록된 요약이 없습니다.');
    const omitted = data.runs.length - results.length;
    if (omitted) results[0].warnings.push(skipped(omitted));
    for (const row of results) row.id = await digest(row);
    return results;
  }

  // Reject inconsistent backup fields even if the caller has recomputed the ID.
  async function restore(record) {
    const {id, run, date, stage, mode, group, total, unique, duplicates, recorded, warnings} = record || {};
    if (!hash(id) || typeof run !== 'string' || !/^\d{0,32}$/.test(run) ||
        typeof date !== 'string' || iso(date, []) !== date || !stages.includes(stage) ||
        !modes.includes(mode) || (group !== '' && !hash(group)) ||
        (total !== null && !count(total)) || (unique !== null && !count(unique)) ||
        (unique === 0 && total > 0) ||
        !(total === null || unique === null ? duplicates === null : count(duplicates) && total - unique === duplicates) ||
        !(recorded === null || (mode === 'full' && count(unique) && count(recorded) && recorded <= unique)) ||
        !Array.isArray(warnings) || warnings.length > messages.size + 1 ||
        (unique === null) !== warnings.includes(warn.fallback) ||
        !warnings.every(w => typeof w === 'string' && (messages.has(w) ||
          /^날짜 또는 집계 정보가 불완전한 기록 [1-9]\d{0,3}건을 건너뛰었습니다\.$/.test(w)))) {
      throw Error('백업의 집계 항목이나 형식이 올바르지 않습니다.');
    }
    const clean = {run, date, stage, mode, group, total, unique, duplicates, recorded, warnings: [...warnings]};
    if (await digest(clean) !== id) throw Error('백업의 보고서 식별자와 집계 값이 일치하지 않습니다.');
    return {...clean, id};
  }

  function reason(a, b) {
    if (!a || !b) return '비교할 보고서 두 건을 선택해 주세요.';
    if (a.id === b.id) return '서로 다른 보고서를 선택해 주세요.';
    if (a.stage !== 'final' || b.stage !== 'final') return '최종 보고서끼리만 비교할 수 있습니다.';
    if (a.mode === 'unknown' || b.mode === 'unknown') return '실행 방식을 확인할 수 없습니다.';
    if (a.mode !== b.mode) return '실행 방식이 서로 다릅니다.';
    if (!a.group || !b.group) return '집계 범위를 확인할 수 없습니다.';
    if (a.group !== b.group) return '집계 범위가 서로 다릅니다.';
    if ([a, b].some(r => r.warnings.includes(warn.fallback) || r.warnings.includes(warn.totals)))
      return '고유 건수의 집계 기준을 확인할 수 없습니다.';
    return '';
  }

  function values({total, unique, duplicates, recorded}) {
    const missing = count(recorded) && count(unique) ? unique - recorded : null;
    const rate = missing === null || !unique ? null : 100 * (recorded / unique);
    return {total, unique, duplicates, recorded, missing, rate};
  }

  globalThis.Metrics = Object.freeze({read, restore, reason, values});
})();
