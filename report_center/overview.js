'use strict';
function cards(){
  const a=Metrics.values(curr), b=prior&&Metrics.values(prior);
  const reason=Metrics.reason(curr,prior);
  return '<div class="cards">'+['total','unique','duplicates','rate'].map((key,i)=>{
    const val=a[key];
    const delta=reason||val==null||b[key]==null?'':change(key,val,b[key]);
    const tip=['중복을 포함한 행','중복을 제거한 건수','전체 입력 − 고유 URL','기록 건수 ÷ 고유 URL'][i];
    return `<article class="panel kpi"><div class="row"><b>${labels[key]}</b>${icon(['file','layers','copy','ring'][i])}</div>
    <div class="num">${number(val)}<small>${val==null?'':key==='rate'?'%':'건'}</small></div>
    <div class="minor">${delta?`<b>${delta}</b> · 기준 대비`:curr.mode==='collect'&&key==='rate'?'확인 생략':tip}</div></article>`;
  }).join('')+'</div>';
}
function quality(){
  const v=Metrics.values(curr);
  return `<article class="panel quality"><h2>HTTP 기록률</h2>
  <div class="donut" style="--percent:${v.rate||0}%"><div><strong>${v.rate===null?'—':number(v.rate)+'%'}</strong><span>${v.unique==null?'고유 건수 미집계':'전체 '+number(v.unique)+'건'}</span></div></div>
  <div class="row sub"><span><i></i>기록</span><b>${format('recorded',v.recorded)}</b></div>
  <div class="row sub"><span><i class="off"></i>기록 외</span><b>${format('missing',v.missing)}</b></div>
  <p class="minor">${curr.mode==='collect'?'HTTP 확인을 생략한 보고서입니다.':v.unique===0?'분모가 0이어서 기록률을 표시하지 않습니다.':'기록 외 항목에는 제외·생략·미확인이 포함될 수 있습니다.'}</p></article>`;
}
function range(){
  const end=Date.parse(curr.date);
  return live.filter(r=>r.id===selected || (!Metrics.reason(curr,r) && r.date<=curr.date && end-Date.parse(r.date)<days*86400000)).reverse();
}
function plot(){
  const all=range(), values=all.map(r=>Metrics.values(r)[metric]), known=values.filter(n=>n!==null);
  const header=`<div class="row plot-head"><h2>기록 추이</h2><div class="segments">${[7,30,90].map(n=>button('days',n+'일','',days===n?'on':'',n)).join('')}</div></div>
  <div class="line hints"><select id="metric" aria-label="추이 항목">${keys.map(k=>option(k,labels[k],metric)).join('')}</select><span>기간 내 집계 ${number(known.length)}건</span></div>`;
  if(known.length<2)return `<article class="panel">${header}<div class="nodata">${icon('chart',30)}<p>기간 내 같은 기준의 집계값이 두 건 이상 필요합니다.</p></div></article>`;
  const width=560, height=174,left=64,right=24;
  const max=Math.max(...known),min=Math.min(...known),pad=Math.max(1,(max-min)*.16);
  const high=metric==='rate'?Math.min(100,Math.ceil(max+pad)):Math.ceil(max+pad);
  const low=Math.max(0,Math.floor(min-pad));
  const x=i=>left+i*(width-left-right)/(values.length-1);
  const y=n=>12+(high-n)/(high-low)*height;
  let path='',dots='',lines='',axis='',labelLast=-100;
  const ticks=metric==='rate'?4:Math.min(4,high-low);
  for(let i=0;i<=ticks;i++){
    const v=high-(high-low)*i/ticks;
    const caption=metric==='rate'?number(Math.round(v*10)/10)+'%':Intl.NumberFormat('ko-KR',{notation:'compact',maximumFractionDigits:2}).format(Math.round(v));
    lines+=`<line x1="${left}" y1="${y(v)}" x2="${width-right}" y2="${y(v)}" stroke="var(--line)" stroke-dasharray="4 4"/><text x="${left-10}" y="${y(v)+4}" text-anchor="end">${caption}</text>`;
  }
  values.forEach((v,i)=>{
    if(v!==null){
      path+=(i>0&&values[i-1]!==null?'L':'M')+x(i)+' '+y(v);
      if(values.length<=45 || i===values.length-1) dots+=`<circle cx="${x(i)}" cy="${y(v)}" r="4" fill="var(--surface)" stroke="var(--green)" stroke-width="2.5"><title>${date(all[i])} · ${format(metric,v)}</title></circle>`;
    }
    if((x(i)-labelLast>=82 && width-right-x(i)>65)||i===values.length-1){
      axis+=`<text x="${x(i)}" y="212" text-anchor="middle">${short(all[i])}</text>`;
      labelLast=x(i);
    }
  });
  const fill=known.length===values.length?`<path d="${path}L${x(values.length-1)} 186L${left} 186Z" fill="url(#wash)"/>`:'';
  return `<article class="panel chart">${header}<svg viewBox="0 0 560 223" role="img" aria-label="${labels[metric]} · 최저 ${format(metric,min)}, 최고 ${format(metric,max)}">
    <defs><linearGradient id="wash" x1="0" y1="0" x2="0" y2="1"><stop stop-color="var(--green)" stop-opacity=".19"/><stop offset="1" stop-color="var(--green)" stop-opacity=".01"/></linearGradient></defs>
    ${lines}${fill}<path d="${path}" fill="none" stroke="var(--green)" stroke-width="3" stroke-linejoin="round"/>${dots}${axis}</svg><div class="minor">생성 순서 기준 · ${short(all[0])} – ${short(all.at(-1))} · 집계가 없는 구간은 선을 잇지 않습니다.</div></article>`;
}
function home(){
  const summary=cards()+(prefs.chart?`<div class="pair">${plot()}${quality()}</div>`:'');
  const baseline=prior&&!Metrics.reason(curr,prior)?'증감 기준 · '+esc(label(prior)):'비교 기준 없음 · '+Metrics.reason(curr,prior);
  if(!prefs.recent)return summary+'<div class="minor">'+baseline+'</div>';
  return summary+`
    <section class="panel"><div class="row"><h2>최근 보고서</h2>${button('nav','전체 보기','arrow','link','box')}</div>
    <div class="scroll"><table><thead><tr><th>보고서명</th><th>생성 시각</th><th>고유 URL</th><th>기록률</th><th>검토 상태</th></tr></thead><tbody>
    ${live.slice(0,5).map(r=>`<tr><td>${button('select',title(r),'','text-btn',r.id)}</td><td>${date(r)}</td><td>${number(r.unique)}</td><td>${format('rate',Metrics.values(r).rate)}</td><td><span class="chip ${r.state}">${states[r.state]}</span></td></tr>`).join('')}</tbody></table></div>
    <p class="minor">${baseline}</p></section>`;
}
function historyPanel(){
  const why=Metrics.reason(curr,prior),a=Metrics.values(curr),b=prior&&Metrics.values(prior);
  return `<div class="panel"><div class="row wrap"><h2>두 보고서 비교</h2>${button('csv-compare','비교 수치 CSV','download','small')}</div>
  <div class="selectors"><label>기준 보고서${picker('base',live.filter(r=>r.id!==selected),prior,'기준 보고서')}</label>
  ${ib('switch','비교 방향 전환','arrow')}<label>선택 보고서${picker('second',live,curr,'선택 보고서')}</label></div>
  ${why?`<p class="warning">${why} 증감은 표시하지 않습니다.</p>`:''}
  <div class="scroll"><table><thead><tr><th>항목</th><th>기준</th><th>선택</th><th>변화</th></tr></thead><tbody>${keys.map(k=>`<tr><th>${labels[k]}</th><td>${b?format(k,b[k]):'—'}</td><td>${format(k,a[k])}</td><td>${why?'—':change(k,a[k],b[k])}</td></tr>`).join('')}</tbody></table></div>
  <p class="minor">기록률은 고유 URL 중 HTTP 상태가 기록된 비율입니다. 두 비율의 차이는 퍼센트포인트(%p)로 표시합니다.</p></div>
  <div class="pair">${plot()}${quality()}</div>`;
}
