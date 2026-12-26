'use strict';
function assistant(){
  const enabled=prefs.ai&&session&&!example;
  return `<div class="pair assist"><section class="panel"><div class="row"><h2>숫자로 답하기</h2><span class="chip done">모델 호출 없음</span></div>
   <div class="line wrap chips">${['전체 입력과 고유 URL','중복 건수','기록률 비교','기록 외 항목'].map(t=>button('ask',t,'','small',t)).join('')}</div>
   <div id="messages" aria-live="polite"></div>
   <form id="ask-form" class="line"><input id="question" aria-label="통계 질문" placeholder="예시 · 이전 보고서보다 기록률이 늘었어?" required maxlength="300" autocomplete="off"><button aria-label="질문 보내기" class="primary">${icon('arrowup')}</button></form>
   <p class="minor">선택한 보고서의 질의 내역은 이 탭을 닫을 때까지 유지됩니다.</p></section>
   <section class="panel"><h2>로컬 AI 요약</h2>
   <p>${example?'예시 화면에서는 모델에 연결하지 않습니다.':!session?'독립형 HTML에서는 통계 질문만 지원합니다.':enabled?'선택한 보고서의 전체·고유·중복·기록 건수만 로컬 모델에 전달합니다.':'로컬 요약을 사용하려면 설정에서 켜 주세요.'}</p>
   ${enabled?`<div class="stack">${button('ai','한 문장으로 요약','chat','','brief')}${button('ai','기록 현황 설명','file','','quality')}</div>`:button('nav','설정 열기','settings','','settings')}
   <div id="pending"></div><hr><h3>집계 근거</h3>${keys.slice(0,4).map(k=>`<div class="row sub">${labels[k]}<b>${format(k,curr[k])}</b></div>`).join('')}
   <p class="minor">${prior?'비교 기준 · '+esc(label(prior)):'비교할 기록이 없습니다.'}</p>
   ${button('nav','비교 기준 선택','chart','link','chart')}</section></div>`;
}
function paintMessages(){
  if(!$('messages'))return;
  const list=logs.get(selected)||[];
  $('messages').innerHTML=list.length?list.map((m,i)=>`<article class="answer"><b>${esc(m.question)}</b><div class="pre">${esc(m.text)}</div>
    <div class="minor">${esc(m.footer)}</div>${m.ai?button('flag',m.flag?'검토 표시 해제':'검토 필요 표시','','link',i):''}</article>`).join(''):
    '<div class="nodata">'+icon('chat',30)+'<p>위 질문을 선택하거나 원하는 통계를 입력하세요.</p></div>';
  $('messages').scrollTop=$('messages').scrollHeight;
  $('pending').innerHTML=job?`<div class="line"><span id="elapsed">요약 중</span>${button('cancel','취소','close','small')}</div>`:'';
  document.querySelectorAll('[data-do=ai]').forEach(b=>b.disabled=Boolean(job));
}
function addMessage(m){
  const list=logs.get(selected)||[];
  list.push(m);logs.set(selected,list.slice(-40));paintMessages();
}
function ask(question){
  const explicitPrior=/이전|직전/.test(question);
  const baseline=explicitPrior?live.find(r=>r.date<curr.date&&!Metrics.reason(curr,r)):prior;
  const answer=Insights.reply(question,curr,baseline);
  stats.served++;
  addMessage({question,text:answer?.text||'전체 입력, 고유 URL, 중복 수, HTTP 기록률, 이전 기록과의 비교를 질문할 수 있습니다.',
    footer:'내부 계산 · '+new Date().toLocaleTimeString('ko-KR')+' · '+label(curr)+(answer?.compare?' / 기준 '+label(baseline):'')});
}
async function api(path,data,signal){
  const res=await fetch('/'+path,{method:'POST',headers:{'Content-Type':'application/json','X-Report-Center':session},body:JSON.stringify(data),signal});
  if(!res.ok)throw Error((await res.json()).error||'요청에 실패했습니다.');
  return res;
}
function stop(){
  if(!job)return;
  api('cancel',{job:job.id}).catch(()=>{});
  job.controller.abort();
}
async function narrate(style){
  if(job||!prefs.ai||!session||example)return;
  const r=curr, {total,unique,duplicates,recorded}=r;
  if(unique==null || total==null || recorded==null){
    toast('집계가 불완전해 요약을 요청하지 않았습니다. 집계 근거를 확인하세요.');
    return;
  }
  const key=r.id+':'+style, question=style==='brief'?'한 문장으로 요약':'기록 현황 설명';
  const footer='로컬 AI · '+label(r)+' · 원본 집계와 대조하세요.';
  if(cache.has(key)){
    stats.hits++;addMessage({ai:true,question,text:cache.get(key),footer:footer+' · 저장된 답변'});return;
  }
  const stamp=()=>new Date().toLocaleTimeString('ko-KR',{hour:'2-digit',minute:'2-digit'});
  const msg={ai:true,question,text:'',footer:'로컬 AI · 생성 중 · 아직 검증되지 않은 초안입니다.'};
  addMessage(msg);
  try{
    msg.text=await modelText({total,unique,duplicates,recorded,style}, text=>{
      msg.text=text;
      if(selected===r.id)paintMessages();
    });
    if(!Insights.matchesCounts(msg.text,r)){
      msg.text='원본에서 확인할 수 없는 숫자가 있어 요약을 표시하지 않았습니다. 집계 근거를 확인하세요.';
      msg.footer='로컬 AI · 수치 확인 필요';
    }else{
      msg.footer=footer+' · '+stamp();
      cache.set(key,msg.text);
    }
  }catch(err){
    msg.text=err.name==='AbortError'?'요약을 취소했습니다.':err.message+' · 연결 상태를 확인하고 다시 시도하세요.';
    msg.footer='로컬 AI · 미완료';
  }finally{
    paintMessages();
  }
}

// Both summaries share cancellation, token counts and the existing local endpoint.
async function modelText(facts, onText) {
  if (job) throw Error('진행 중인 요약을 마친 후 다시 요청하세요.');
  const controller = new AbortController();
  const id = crypto.randomUUID();
  job = {id, controller};
  document.body.classList.add('mg-generating');
  paintMessages();
  const start = performance.now();
  const clock = setInterval(() => {
    const label = $('elapsed');
    if (label) label.textContent = `요약 중 · ${Math.floor((performance.now()-start)/1000)}초`;
  }, 500);
  const deadline = setTimeout(stop, 185000);
  let text = '', usage = null, done = false;
  try {
    stats.calls++;
    const response = await api('explain', {...facts,job:id}, controller.signal);
    const stream = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = '';
    for (;;) {
      const chunk = await stream.read();
      if (chunk.done) break;
      const lines = (buffer + chunk.value).split('\n');
      buffer = lines.pop();
      for (const line of lines) {
        const part = JSON.parse(line);
        if (part.error) throw Error(part.error);
        if (part.cancelled) throw new DOMException('취소', 'AbortError');
        if (part.text) text += part.text;
        if (part.inputTokens != null) usage = part;
        if (part.done) done = true;
      }
      if (text) onText(text);
    }
    if (!done || !text.trim()) throw Error('요약이 완료되지 않았습니다.');
    stats.ms.push(performance.now()-start);
    if (usage) stats.usage.push(usage);
    return text;
  } finally {
    clearInterval(clock);
    clearTimeout(deadline);
    job = null;
    document.body.classList.remove('mg-generating');
    paintMessages();
  }
}
