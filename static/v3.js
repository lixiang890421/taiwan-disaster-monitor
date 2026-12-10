'use strict';
// 預測置頂：資料全來自後端實際歷史相似情境模型，不預填目標價。
const V3_PERIODS={day:'下一交易日',week:'未來 5 個交易日',month:'未來 21 個交易日',quarter:'未來 63 個交易日'};
const V3_PERIOD_KEY='vector_forecast_period_v3';
let predictionPeriod='day';
try{const k=localStorage.getItem(V3_PERIOD_KEY);if(k&&V3_PERIODS[k])predictionPeriod=k;}catch(e){}
let predictionFocus='0050';
function modelAvailable(code){return Boolean(getQuote(code)?.prediction?.periods?.[predictionPeriod]);}
function modelValue(code){return getQuote(code)?.prediction?.periods?.[predictionPeriod]||null;}
function changeString(pct){if(pct==null)return '—';return (pct>=0?'+':'')+num(pct,2)+'%';}
function modelStatus(dir){return dir==='偏多'?'forecast-bull':dir==='偏空'?'forecast-bear':'forecast-flat';}
function freshness(q){
  if(!q?.asof)return '報價時間未確認';
  const tm=new Date(q.asof).getTime(),hr=(Date.now()-tm)/3600000;
  if(!Number.isFinite(hr))return '報價時間未確認';
  if(hr>72)return '⚠ 3 天以上舊行情';
  if(hr>17)return '非即時／休市行情';
  return q.stale?'行情延遲／非盤中':'有標示的行情時間';
}
function renderForecastBoard(){
  const root=$('forecastCards');if(!root)return;
  const d=state.data||{},demo=d.mode==='demo';
  document.querySelectorAll('[data-predperiod]').forEach(btn=>btn.classList.toggle('active',btn.dataset.predperiod===predictionPeriod));
  root.innerHTML=ORDER.map(code=>{
    const q=getQuote(code)||{},pred=modelValue(code);
    if(!pred){
      return `<button type="button" class="v3-forecast-card v3-nodata" data-v3focus="${code}"><div class="v3-stock"><span>${code}</span><span>無預測</span></div><div class="v3-stock-name">${esc(q.name||code)}</div><div class="v3-empty-word">資料不足</div><p>${esc(q.prediction?.reason||'目前沒有可用的歷史統計預測，請確認行情與歷史資料來源。')}</p></button>`;
    }
    const dir=pred.direction,latest=q.price;
    return `<button type="button" class="v3-forecast-card ${modelStatus(dir)} ${predictionFocus===code?'v3-current':''}" data-v3focus="${code}" aria-pressed="${predictionFocus===code}">
      <div class="v3-stock"><span>${code}</span><span class="v3-direction">${dir==='偏多'?'↗':dir==='偏空'?'↘':'↔'} ${esc(dir)}</span></div>
      <div class="v3-stock-name">${esc(q.name||code)}</div>
      <div class="v3-target-label">${esc(V3_PERIODS[predictionPeriod])}預估價</div>
      <div class="v3-target-price">${num(pred.base,2)}<span>元</span></div>
      <div class="v3-estimate-change ${changeClass(pred.change_pct)}">${changeString(pred.change_pct)} <small>相較參考價 ${num(latest,2)}</small></div>
      <div class="v3-prob"><span>歷史相似情境上漲占比</span><strong>${num(pred.up_ratio,1)}%</strong></div>
      <div class="v3-prob-track"><span style="width:${Math.max(0,Math.min(100,Number(pred.up_ratio)||0))}%"></span></div>
      <div class="v3-price-bounds">預測區間 <strong>${num(pred.low,2)}～${num(pred.high,2)} 元</strong></div>
      <div class="v3-stock-foot">行情 ${esc(localDate(q.asof))} · ${esc(freshness(q))}</div>
    </button>`;
  }).join('');
  root.querySelectorAll('[data-v3focus]').forEach(btn=>btn.addEventListener('click',()=>{
    predictionFocus=btn.dataset.v3focus;
    renderForecastBoard();
  }));
  renderForecastSpotlight(demo);
  renderForecastEvidence();
}
function renderForecastSpotlight(demo){
  const q=getQuote(predictionFocus)||{},p=modelValue(predictionFocus),el=$('forecastSpotlight');
  if(!el)return;
  if(!p){
    el.innerHTML=`<div class="v3-empty-note"><strong>${esc(predictionFocus)} ${esc(q.name||'')} · 暫無可靠預測</strong><span>${esc(q.prediction?.reason||'尚未取得有效價格與足夠歷史樣本。')}</span></div>`;
    return;
  }
  const percent=(p.up_ratio||0),back=p.backtest||{},direction=p.direction;
  el.innerHTML=`<div class="v3-spot-a">
      <div class="v3-pill">${demo?'⚠ DEMO 虛構示範 · ':'統計模型 · '}${esc(V3_PERIODS[predictionPeriod])}</div>
      <div class="v3-focus-title">${esc(predictionFocus)} <span>${esc(q.name||'')}</span></div>
      <div class="v3-focus-direction ${modelStatus(direction)}">${direction==='偏多'?'↗':direction==='偏空'?'↘':'↔'} ${esc(direction)}<span> / 歷史類比預測</span></div>
      <p>模型預估的中央價格，不代表明天一定漲跌。報價時間：${esc(localDate(q.asof))}，${esc(freshness(q))}。</p>
    </div><div class="v3-spot-b">
      <div class="v3-mini-label">${esc(V3_PERIODS[predictionPeriod])} · 估計價格</div>
      <div class="v3-hero-price">${num(p.base,2)} <span>元</span></div>
      <div class="v3-hero-percent ${changeClass(p.change_pct)}">${changeString(p.change_pct)} <span>vs. ${num(q.price,2)} 元參考價</span></div>
    </div><div class="v3-spot-c"><div class="v3-mini-label">歷史相似情境上漲占比</div>
      <div class="v3-hero-price smaller">${num(percent,1)}<span>%</span></div>
      <div class="v3-hero-mute">${p.analog_count||0} 個歷史相似樣本 · 非未來上漲機率</div>
      <div class="v3-spot-range">低 ${num(p.low,2)}　～　高 ${num(p.high,2)}</div>
    </div>`;
}
function renderForecastEvidence(){
  const q=getQuote(predictionFocus)||{},p=modelValue(predictionFocus),risk=state.data?.risk||{};
  const evidence=$('forecastEvidence'),verify=$('forecastValidation');
  if(!p){evidence.innerHTML='<p>需要有效行情與歷史樣本，無法說明漲跌方向。</p>';verify.innerHTML='<p>無法回測。</p>';return;}
  const signals=(q.signal?.reasons||[]).slice(0,3);
  const reasons=(risk.reasons||[]).slice(0,2);
  evidence.innerHTML=`<div class="v3-why-lead">${esc(q.prediction?.model||'歷史統計模型')}</div>
    <div class="v3-why-line"><span>相似歷史樣本</span><strong>${p.analog_count} 次</strong></div>
    ${signals.map(s=>`<div class="v3-why-line"><span>${esc(s.type||'技術')}｜${esc(s.text)}</span><strong class="${changeClass(s.direction)}">${s.direction>0?'偏多':s.direction<0?'偏空':'中性'}</strong></div>`).join('')}
    <div class="v3-why-line"><span>全球市場情境修正</span><strong>${changeString(p.macro_shift_pct)}</strong></div>
    ${reasons.map(r=>`<div class="v3-why-line"><span>${esc(r.text)}</span><strong class="${changeClass(r.direction)}">${r.direction>0?'多':r.direction<0?'空':'中性'}</strong></div>`).join('')}
    <p class="v3-warning-note">${esc(q.prediction?.news_note||'全球新聞不是經驗證的因果預測。')}</p>`;
  const b=p.backtest||{},valid=b.samples>=15&&b.accuracy!=null;
  verify.innerHTML=`<div class="v3-verify-grid">
    <div><small>歷史方向符合率</small><strong>${valid?num(b.accuracy,1)+'%':'樣本不足'}</strong></div>
    <div><small>歷史區間涵蓋率</small><strong>${valid?num(b.coverage,1)+'%':'—'}</strong></div>
    <div><small>獨立驗證期數</small><strong>${b.samples??0} 次</strong></div>
  </div><p>以過去逐日可用的資料作預測，再比較真正發生的結果。${valid?`平均絕對誤差約 ${num(b.mae_pct,2)}%。`:'此期間獨立回測次數不足15次，不提供看似精確的命中率。'}</p>
  <p class="v3-warning-note">方向符合率只反映歷史樣本，並不等於下一次預測一定準，也不代表具有穩定超越市場的能力。</p>`;
}
document.querySelectorAll('[data-predperiod]').forEach(b=>b.addEventListener('click',()=>{
  predictionPeriod=b.dataset.predperiod;
  try{localStorage.setItem(V3_PERIOD_KEY,predictionPeriod)}catch(e){}
  renderForecastBoard();
}));
