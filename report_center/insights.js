// Questions with exact answers never enter the inference path.
(() => {
  'use strict';
  const labels = {total:'전체 입력', unique:'고유 URL', duplicates:'중복 병합', recorded:'HTTP 기록',
                  missing:'기록 외 항목', rate:'HTTP 기록률'};
  const keys = Object.keys(labels);
  const number = n => n == null ? '—' : n.toLocaleString('ko-KR', {maximumFractionDigits:2});
  function format(key, n) {
    return n == null ? '미집계' : number(n) + (key === 'rate' ? '%' : '건');
  }
  function change(key, now, before) {
    if (now == null || before == null) return '비교 불가';
    const diff = now - before;
    if (!diff) return '변동 없음';
    const val = key === 'rate' && Math.abs(diff) < .005
      ? '0.01%p 미만' : number(Math.abs(diff)) + (key === 'rate' ? '%p' : '건');
    return val + (diff > 0 ? ' 증가' : ' 감소');
  }
  function reply(question, current, prior) {
    const q = question.toLowerCase().replace(/\s/g,'');
    const compare = /비교|이전|직전|증감|변화|늘었|줄었|차이|증가|감소/.test(q);
    const use = new Set();
    const ratio = /비율|퍼센트|기록률|기록율|응답률|응답율|%/.test(q);
    const missing = /기록외|미기록|누락/.test(q);
    const deduped = /중복(?:을)?(?:제거|제외)(?:한|후)/.test(q);
    const duplicate = /중복/.test(q) && !deduped;
    if (ratio && !missing && !duplicate) use.add('rate');
    if (duplicate) use.add('duplicates');
    if (deduped || /고유|유일|url|주소/.test(q)) use.add('unique');
    if (/전체|입력|원본|총행|총몇/.test(q)) use.add('total');
    if (missing) use.add('missing');
    if (!missing && !ratio && /응답|기록|http/.test(q)) use.add('recorded');
    if (!use.size && (compare || /통계|요약|집계|현황/.test(q))) keys.forEach(k=>use.add(k));
    if (!use.size) return null;
    if (compare) {
      const why = Metrics.reason(current, prior);
      if (why) return {text:why, keys:[], compare:false};
    }
    const values = Metrics.values(current);
    const prev = compare && Metrics.values(prior);
    const text = [...use].map(k=>{
      const suffix = compare ? '  ·  '+format(k,prev[k])+' → '+format(k,values[k])+'  ('+change(k,values[k],prev[k])+')'
                             : '  '+format(k,values[k]);
      return labels[k]+suffix;
    });
    // Missing and duplicate percentages have different denominators from each other.
    // A request for either of these must never show the response rate instead.
    if (ratio) {
      for (const [key, base] of [['missing','unique'],['duplicates','total']]) {
        if (!use.has(key)) continue;
        const percentage = v => v[base] && v[key] != null ? 100 * (v[key] / v[base]) : null;
        const now = percentage(values);
        const priorRate = compare ? percentage(prev) : null;
        const label = labels[key]+' 비율 ('+labels[base]+' 기준)  ';
        text.push(label + (compare ? format('rate',priorRate)+' → '+format('rate',now)+'  ('+
          change('rate',now,priorRate)+')' : format('rate',now)));
        use.add(base);
      }
    }
    if (use.has('rate') && values.rate != null) text.push('기록 '+number(values.recorded)+'건 ÷ 고유 URL '+number(values.unique)+'건');
    if (use.has('missing')) text.push('고유 건수에서 기록 건수를 뺀 값입니다. 생략이나 제외가 포함될 수 있습니다.');
    if (current.mode === 'collect') text.push('이 보고서는 HTTP 확인을 생략했습니다.');
    if (current.unique === null) text.push('고유 건수가 확인되지 않아 관련 비율을 계산할 수 없습니다.');
    return {text:text.join('\n'),keys:[...use],compare};
  }
  function csv(rows) {
    const escape = v => '"' + String(v ?? '').replaceAll('"','""') + '"';
    const data = [['생성 시각(UTC)','실행 번호','판본',...keys.map(k=>labels[k]+(k==='rate'?'(%)':''))],
      ...rows.map(r=>{
        const v = Metrics.values(r);
        return [r.date,r.run,r.stage,...keys.map(k=>k==='rate' && v[k]!=null
          ? v[k].toLocaleString('en-US',{useGrouping:false,minimumFractionDigits:2,maximumFractionDigits:2}) : v[k])];
      })];
    return '\ufeff'+data.map(row=>row.map(escape).join(',')).join('\r\n');
  }
  // Numeric consistency only. It cannot prove the interpretation of a sentence.
  function matchesCounts(text,report) {
    const {total,unique,duplicates,recorded,missing,rate}=Metrics.values(report);
    const counts=new Set([total,unique,duplicates,recorded,missing].filter(Number.isSafeInteger));
    const percents=[rate,unique?100*missing/unique:null,total?100*duplicates/total:null]
      .filter(Number.isFinite);
    const tokens=text.replace(/(\d),(?=\d{3}\b)/g,'$1').matchAll(/(-?\d+(?:\.\d+)?)\s*(%?)/g);
    for(const [,raw,unit] of tokens){
      const n=Number(raw);
      if(unit==='%'){
        const precision=Math.min(6,raw.split('.')[1]?.length||0);
        if(!percents.some(p=>Math.abs(p-n)<=0.5*10**(-precision)+1e-9))return false;
      }else if(!counts.has(n))return false;
    }
    return true;
  }
  globalThis.Insights = Object.freeze({labels,keys,number,format,change,reply,csv,matchesCounts});
})();
