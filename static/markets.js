'use strict';
/* Searchable TW / US / TAIEX forecast surface, using the same backend historical analogy forecast. */
(()=>{
  const $market=id=>document.getElementById(id);
  const defaults={tw:'2330',us:'NVDA',index:'^TWII'};
  const placeholders={tw:'例如 2330、2317、0050、00953B',us:'例如 AAPL、NVDA、TSLA、MSFT',index:'例如 ^TWII（台灣加權）、^GSPC、^IXIC'};
  const timeWords={day:'下一交易日',week:'1 週',month:'1 個月',quarter:'3 個月'};
  let marketType='index',chosenPeriod='day',current=null,requestNonce=0;
  function setStatus(s,error=false){const el=$market('marketStatus');el.textContent=s;el.classList.toggle('market-error',error);}
  function fmt(x,dp=2){return x==null||!Number.isFinite(Number(x))?'—':Number(x).toLocaleString('zh-TW',{minimumFractionDigits:dp,maximumFractionDigits:dp});}
  function safe(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
  function directionStyle(d){return d==='偏多'?'forecast-bull':d==='偏空'?'forecast-bear':'forecast-flat';}
  function time(iso){if(!iso)return '未提供';let d=new Date(iso);return Number.isNaN(d.getTime())?'不明':d.toLocaleString('zh-TW',{timeZone:'Asia/Taipei',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});}
  function sparkline(pts){if(!pts?.length||pts.length<5)return '<p>歷史走勢未取得。</p>';
    const a=pts.map(x=>Number(x.value)).filter(Number.isFinite).slice(-120);
    if(a.length<5)return '<p>走勢資料不足。</p>';
    const low=Math.min(...a),high=Math.max(...a),delta=Math.max(high-low,high*.02),l=low-delta*.09,h=high+delta*.09;
    const points=a.map((v,i)=>(i*470/(a.length-1)).toFixed(1)+','+(117-(v-l)/(h-l)*108).toFixed(1)).join(' ');
    return `<svg class="stock-sparkline" viewBox="0 0 470 130" preserveAspectRatio="none" role="img" aria-label="近一段時間歷史價格走勢"><polyline fill="none" stroke="#55d9c4" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round" points="${points}"/></svg><p>近 ${a.length} 筆交易日資料 · 低 ${fmt(Math.min(...a))} / 高 ${fmt(Math.max(...a))}</p>`;
  }
  function render(){
    const root=$market('marketResult');
    if(!current){root.innerHTML='<div class="market-loading">選擇上方市場，輸入代號後按「開始預測」。</div>';return;}
    const q=current.asset||{},pred=q.prediction||{},p=pred.periods?.[chosenPeriod];
    const unit=q.unit||'元',asof=time(q.asof),age=q.stale?'非即時或休市行情':'來源時間已標示';
    if(q.price==null){root.innerHTML=`<div class="market-noquote"><strong>${safe(q.symbol)} · 暫無行情</strong>目前外部資料來源不可用，無法計算預測，請重新整理或換個標的。</div>`;return;}
    if(!p){root.innerHTML=`<div class="market-result-summary"><div><h3>${safe(q.symbol)} · ${safe(q.name)}</h3><p>${safe(q.market_label)} / ${safe(q.kind)} · 行情 ${safe(asof)}（${safe(age)}）</p></div><span class="market-kind">${safe(unit)}</span></div><div class="market-noquote"><strong>暫時無法產生可靠預測</strong>${safe(pred.reason||'歷史資料不足或包含未處理的公司行動／異常，為避免誤導暫停預測。')}<p>目前報價 ${fmt(q.price)} ${safe(unit)}，來源：${safe(q.source||'未提供')}。</p></div>`;return;}
    const back=p.backtest||{},change=p.change_pct;
    const changeLabel=(change>0?'+':'')+fmt(change,2)+'%';
    const signals=(q.signal?.reasons||[]).slice(0,4);
    const backtest=back.samples>=15 && back.accuracy!=null;
    root.innerHTML=`<div class="market-result-grid">
      <div class="market-result-summary"><div><h3>${safe(q.symbol)} · ${safe(q.name)}</h3><p>${safe(q.market_label)} · ${safe(q.kind)} · 來源：${safe(q.source||'無')} · ${safe(asof)} · ${safe(age)}</p></div><span class="market-kind">${safe(unit)}</span></div>
      <article class="market-stat"><div class="market-stat-label">最新參考行情</div><div class="market-stat-value">${fmt(q.price)}<span>${safe(unit)}</span></div><div class="market-stat-detail">漲跌 ${q.change_pct==null?'—':(q.change_pct>0?'+':'')+fmt(q.change_pct,2)+'%'}<br>資料可能延遲，不保證即時</div></article>
      <article class="market-stat ${directionStyle(p.direction)}"><div class="market-stat-label">${safe(timeWords[chosenPeriod])} · 中央預測價</div><div class="market-stat-value">${fmt(p.base)}<span>${safe(unit)}</span></div><div class="market-stat-detail"><strong class="${change>=0?'up':'down'}">${safe(changeLabel)}</strong> · ${safe(p.direction)}<br>相對目前參考行情</div></article>
      <article class="market-stat"><div class="market-stat-label">歷史相似情境上漲占比</div><div class="market-stat-value">${fmt(p.up_ratio,1)}<span>%</span></div><div class="market-stat-detail">${p.analog_count||0} 個相似歷史樣本<br>不是已校準的未來上漲機率</div></article>
      <div class="market-foot"><section class="market-foot-panel"><h4>可能價格區間</h4><p><span class="market-inline-pill">偏空 ${fmt(p.low)} ${safe(unit)}</span><span class="market-inline-pill">中央 ${fmt(p.base)} ${safe(unit)}</span><span class="market-inline-pill">偏多 ${fmt(p.high)} ${safe(unit)}</span></p><p>採歷史相似情境第 10–90 百分位；未經未來機率校準。</p><h4 style="margin-top:14px">${safe(q.symbol)} 歷史行情走勢</h4>${sparkline(q.history)}</section>
      <section class="market-foot-panel"><h4>預測依據 · 統計模型</h4><p>${safe(q.prediction?.model||'歷史相似情境模型')}</p>${signals.map(s=>`<p>• ${safe(s.type||'技術')}: ${safe(s.text)}</p>`).join('')}<p>全球市場風險修正：${p.macro_shift_pct>0?'+':''}${fmt(p.macro_shift_pct,3)}%</p><h4 style="margin-top:13px">歷史回測表現</h4><p>${backtest?`方向符合率 <strong>${fmt(back.accuracy,1)}%</strong> · 區間涵蓋率 ${fmt(back.coverage,1)}% · 誤差 ${fmt(back.mae_pct)}%`:'回測樣本不足，無法評估命中率'}</p><p>驗證期數 ${back.samples||0} 次。歷史回測不等同未來績效。</p></section></div>
      <div class="market-foot-note">這是研究工具，不會下單。股票分割、股息、公司公告與市場突發事件均可能造成價格跳躍；來源可能暫時無法使用。預測時間基準與報價延遲請見上方。</div>
    </div>`;
  }
  async function search(type,symbol){
    marketType=type;
    document.querySelectorAll('[data-market]').forEach(b=>b.classList.toggle('active',b.dataset.market===type));
    $market('marketTicker').placeholder=placeholders[type];
    $market('marketTicker').value=symbol;
    const nonce=++requestNonce;
    setStatus('正在抓取行情與歷史資料並計算預測…');
    $market('marketResult').innerHTML='<div class="market-loading">正在計算歷史相似情境、產生四種期間預測。第一次載入可能需要較久…</div>';
    $market('marketLookupBtn').disabled=true;
    try{
      const ctrl=new AbortController();const cutoff=setTimeout(()=>ctrl.abort(),40000);
      let r;
      try{r=await fetch(`/api/asset?market=${encodeURIComponent(type)}&symbol=${encodeURIComponent(symbol)}`,{cache:'no-store',signal:ctrl.signal});}
      finally{clearTimeout(cutoff);}
      let data=await r.json();
      if(nonce!==requestNonce)return;
      if(!r.ok)throw new Error(data.error||`伺服器回應 ${r.status}`);
      current=data;render();
      setStatus(`${data.asset?.symbol||symbol} 已更新｜行情時間 ${time(data.asset?.asof)}｜${data.asset?.prediction?.available?'可切換四種期間預測':'行情取得，但預測資料不足'}`);
      try{localStorage.setItem('vector-v4-last-asset',JSON.stringify({market:type,symbol:symbol}));}catch(e){}
    }catch(e){
      if(nonce!==requestNonce)return;
      current=null;
      const message=e?.name==='AbortError'?'連線逾時；可稍後再試。':(e?.message||'未知錯誤');
      setStatus(message,true);
      $market('marketResult').innerHTML=`<div class="market-noquote"><strong>這次無法完成預測</strong>${safe(message)}<p>不會用假數字補上預測價格。</p></div>`;
    }finally{if(nonce===requestNonce)$market('marketLookupBtn').disabled=false;}
  }
  $market('marketLookupForm').addEventListener('submit',ev=>{ev.preventDefault();search(marketType,$market('marketTicker').value.trim());});
  document.querySelectorAll('[data-market]').forEach(btn=>btn.addEventListener('click',()=>{const type=btn.dataset.market;search(type,defaults[type]);}));
  document.querySelectorAll('[data-quick-market]').forEach(btn=>btn.addEventListener('click',()=>search(btn.dataset.quickMarket,btn.dataset.quickSymbol)));
  document.querySelectorAll('[data-market-period]').forEach(btn=>btn.addEventListener('click',()=>{chosenPeriod=btn.dataset.marketPeriod;document.querySelectorAll('[data-market-period]').forEach(b=>b.classList.toggle('active',b===btn));render();}));
  let recent={market:'index',symbol:'^TWII'};
  try{const x=JSON.parse(localStorage.getItem('vector-v4-last-asset')||'{}');if(defaults[x.market]&&typeof x.symbol==='string')recent={market:x.market,symbol:x.symbol};}catch(e){}
  search(recent.market,recent.symbol);
})();
