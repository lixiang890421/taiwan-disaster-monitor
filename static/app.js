'use strict';
const $ = id => document.getElementById(id);
const ORDER = ['0050','00702','00713','00929','00953B'];
const PERIODS = {week:'1 週',month:'1 個月',quarter:'3 個月'};
const FACTORS = [['^TWII','台股加權指數','點'],['^IXIC','NASDAQ','點'],['SOXX','美國半導體','美元'],['CL=F','WTI 原油','美元／桶'],['TWD=X','美元／台幣','TWD'],['^TNX','美國十年債殖利率','%']];
const state = {data:null,selected:'0050',period:'month',comparisonPeriod:'month',newsFilter:'全部',fetching:false,timer:null};
const num = (x, dp=2) => (x===null||x===undefined||!Number.isFinite(Number(x))) ? '—' : Number(x).toLocaleString('zh-TW',{minimumFractionDigits:dp,maximumFractionDigits:dp});
const esc = s => String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const localDate = iso => {if(!iso)return '未提供行情時間';const d=new Date(iso);return isNaN(d)?'時間不明':d.toLocaleString('zh-TW',{timeZone:'Asia/Taipei',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});};
const fullDate = iso => {if(!iso)return '—';const d=new Date(iso);return isNaN(d)?'—':d.toLocaleString('zh-TW',{timeZone:'Asia/Taipei',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});};
const changeClass = v => v>0 ? 'up':v<0?'down':'neutral-text';
const changeText = (v, digits=2) => (v===null||v===undefined||!Number.isFinite(Number(v))) ? '漲跌未取得' : ((v>0?'▲ +':v<0?'▼ −':'● ') + num(Math.abs(v),digits) + '%');
const priceText = v => v==null?'—':num(v,2);
const getQuote = code => state.data?.quotes?.[code];
const getHistory = () => {try{return JSON.parse(localStorage.getItem('etf-radar-v1')||'[]')}catch{return []}};
function alertBar(message, warning=false){$('alertText').textContent=message;$('alert').className='alert'+(warning?' warn':'');}
function chartSvg(points){
  if(!points||points.length<2)return '<div class="empty-state">歷史行情目前無法取得。請確認外部 API 是否可連線。</div>';
  const values=points.map(p=>Number(p.value)).filter(Number.isFinite);
  if(values.length<2)return '<div class="empty-state">有效歷史數據不足</div>';
  const lo=Math.min(...values),hi=Math.max(...values),pad=Math.max((hi-lo)*.1,lo*.005,.01);
  const min=lo-pad,max=hi+pad,w=660,h=240,x0=10,y0=12,xw=640,yh=215;
  const coord=(v,i)=>[x0+i/(values.length-1)*xw,y0+(max-v)/(max-min)*yh];
  const coords=values.map(coord);
  const line=coords.map((pt,i)=>(i?'L':'M')+pt[0].toFixed(1)+','+pt[1].toFixed(1)).join(' ');
  const area=line+' L'+(x0+xw)+','+(y0+yh)+' L'+x0+','+(y0+yh)+' Z';
  $('chartMin').textContent='低點 '+num(lo);$('chartMax').textContent='高點 '+num(hi);
  return `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="近約六個月收盤價折線圖，最低 ${esc(num(lo))}、最高 ${esc(num(hi))}">
  <defs><linearGradient id="priceFill" x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stop-color="#44d8c3" stop-opacity=".28"/><stop offset="100%" stop-color="#44d8c3" stop-opacity="0"/></linearGradient></defs>
  <path class="chart-grid" d="M 0 45 H 660 M 0 115 H 660 M 0 185 H 660"/><path d="${area}" class="chart-area"/><path d="${line}" class="chart-stroke"/>
  <circle cx="${coords.at(-1)[0]}" cy="${coords.at(-1)[1]}" r="4" fill="#50e2cc" stroke="#10212e" stroke-width="2"/></svg>`;
}
function renderMetrics(){
  const d=state.data;if(!d)return;
  const risk=d.risk||{};
  $('riskValue').textContent=(risk.score==null?'—':(risk.score>0?'+':'')+risk.score+' / 5');
  const tag=$('riskLabel');tag.textContent=risk.label||'未取得';tag.className='risk-tag '+(risk.score<=-2?'bearish':risk.score>=2?'bullish':'neutral');
  $('riskFill').style.left=(risk.score==null?50:(50+Number(risk.score)*9))+'%';
  for(const [code,pre] of [['^TWII','taiex'],['^IXIC','nas']]){
    const q=d.factors?.[code]||{};
    $(pre+'Price').textContent=num(q.price,2);$(pre+'Change').textContent=changeText(q.change_pct);
    $(pre+'Change').className='metric-change '+changeClass(q.change_pct);
    $(pre+'AsOf').textContent=q.source ? localDate(q.asof)+' · '+q.source : '資料暫不可用';
  }
  const ok=ORDER.filter(code=>getQuote(code)?.price!=null).length;
  $('coverage').textContent=ok+' / 5';$('coverageText').textContent=ok===5?'5 檔行情已取得':ok?'部分報價來源不可用':'全部報價暫不可用';
  $('coverageText').className='metric-change '+(ok===5?'up':'neutral-text');
}
function renderEtfs(){
  $('etfGrid').innerHTML=ORDER.map(code=>{
    const q=getQuote(code)||{},active=code===state.selected;
    return `<button type="button" class="etf-card ${active?'active':''}" data-etf="${code}" aria-pressed="${active}"><div class="etf-code">${code}<span>${active?'◆':'◇'}</span></div><div class="etf-name">${esc(q.name||code)}</div><div class="etf-price">${priceText(q.price)}</div><div class="etf-change ${changeClass(q.change_pct)}">${esc(changeText(q.change_pct))}</div><div class="etf-asof ${q.stale?'etf-alert':''}">${q.stale?'◷ ':'● '}${esc(localDate(q.asof))} · ${q.stale?'舊資料或未確認':'近期資料'}</div></button>`;
  }).join('');
  document.querySelectorAll('[data-etf]').forEach(btn=>btn.addEventListener('click',()=>{state.selected=btn.dataset.etf;renderEtfs();renderSelected();renderSignals();}));
}
function renderSelected(){
  const q=getQuote(state.selected)||{},f=q.analysis;
  $('selectedSymbol').textContent=state.selected;$('selectedName').textContent=q.name||'—';
  $('selectedSource').textContent='來源：'+(q.source||'未取得')+' · 行情時間：'+localDate(q.asof)+(q.stale?'（非近期／時間未知）':'');
  const points=q.history||[];
  $('historyMeta').textContent=points.length ? `有效日資料 ${points.length} 筆` : '缺少歷史行情';
  $('priceChart').innerHTML=chartSvg(points);
  document.querySelectorAll('[data-period]').forEach(btn=>btn.classList.toggle('active',btn.dataset.period===state.period));
  if(!f?.forecasts?.[state.period]){
    $('scenarioBody').innerHTML='<div class="empty-state">目前資料不足，無法計算情境區間。絕不以虛構數字補值。</div>';
    $('techIndicators').innerHTML='';
    $('methodText').textContent='尚無足夠歷史資料可估算。請稍後重試，並檢查資料來源是否允許連線。';
    return;
  }
  const v=f.forecasts[state.period],t=f.technical||{},p=q.price;
  const marker=p!=null?Math.max(0,Math.min(100,(p-v.low)/(v.high-v.low||1)*100)):50;
  $('scenarioBody').innerHTML=`<div class="price-range"><div class="price-box lower"><div class="name">偏空情境</div><div class="amount">${num(v.low)}</div></div><div class="price-box"><div class="name">基準情境</div><div class="amount">${num(v.base)}</div></div><div class="price-box upper"><div class="name">偏多情境</div><div class="amount">${num(v.high)}</div></div></div><div class="range-visual"><div class="band"></div><div class="marker" style="left:${marker}%" title="目前報價位置"></div></div><div class="range-captions"><span>低檔估算</span><span>白線：目前報價 ${num(p)}</span><span>高檔估算</span></div><p class="scenario-note">推估 ${v.period} 個交易日。區間由波動模型得出，並不代表上下限不會突破。</p>`;
  $('techIndicators').innerHTML=[['MA20',t.ma20],['MA60',t.ma60],['近5日動能',t.momentum5==null?null:t.momentum5+'%'],['日波動率',t.daily_volatility==null?null:t.daily_volatility+'%']].map(([l,val])=>`<div class="tech-item"><span>${l}</span><strong>${typeof val==='number'?num(val):esc(val??'—')}</strong></div>`).join('');
  $('methodText').textContent=f.disclaimer||'統計區間，非確定的預測。';
}
function renderFactors(){
  $('factorGrid').innerHTML=FACTORS.map(([key,name,unit])=>{
    const v=state.data?.factors?.[key]||{};
    return `<div class="factor-card"><div class="factor-name">${esc(name)}<span>${esc(key)}</span></div><div class="factor-value">${num(v.price,key==='TWD=X'?3:2)} <small style="font-size:10px;color:#738f9c">${esc(unit)}</small></div><div class="factor-footer"><strong class="${changeClass(v.change_pct)}">${esc(changeText(v.change_pct))}</strong><span title="${esc(v.source||'無資料')}">${esc(localDate(v.asof))}</span></div></div>`;
  }).join('');
  const r=state.data?.risk||{};
  $('reasons').innerHTML=(r.reasons?.length?r.reasons.map(s=>`<span class="reason-pill ${s.direction<0?'neg':s.direction>0?'pos':''}">${s.direction<0?'↓':s.direction>0?'↑':'•'} ${esc(s.text)}</span>`).join(''):'<p class="small-muted">目前未出現超過設定門檻的風險訊號，或市場資料尚未取得。</p>')+`<span class="reason-pill">${esc(r.method||'')}</span>`;
}
function renderNews(){
  const list=state.data?.news||[];
  const filtered=list.filter(n=>state.newsFilter==='全部'||n.category===state.newsFilter);
  $('newsList').innerHTML=filtered.length?filtered.map(n=>{
    const link=(()=>{try{const x=new URL(n.url);return /^https?:$/.test(x.protocol)?x.href:'#'}catch{return '#'}})();
    return `<a class="news-item" href="${esc(link)}" target="_blank" rel="noopener noreferrer"><div class="news-top"><span class="news-category">${esc(n.category||'全球')}</span><span>${esc(localDate(n.published_at))}</span></div><h3>${esc(n.title)}</h3><div class="news-meta"><span>${esc(n.publisher||'新聞來源')}</span><strong>${esc(n.impact||'待判讀')} · 標題關鍵字</strong></div></a>`;
  }).join(''):'<div class="empty-state">新聞來源目前無法取得，或暫無符合篩選條件的新聞。<br>不會自動捏造新聞標題。</div>';
}
function recordSnapshot(){
  const q=getQuote(state.selected),f=q?.analysis?.forecasts?.[state.period];
  if(!f||!q?.price){alert('缺少有效分析資料，無法儲存。');return;}
  const old=getHistory();old.unshift({id:Date.now(),saved_at:new Date().toISOString(),symbol:state.selected,name:q.name,period:state.period,price:q.price,asof:q.asof,low:f.low,base:f.base,high:f.high});
  localStorage.setItem('etf-radar-v1',JSON.stringify(old.slice(0,100)));
  renderSnapshots();$('saveSnapshot').textContent='✓ 已儲存';setTimeout(()=>$('saveSnapshot').textContent='＋ 儲存這次推估',1600);
}
function renderSnapshots(){
  const hist=getHistory();
  $('snapshots').innerHTML=hist.length?hist.slice(0,25).map(h=>{
    const current=getQuote(h.symbol),needed={week:5,month:21,quarter:63}[h.period]||21;
    const baseline=(h.asof||h.saved_at||'').slice(0,10);
    const future=(current?.history||[]).filter(p=>p.date>baseline&&Number.isFinite(Number(p.value)));
    const resolved=future.length>=needed ? Number(future[needed-1].value) : null;
    const matured=resolved!==null;
    const status=matured ? (`到期 ${num(resolved)} · ` + (resolved>=h.low&&resolved<=h.high?'區間內':'區間外')) : `待驗證（已取得 ${future.length}/${needed} 個交易日）`;
    return `<div class="snap-row"><div><strong>${esc(h.symbol)}</strong><span>${esc(PERIODS[h.period]||'')}</span><span>起始 ${num(h.price)}</span><span>原預估 ${num(h.low)} — ${num(h.high)}</span><span>${esc(fullDate(h.saved_at))}</span></div><span class="snap-status">${esc(status)}</span></div>`;
  }).join(''):'<div class="empty-state">尚未儲存任何推估。點選上方「＋ 儲存這次推估」即可開始紀錄。</div>';
}
function renderAll(){renderForecastBoard();renderMetrics();renderBrief();renderEtfs();renderCompare();renderSelected();renderSignals();renderImpact();renderShocks();renderFactors();renderNews();renderPortfolio();renderSnapshots();}
async function refresh(){
  if(state.fetching)return;state.fetching=true;
  $('refresh').disabled=true;$('refresh').innerHTML='<span>↻</span> 更新中';
  alertBar('正在向報價及新聞來源更新資料...',false);
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),32000);
  try{
    const res=await fetch('/api/overview',{cache:'no-store',signal:controller.signal});
    if(!res.ok)throw new Error('HTTP '+res.status);
    const d=await res.json();if(!d.quotes)throw new Error('伺服器回傳資料不完整');
    state.data=d;renderAll();
    const success=ORDER.filter(k=>d.quotes[k]?.price!=null).length;
    const demo=d.mode==='demo';
    $('demoBanner').hidden=!demo;
    alertBar(demo?'DEMO 展示：全部數字都是虛構的，不能用於交易':(success===5?'已連接外部資料源；請留意每筆報價時間':`已更新，但僅 ${success}/5 檔 ETF 有資料。無資料項目以 — 顯示。`),demo||success<5);
    $('updateTime').textContent='網頁更新 '+localDate(d.generated_at);
  }catch(e){alertBar('更新失敗：'+e.message+'。保留上次畫面，但可能已過時。',true);$('updateTime').textContent='連線失敗';}
  finally{clearTimeout(timeout);state.fetching=false;$('refresh').disabled=false;$('refresh').innerHTML='<span>↻</span> 立即更新';}
}
function schedule(){if(state.timer)clearInterval(state.timer);state.timer=setInterval(refresh,Number($('freq').value)||300000);}
function startClock(){const go=()=>$('clock').textContent=new Date().toLocaleTimeString('zh-TW',{timeZone:'Asia/Taipei',hour12:false});go();setInterval(go,1000);}
document.querySelectorAll('[data-period]').forEach(b=>b.addEventListener('click',()=>{state.period=b.dataset.period;renderSelected();}));
$('saveSnapshot').addEventListener('click',recordSnapshot);
$('refresh').addEventListener('click',refresh);
$('freq').addEventListener('change',schedule);
$('clearHistory').addEventListener('click',()=>{if(confirm('確定清除這台瀏覽器儲存的預估紀錄嗎？')){localStorage.removeItem('etf-radar-v1');renderSnapshots();}});
startClock();renderSnapshots();schedule();refresh();


// v2 analysis panels; all values from the same server response as market cards.
function pctDiff(value,base){return Number.isFinite(value)&&base? ((value/base-1)*100):null;}
function marketAgeLabel(q){
  if(!q?.asof)return '未提供時間';
  const ms=Date.now()-new Date(q.asof).getTime();
  if(!Number.isFinite(ms))return '時間不明';
  if(ms>86400000)return `⚠ ${Math.floor(ms/86400000)} 天前`;
  if(ms>900000)return '休市／非盤中更新';
  return '近期行情';
}
function renderBrief(){
  const d=state.data||{},risk=d.risk||{},list=ORDER.map(code=>d.quotes?.[code]).filter(Boolean);
  const stale=list.filter(q=>q.stale).length;
  const up=list.filter(q=>q.signal?.score>=2).map(q=>q.symbol);
  const down=list.filter(q=>q.signal?.score<=-2).map(q=>q.symbol);
  const details=(risk.reasons||[]).slice(0,3).map(r=>`<span class="brief-tag ${r.direction<0?'neg':'pos'}">${r.direction<0?'↘':'↗'} ${esc(r.text)}</span>`).join('');
  const headlines=(d.news||[]).length;
  $('briefBody').innerHTML=`<div class="brief-main"><strong>${esc(risk.label||'資料不足')}</strong><p>全球規則式風險分數 ${esc(risk.score??'—')}/5。${up.length?`偏多觀察：${esc(up.join('、'))}。`:''}${down.length?`偏空觀察：${esc(down.join('、'))}。`:''}${!up.length&&!down.length?'目前五檔多數屬於震盪或資料不足，尚無明確訊號。':''}</p><p class="small-muted">取得 ${headlines} 則新聞標題；${stale} / ${list.length} 檔 ETF 報價已過時或時點不明。研究摘要不代表確定的下一交易日走勢。</p></div><div class="brief-tags">${details||'<span class="brief-tag">市場風險門檻尚未觸發</span>'}</div>`;
}
function renderCompare(){
  document.querySelectorAll('[data-compare]').forEach(b=>b.classList.toggle('active',b.dataset.compare===state.comparisonPeriod));
  $('comparisonRows').innerHTML=ORDER.map(code=>{
    const q=getQuote(code)||{},f=q.analysis?.forecasts?.[state.comparisonPeriod],sign=q.signal||{};
    const base=q.price?Number(q.price):null;
    const field=(x)=>x==null?'<span class="no-data">資料不足</span>':`${num(x)} <small class="scenario-pct ${changeClass(pctDiff(x,base))}">${changeText(pctDiff(x,base),1)}</small>`;
    return `<tr data-focus="${code}" tabindex="0" title="開啟 ${code} 走勢與細節"><td><strong class="td-code">${code}</strong><span class="td-name">${esc(q.name||'—')}</span></td><td><strong>${priceText(q.price)}</strong><span class="td-sub ${changeClass(q.change_pct)}">${esc(changeText(q.change_pct))}</span></td><td><span class="signal-chip ${sign.score>=2?'bullish':sign.score<=-2?'bearish':'neutral'}">${esc(sign.direction||'資料不足')}</span></td><td>${field(f?.low)}</td><td>${field(f?.base)}</td><td>${field(f?.high)}</td><td class="small-muted">${esc(localDate(q.asof))}<span class="td-sub">${esc(marketAgeLabel(q))}</span></td></tr>`;
  }).join('');
  $('comparisonRows').querySelectorAll('[data-focus]').forEach(tr=>{
    const go=()=>{state.selected=tr.dataset.focus;renderEtfs();renderSelected();renderSignals();document.querySelector('#predict').scrollIntoView({behavior:'smooth'});};
    tr.addEventListener('click',go);tr.addEventListener('keydown',e=>{if(e.key==='Enter')go();});
  });
}
function renderSignals(){
  const q=getQuote(state.selected)||{},sg=q.signal;
  $('selectedSignals').innerHTML=!sg?'<span class="small-muted">歷史資料不足，尚無可用訊號。</span>':`<div class="signal-head"><span class="signal-chip ${sg.score>=2?'bullish':sg.score<=-2?'bearish':'neutral'}">${esc(sg.direction)}</span><span class="small-muted">訊號分數 ${esc(sg.score)} · ${esc(sg.coverage)}</span></div>${(sg.reasons||[]).map(r=>`<div class="signal-detail"><span class="pill-type">${esc(r.type)}</span><span>${esc(r.text)}</span><strong class="${changeClass(r.direction)}">${r.direction>0?'偏多':r.direction<0?'偏空':'中性'}</strong></div>`).join('')}<p class="small-muted">${esc(sg.method)}</p>`;
}
const IMPACT_WEIGHTS={0:'—',1:'輕度',2:'中度',3:'較高','-1':'反向','-2':'反向較高'};
function renderImpact(){
  const rows=state.data?.impact||[];
  $('impactRows').innerHTML=rows.length?rows.map((r,i)=>`<tr data-impact="${i}" tabindex="0"><td><strong>${esc(r.name)}</strong></td><td class="${changeClass(r.change_pct)}">${esc(changeText(r.change_pct))}</td>${ORDER.map(code=>{const n=r.sensitivity?.[code]??0;return `<td><span class="impact-cell ${n>0?'impact-pos':n<0?'impact-neg':'impact-zero'}" title="${esc(IMPACT_WEIGHTS[n]||'不明')}">${esc(IMPACT_WEIGHTS[n]||'—')}</span></td>`}).join('')}</tr>`).join(''):'<tr><td colspan="7" class="table-empty">暫無可用市場因素，無法建立影響表</td></tr>';
  $('impactRows').querySelectorAll('[data-impact]').forEach(tr=>{
    const run=()=>{const r=rows[Number(tr.dataset.impact)];$('impactExplain').textContent=`${r.name}：${r.context}。表中為概念性曝險差異，未依基金即時持股回歸校準；新聞事件也不保證造成特定股價變化。來源行情時間：${localDate(r.asof)}。`;};
    tr.addEventListener('click',run);tr.addEventListener('keydown',e=>{if(e.key==='Enter')run();});
  });
}
const SHOCK_COEFS={
  '0050': [0.9,-0.08,-1.3], '00702':[0.4,-0.05,-0.9], '00713':[0.3,-0.05,-0.75],
  '00929':[1.2,-0.1,-1.5], '00953B':[0.12,-0.02,-1.6]
};
function renderShocks(){
  const tech=Number($('shockTech').value),oil=Number($('shockOil').value),rate=Number($('shockRate').value);
  $('shockTechVal').textContent=(tech>=0?'+':'')+tech.toFixed(1)+'%';
  $('shockOilVal').textContent=(oil>=0?'+':'')+oil.toFixed(1)+'%';
  $('shockRateVal').textContent=(rate>=0?'+':'')+rate.toFixed(2)+' 百分點';
  $('shockResults').innerHTML=`<div class="stress-head"><strong>假設價格反應</strong><span class="small-muted">不是預測；只改動情境</span></div>`+ORDER.map(code=>{
    const q=getQuote(code)||{},coef=SHOCK_COEFS[code],change=coef[0]*tech+coef[1]*oil+coef[2]*rate;
    const scenario=q.price!=null?Number(q.price)*(1+change/100):null;
    return `<div class="stress-row"><span>${code}<small>${esc(q.name||'')}</small></span><strong class="${changeClass(change)}">${change>=0?'+':''}${change.toFixed(2)}%</strong><span>${priceText(scenario)} 元</span></div>`;
  }).join('')+'<p class="small-muted">模型只使用手動指定的示意係數：科技變動、油價變動、10 年債殖利率變動。沒有模擬台幣匯率、信用利差、突發停牌或重大戰事；結果不可用來直接下單。</p>';
}
const PORTFOLIO_KEY='vector-etf-holdings-v2';
function loadPortfolio(){try{return JSON.parse(localStorage.getItem(PORTFOLIO_KEY)||'{}')}catch{return {}}}
function savePortfolio(code,kind,value){const data=loadPortfolio();data[code]??={};data[code][kind]=value===''?'':Math.max(0,Number(value)||0);localStorage.setItem(PORTFOLIO_KEY,JSON.stringify(data));renderPortfolio();}
function renderPortfolio(){
  const data=loadPortfolio();let value=0,cost=0,any=false;
  $('portfolioRows').innerHTML=ORDER.map(code=>{
    const q=getQuote(code)||{},holding=data[code]||{},shares=holding.shares===''?'':(holding.shares??''),avg=holding.avg===''?'':(holding.avg??'');
    const v=(shares!=='' && Number(shares)>0 && q.price!=null)?Number(shares)*Number(q.price):null;
    const c=(v!==null && avg!=='')?Number(shares)*Number(avg):null;
    if(v!==null){value+=v;any=true;}if(c!==null)cost+=c;
    const pnl=(v!==null && c!==null)?v-c:null;
    return `<tr><td><strong>${code}</strong></td><td><input type="number" class="pos-input" min="0" step="1" value="${shares}" data-pos-code="${code}" data-kind="shares" placeholder="股數" aria-label="${code} 股數"></td><td><input type="number" class="pos-input" min="0" step="0.01" value="${avg}" data-pos-code="${code}" data-kind="avg" placeholder="元／股" aria-label="${code} 買入均價"></td><td>${priceText(q.price)}</td><td>${v==null?'—':num(v,0)}</td><td class="${changeClass(pnl)}">${pnl==null?'—':(pnl>=0?'+':'')+num(pnl,0)}</td></tr>`;
  }).join('');
  $('portfolioRows').querySelectorAll('[data-pos-code]').forEach(el=>el.addEventListener('change',()=>savePortfolio(el.dataset.posCode,el.dataset.kind,el.value)));
  $('portfolioValue').textContent=any?'NT$ '+num(value,0):'—';
  const allHaveCost=ORDER.every(code=>{const h=data[code]||{};return !Number(h.shares) || (h.avg!==undefined && h.avg!=='');});
  const pnl=value-cost;
  $('portfolioPnl').textContent=any&&allHaveCost?(pnl>=0?'+':'')+'NT$ '+num(pnl,0):'需完整填入成本';
  $('portfolioPnl').className=allHaveCost?changeClass(pnl):'neutral-text';
}
document.querySelectorAll('[data-compare]').forEach(b=>b.addEventListener('click',()=>{state.comparisonPeriod=b.dataset.compare;renderCompare();}));
document.querySelectorAll('[data-news]').forEach(b=>b.addEventListener('click',()=>{state.newsFilter=b.dataset.news;document.querySelectorAll('[data-news]').forEach(k=>k.classList.toggle('active',k===b));renderNews();}));
['shockTech','shockOil','shockRate'].forEach(id=>$(id).addEventListener('input',renderShocks));
$('resetShocks').addEventListener('click',()=>{$('shockTech').value=-5;$('shockOil').value=10;$('shockRate').value=.3;renderShocks();});
$('clearPortfolio').addEventListener('click',()=>{if(confirm('確定清空這台瀏覽器記錄的股數和均價嗎？')){localStorage.removeItem(PORTFOLIO_KEY);renderPortfolio();}});
renderPortfolio();renderShocks();
