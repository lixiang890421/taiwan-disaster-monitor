#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ETF 國際情勢雷達：本機網頁伺服器，僅用 Python 標準函式庫。

資料來源：TWSE MIS 盤中報價、TWSE OpenAPI 盤後資訊、Yahoo Finance
未授權 chart 查詢（可用性不保證）、Google News RSS 標題。沒有回應就顯示
無資料，絕不把舊價偽裝成即時價。預測是歷史波動情境，非 AI 保證預測。
"""
import argparse
import base64
import binascii
import hmac
import concurrent.futures
import datetime as dt
import email.utils
import json
import math
import os
import re
import statistics
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# Taiwan does not observe daylight saving; fixed UTC+08 prevents missing tzdata on Windows.
TW = dt.timezone(dt.timedelta(hours=8), name='Asia/Taipei')
STOCKS = {
    '0050': {'name': '元大台灣50', 'type': '台灣大型股', 'sensitivity': 1.15},
    '00702': {'name': '國泰標普低波高息', 'type': '美國股息低波', 'sensitivity': 0.75},
    '00713': {'name': '元大台灣高息低波', 'type': '台股高息低波', 'sensitivity': 0.60},
    '00929': {'name': '復華台灣科技優息', 'type': '台灣科技股', 'sensitivity': 1.25},
    '00953B': {'name': '群益優選非投等債', 'type': '非投資等級債', 'sensitivity': 0.35},
}
FACTORS = {
    '^TWII': ('台股大盤', '點'),
    '^IXIC': ('NASDAQ', '點'),
    'SOXX': ('半導體 ETF', '美元'),
    'CL=F': ('WTI 原油', '美元/桶'),
    'TWD=X': ('美元／新台幣', 'TWD'),
    '^TNX': ('美國 10 年殖利率', '%'),
}
NEWS_SEARCHES = [
    ('全球經濟', 'inflation Federal Reserve interest rates economy when:2d'),
    ('戰爭地緣', 'war conflict Taiwan Strait Middle East oil energy when:2d'),
    ('科技產業', 'semiconductor AI chip TSMC NVIDIA exports when:2d'),
]
NEGATIVE = {'war': 3, 'attack': 3, 'strike': 2, 'missile': 3, 'tension': 2, 'conflict': 2,
            'sanction': 2, 'tariff': 2, 'inflation': 1, 'hawkish': 2, 'hike': 1,
            'recession': 3, 'slowdown': 2, 'crash': 3, 'selloff': 2, 'risk': 1,
            '戰爭': 3, '襲擊': 3, '衝突': 2, '封鎖': 3, '通膨': 1, '升息': 2,
            '衰退': 3, '崩跌': 3, '關稅': 2, '制裁': 2, '禁令': 2}
POSITIVE = {'ceasefire': 3, 'peace': 2, 'deal': 1, 'easing': 2,
            'cut rates': 2, 'rate cut': 2, 'growth': 1, 'rebound': 1,
            'beat expectations': 2, 'record revenue': 2, '停火': 3,
            '降息': 2, '成長': 1, '創高': 1, '優於預期': 2}
# 簡單快取避免高頻連線與資料源請求限制
_cache = {}
_lock = threading.Lock()


def now():
    return dt.datetime.now(TW)


def iso(t=None):
    return (t or now()).isoformat(timespec='seconds')


def get_cached(key, ttl, fn):
    with _lock:
        entry = _cache.get(key)
        if entry and time.time() - entry[0] < ttl:
            return entry[1]
    value = fn()
    with _lock:
        _cache[key] = (time.time(), value)
    return value


def fetch(url, timeout=9):
    req = urllib.request.Request(url, headers={
        'User-Agent': 'Mozilla/5.0 (compatible; ETF-Radar/1.0; personal-research)',
        'Accept': 'application/json,application/xml,text/xml,*/*',
        'Accept-Language': 'zh-TW,zh;q=0.9,en;q=0.8',
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(5_500_000)


def num(s):
    try:
        if s is None or isinstance(s, bool): return None
        if isinstance(s, str):
            s = s.replace(',', '').strip().replace('−', '-')
            if not s or s == '-': return None
        x = float(s)
        return x if math.isfinite(x) else None
    except (ValueError, TypeError): return None


def yahoo_chart(sym, interval='1d', period='6mo'):
    url = 'https://query1.finance.yahoo.com/v8/finance/chart/' + urllib.parse.quote(sym, safe='')
    url += '?' + urllib.parse.urlencode({'range': period, 'interval': interval, 'events': 'history'})
    data = json.loads(fetch(url, timeout=11))
    res = (data.get('chart') or {}).get('result') or []
    if not res: raise ValueError('歷史資料缺漏')
    v = res[0]
    meta = v.get('meta') or {}
    q = ((v.get('indicators') or {}).get('quote') or [{}])[0]
    timestamps = v.get('timestamp') or []
    closes = q.get('close') or []
    points = []
    for t, price in zip(timestamps, closes):
        p = num(price)
        if p is not None and p > 0:
            points.append({'date': dt.datetime.fromtimestamp(t, TW).strftime('%Y-%m-%d'), 'value': round(p, 4)})
    # 0050 在 2025-06-18 官方 1 拆 4。歷史資料源若未調整舊價格，
    # 只在確認分割前後價差近 4:1 時，把分割前價格換算到目前股數基準。
    # 避免把基金分割當作一日暴跌，並避免重複調整已回溯修正的資料。
    if sym == '0050.TW':
        for i in range(1,len(points)):
            if '2025-06-18' <= points[i]['date'] <= '2025-06-20':
                ratio = points[i-1]['value']/points[i]['value']
                if 3.5 < ratio < 4.5:
                    for j in range(i): points[j]['value']=round(points[j]['value']/4,4)
                break
    price = num(meta.get('regularMarketPrice'))
    if price is None and points: price = points[-1]['value']
    prev = num(meta.get('previousClose')) or num(meta.get('chartPreviousClose'))
    changed = (price - prev) if price is not None and prev else None
    ts = meta.get('regularMarketTime') or (timestamps[-1] if timestamps else None)
    asof = dt.datetime.fromtimestamp(ts, TW).isoformat(timespec='seconds') if ts else None
    return {'price': price, 'previous': prev, 'change': changed,
            'change_pct': round(changed / prev * 100, 3) if changed is not None and prev else None,
            'asof': asof, 'source': 'Yahoo Finance（非官方、可能延遲）', 'url': 'https://finance.yahoo.com/quote/' + urllib.parse.quote(sym),
            'history': points, 'currency': meta.get('currency'),
            'display_name': meta.get('longName') or meta.get('shortName') or meta.get('displayName')}


def twse_mis():
    ex_ch = '|'.join('tse_' + s + '.tw' for s in STOCKS)
    url = 'https://mis.twse.com.tw/stock/api/getStockInfo.jsp?' + urllib.parse.urlencode({'ex_ch': ex_ch, 'json': '1', 'delay': '0'})
    try:
        obj = json.loads(fetch(url))
        results = {}
        for r in obj.get('msgArray', []):
            symbol = r.get('c')
            if symbol not in STOCKS: continue
            # z 為成交價，若當下無成交，pz 為最近一筆（須保留原始時間）
            price = num(r.get('z')) or num(r.get('pz'))
            prev = num(r.get('y'))
            timestamp = None
            if r.get('tlong'):
                try: timestamp = dt.datetime.fromtimestamp(int(r['tlong']) / 1000, TW).isoformat(timespec='seconds')
                except (ValueError, OSError): pass
            if not timestamp and r.get('d') and r.get('t'):
                try: timestamp = dt.datetime.strptime(r['d'] + ' ' + r['t'], '%Y%m%d %H:%M:%S').replace(tzinfo=TW).isoformat(timespec='seconds')
                except ValueError: pass
            if price is not None:
                change = price - prev if prev else None
                results[symbol] = {'price': price, 'previous': prev, 'change': change,
                    'change_pct': round(change / prev * 100, 3) if change is not None and prev else None,
                    'asof': timestamp, 'source': '臺灣證交所 MIS（盤中）',
                    'url': 'https://mis.twse.com.tw/stock/index.jsp'}
        return results
    except Exception:
        return {}


def twse_daily():
    try:
        url = 'https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL'
        rows = json.loads(fetch(url, timeout=13))
        out = {}
        for r in rows:
            symbol = str(r.get('Code', '')).strip()
            if symbol not in STOCKS: continue
            price = num(r.get('ClosingPrice'))
            if price is None: continue
            change = num(r.get('Change'))
            prev = price - change if change is not None else None
            out[symbol] = {'price': price, 'previous': prev,
                'change': change, 'change_pct': round(change / prev * 100, 3) if change is not None and prev else None,
                'asof': None, 'source': '臺灣證交所 OpenAPI（最近盤後；交易日未確認）',
                'url': url}
        return out
    except Exception: return {}


def google_news():
    allnews = []
    for category, query in NEWS_SEARCHES:
        link = 'https://news.google.com/rss/search?' + urllib.parse.urlencode({'q': query, 'hl': 'zh-TW', 'gl': 'TW', 'ceid': 'TW:zh-Hant'})
        try:
            root = ET.fromstring(fetch(link, timeout=8))
            items = root.findall('.//channel/item')[:5]
            for item in items:
                title = item.findtext('title', '')
                href = item.findtext('link', '')
                rawdate = item.findtext('pubDate')
                date = None
                if rawdate:
                    try: date = email.utils.parsedate_to_datetime(rawdate).astimezone(TW).isoformat(timespec='seconds')
                    except Exception: pass
                source = item.find('source')
                publisher = source.text if source is not None else 'Google News'
                if not title or not href: continue
                score = headline_score(title)
                allnews.append({'title': title, 'url': href, 'publisher': publisher,
                                'published_at': date, 'category': category,
                                'impact': '風險升高' if score >= 2 else '風險緩和' if score <= -2 else '待判讀',
                                'score': score})
        except Exception: pass
    seen = set()
    out = []
    for n in sorted(allnews, key=lambda e: e.get('published_at') or '', reverse=True):
        key = n['title'].lower().strip()
        if key in seen: continue
        seen.add(key)
        out.append(n)
    return out[:12]


def headline_score(title):
    s = title.lower()
    return max(-5, min(5, sum(v for word, v in NEGATIVE.items() if word in s)
                       - sum(v for word, v in POSITIVE.items() if word in s)))


def analyze_factors(factors, news):
    """風險分數僅供解讀方向，不是機率或 AI 語意理解。"""
    score = 0
    reasons = []
    soxx = factors.get('SOXX', {}).get('change_pct')
    nasdaq = factors.get('^IXIC', {}).get('change_pct')
    oil = factors.get('CL=F', {}).get('change_pct')
    tnx = factors.get('^TNX', {}).get('change')
    twd = factors.get('TWD=X', {}).get('change_pct')
    if soxx is not None:
        delta = -2 if soxx < -2.5 else -1 if soxx < -1 else 1 if soxx > 1.5 else 0
        score += delta
        if delta: reasons.append(('半導體板塊走弱' if delta < 0 else '半導體板塊轉強', delta))
    if nasdaq is not None:
        delta = -1 if nasdaq < -1 else 1 if nasdaq > 1 else 0
        score += delta
        if delta: reasons.append(('NASDAQ 下跌' if delta < 0 else 'NASDAQ 上漲', delta))
    if oil is not None:
        delta = -1 if oil > 3 else 0
        score += delta
        if delta: reasons.append(('原油快速上漲，成本壓力可能升高', delta))
    if tnx is not None and tnx > 0.12:
        score -= 1
        reasons.append(('美債殖利率上升，估值可能承壓', -1))
    if twd is not None and twd > 1.0:
        score -= 1
        reasons.append(('美元兌台幣走高，需注意匯率波動', -1))
    # 新聞標題只作低權重事件提醒，不可假裝已讀全文
    headline_concern = len([n for n in news[:10] if n['score'] >= 3])
    if headline_concern >= 2:
        score -= 1
        reasons.append(('多則新聞標題出現衝突／通膨等風險關鍵字（未核對內文）', -1))
    score = min(5, max(-5, score))
    return {'score': score, 'label': '偏多' if score >= 2 else '偏空' if score <= -2 else '中性震盪',
            'reasons': [{'text': t, 'direction': d} for t, d in reasons],
            'method': '規則式風險雷達：市場變動＋新聞標題關鍵字；不是大語言模型判讀，也不是交易訊號。'}


def forecast(quote, globalrisk, sensitivity):
    history = quote.get('history') or []
    prices = [p['value'] for p in history if p.get('value') and p['value'] > 0]
    if len(prices) < 25 or not quote.get('price'): return None
    logs = [math.log(b / a) for a, b in zip(prices, prices[1:])]
    win = logs[-60:]
    if len(win) < 20: return None
    sd = statistics.stdev(win)
    drift = max(-0.001, min(0.001, statistics.mean(win)))
    # 低權重調整市場風險：每天最多約 0.03%，並非校準的預測模型。
    regime = max(-0.0003, min(0.0003, globalrisk['score'] * 0.00006 * sensitivity))
    drift += regime
    spot = quote['price']
    forecasts = {}
    for key, days in [('week', 5), ('month', 21), ('quarter', 63)]:
        mu = drift * days
        spread = 1.282 * sd * math.sqrt(days)
        low = spot * math.exp(mu - spread)
        mid = spot * math.exp(mu)
        high = spot * math.exp(mu + spread)
        forecasts[key] = {'low': round(low, 2), 'base': round(mid, 2), 'high': round(high, 2),
                          'period': days, 'range_type': '約80%歷史波動推估區間（非校準預測）'}
    ma20 = statistics.mean(prices[-20:]); ma60 = statistics.mean(prices[-60:]) if len(prices) >= 60 else None
    momentum = (prices[-1] / prices[-6] - 1) * 100 if len(prices) >= 6 else None
    return {'forecasts': forecasts,
            'technical': {'ma20': round(ma20, 2), 'ma60': round(ma60, 2) if ma60 else None,
                          'momentum5': round(momentum, 2) if momentum is not None else None,
                          'daily_volatility': round(sd * 100, 2), 'samples': len(win)},
            'disclaimer': '以最近最多60個交易日的對數報酬波動、簡易趨勢及市場風險評分計算。非 AI 訓練模型；80%為常態分布假設推估，未經回測校準，不代表真正的80%命中率。'}



# V3: 歷史相似情境統計預測（實際可計算，不是寫死的目標價）
# 只使用預測時點以前的價格，避免以未來資訊回填。
PERIOD_DAYS = {'day': 1, 'week': 5, 'month': 21, 'quarter': 63}


def _quantile(seq, q):
    vals = sorted(seq)
    if not vals: return None
    t = (len(vals) - 1) * q
    k = int(t)
    if k + 1 == len(vals): return vals[k]
    return vals[k] * (1 - (t-k)) + vals[k+1] * (t-k)


def _history_features(prices):
    result = [None] * len(prices)
    logreturns = [0.0] + [math.log(b/a) if a > 0 and b > 0 else 0.0 for a,b in zip(prices,prices[1:])]
    for i in range(40, len(prices)):
        # 不能使用 i 之後的觀測值
        daily = logreturns[i-19:i+1]
        m = statistics.mean(daily)
        vol = math.sqrt(sum((x-m)**2 for x in daily) / (len(daily)-1))
        ma20 = sum(prices[i-19:i+1])/20
        result[i] = (math.log(prices[i]/prices[i-5]),
                     math.log(prices[i]/prices[i-20]),
                     vol, math.log(prices[i]/ma20))
    return result


def _analog_prediction(prices, feats, anchor, horizon, neighbor_count=64):
    if anchor < 160 or horizon < 1 or not feats[anchor]: return None
    # 每一歷史候選 j 的結果是 j+h；截至 anchor 必須已知。
    max_j=anchor-horizon
    if max_j < 140:return None
    present=feats[anchor]
    options=[]
    for j in range(42,max_j+1):
        prev=feats[j]
        if prev is None:continue
        # 固定尺度防止使用未來全樣本統計量；僅供歷史類比，不代表相似就會重演。
        d=1.5*((present[0]-prev[0])/.040)**2 + ((present[1]-prev[1])/.090)**2 + \
          1.2*((present[2]-prev[2])/.015)**2 + ((present[3]-prev[3])/.065)**2
        options.append((d,j))
    if len(options)<85:return None
    count=min(neighbor_count,len(options))
    selected=sorted(options,key=lambda z:z[0])[:count]
    returns=[math.log(prices[j+horizon]/prices[j]) for _,j in selected]
    return {'returns':returns, 'analog_count':count,
            'up_ratio':sum(r>0 for r in returns)/len(returns),
            'p10':_quantile(returns,.10), 'p50':_quantile(returns,.50), 'p90':_quantile(returns,.90)}


def _walkforward(prices,feats,horizon):
    # 每一步先用當時可見的歷史預測，再與其後 h 日真實結果對照。
    # 互不重疊的驗證窗口，避免把同一個月的大量重疊樣本當獨立成功率。
    last=len(prices)-horizon-1
    if last<260:return {'samples':0,'accuracy':None,'coverage':None,'mae_pct':None}
    picks=list(range(last,max(200,last-1050),-max(1,horizon)))
    picks=picks[:75 if horizon==1 else 60 if horizon==5 else 45]
    hits=coverage=0;errors=[];n=0
    for anchor in picks:
        pred=_analog_prediction(prices,feats,anchor,horizon)
        if not pred:continue
        actual=math.log(prices[anchor+horizon]/prices[anchor])
        forecast=pred['p50']
        hits+=int((forecast>=0)==(actual>=0))
        coverage+=int(pred['p10']<=actual<=pred['p90'])
        errors.append(abs(math.exp(forecast)-math.exp(actual))*100)
        n+=1
    return {'samples':n,'accuracy':round(hits/n*100,1) if n>=15 else None,
            'coverage':round(coverage/n*100,1) if n>=15 else None,
            'mae_pct':round(statistics.mean(errors),2) if n>=15 else None,
            'method':'逐時點只使用過往資料，評估窗口間隔至少為預測期長度。樣本不足15次不顯示命中率。'}


def directional_forecast(quote, risk, symbol, sensitivity=None):
    points=quote.get('history') or []
    prices=[float(v['value']) for v in points if num(v.get('value')) and num(v.get('value'))>0]
    spot=num(quote.get('price'))
    if not spot or len(prices)<225:
        return {'available':False,'reason':f'有效歷史資料需至少225筆，目前只有{len(prices)}筆。'}
    # 避免公司行動／來源混亂產生暴漲暴跌的錯誤模式。
    if any(abs(math.log(b/a))>.40 for a,b in zip(prices,prices[1:])):
        return {'available':False,'reason':'歷史報價出現超過40%的單日跳躍，可能涉及分割或資料異常；暫停計算以避免錯誤預測。'}
    feats=_history_features(prices)
    risk_score=int(risk.get('score') or 0)
    result={}
    for key,h in PERIOD_DAYS.items():
        pred=_analog_prediction(prices,feats,len(prices)-1,h)
        if not pred:
            result[key]=None
            continue
        # 國際風險修正是透明、低權重的情境位移，不是經校準的機率。
        # 債券 ETF 避免直接套用股票市場的情緒分數。
        max_days=min(h,21)
        factor_sensitivity = (sensitivity if sensitivity is not None else STOCKS.get(symbol, {}).get('sensitivity', 1.0))
        shift=(risk_score * max_days * .00006 * factor_sensitivity) if symbol!='00953B' else 0.0
        shift=max(-.012,min(.012,shift))
        low=spot*math.exp(pred['p10']+shift)
        mid=spot*math.exp(pred['p50']+shift)
        high=spot*math.exp(pred['p90']+shift)
        up=pred['up_ratio']*100
        # 真正的「上漲機率」需要經過機率校準；只回報歷史同類情境的上漲占比。
        direction=('偏多' if up>=58 and mid>spot else '偏空' if up<=42 and mid<spot else '震盪')
        validation=_walkforward(prices,feats,h)
        result[key]={'period':h,'base':round(mid,3),'low':round(low,3),'high':round(high,3),
                     'change_pct':round((mid/spot-1)*100,2), 'up_ratio':round(up,1),
                     'analog_count':pred['analog_count'], 'direction':direction,
                     'macro_shift_pct':round((math.exp(shift)-1)*100,3),
                     'backtest':validation,'range_type':'歷史相似情境第10～90百分位（非校準信賴區間）'}
    return {'available':True,'periods':result,'sample_days':len(prices),
            'model':'歷史相似情境：比較過往5日／20日動能、20日波動率及與均線距離，挑選相近歷史樣本，統計其未來報酬。',
            'news_note':'國際因素僅用可追溯的市場風險分數做小幅位移；新聞標題不是經驗證的漲跌因果模型。',
            'prob_note':'「歷史上漲占比」不是已校準的未來上漲機率；預測價與區間可能全部落空。'}


def collect_live():
    # 先併行下載歷史與外部因子；個股盤中價會優先覆蓋次要報價
    def stock_history(pair):
        sym = pair + '.TW'
        try: return pair, get_cached('hist:' + sym, 600, lambda: yahoo_chart(sym, period='5y'))
        except Exception as e: return pair, {'error': '歷史資料暫不可用', 'history': []}
    def factor(pair):
        try: return pair, get_cached('factor:' + pair, 90, lambda: yahoo_chart(pair, period='5d'))
        except Exception: return pair, {'error': '市場資料暫不可用'}
    def mis(): return get_cached('twse_mis', 45, twse_mis)
    def twse(): return get_cached('twse_daily', 300, twse_daily)
    def news(): return get_cached('google_news', 600, google_news)
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(stock_history, s) for s in STOCKS]
        futures += [pool.submit(factor, s) for s in FACTORS]
        misf = pool.submit(mis); twsef = pool.submit(twse); newsf = pool.submit(news)
        complete = [f.result() for f in futures]
        mis_quotes = misf.result(); daily_quotes = twsef.result(); headlines = newsf.result()
    stock_hist = dict(complete[:len(STOCKS)])
    factors = dict(complete[len(STOCKS):])
    quotes = {}
    for sym, info in STOCKS.items():
        hist = stock_hist.get(sym, {})
        # 盤中 MIS > Yahoo > 官方 OpenAPI 盤後資訊；不同來源以時間標示，不把舊價當即時。
        quote = (mis_quotes.get(sym) or (hist if hist.get('price') is not None else None)
                 or daily_quotes.get(sym) or {'price': None, 'error': '報價來源目前無法連線'})
        if quote.get('price') is None and hist.get('price') is not None: quote = hist
        quote = dict(quote)
        quote['history'] = hist.get('history') or []
        quote['symbol'] = sym
        quote['name'] = info['name']
        quote['kind'] = info['type']
        quote['asof'] = quote.get('asof')
        quote['stale'] = True
        if quote.get('asof'):
            try:
                last = dt.datetime.fromisoformat(quote['asof'])
                quote['stale'] = (now() - last).total_seconds() > 900
            except Exception: pass
        quotes[sym] = quote
    risk = analyze_factors(factors, headlines)
    for sym in STOCKS:
        quotes[sym]['analysis'] = forecast(quotes[sym], risk, STOCKS[sym]['sensitivity'])
        quotes[sym]['signal'] = etf_signal(sym, quotes[sym], factors, risk)
        quotes[sym]['prediction'] = get_cached('v3predict:' + sym + ':' + str(quotes[sym]['price']) + ':' + str(risk['score']) + ':' + str((quotes[sym].get('history') or [{}])[-1].get('date')), 540, lambda s=sym: directional_forecast(quotes[s], risk, s))
    ok = sum(1 for item in quotes.values() if item.get('price') is not None)
    return {'mode': 'live', 'generated_at': iso(), 'quotes': quotes, 'factors': factors,
            'news': headlines, 'risk': risk, 'impact': impact_matrix(factors),
            'version': 3, 'status': '部分資料來源不可用' if ok < len(STOCKS) else '已取得市場資料',
            'important': '行情源可能延遲、休市或限流。請檢查每筆資料時間；預估區間不是保證漲跌。'}


def etf_signal(symbol, quote, factors, risk):
    """Transparent, non-trained factor/price signal, NOT a predictive probability."""
    analysis = quote.get('analysis') or {}
    technical = analysis.get('technical') or {}
    score = 0
    reasons = []
    price = num(quote.get('price'))
    ma20, ma60, momentum = map(num, [technical.get('ma20'), technical.get('ma60'), technical.get('momentum5')])
    if price is not None and ma20 is not None:
        part = 1 if price > ma20 * 1.008 else -1 if price < ma20 * .992 else 0
        score += part
        reasons.append({'text': f'現價相對 20 日均線：{("偏強" if part > 0 else "偏弱" if part < 0 else "接近均線")}', 'direction': part, 'type': '價格'})
    if price is not None and ma60 is not None:
        part = 1 if price > ma60 * 1.018 else -1 if price < ma60 * .982 else 0
        score += part
        reasons.append({'text': f'現價相對 60 日均線：{("偏強" if part > 0 else "偏弱" if part < 0 else "接近均線")}', 'direction': part, 'type': '價格'})
    if momentum is not None:
        part = 1 if momentum >= 2 else -1 if momentum <= -2 else 0
        score += part
        reasons.append({'text': f'近 5 個交易日動能 {momentum:+.2f}%', 'direction': part, 'type': '動能'})
    global_score = num(risk.get('score'))
    if global_score is not None:
        if symbol == '00953B':
            # Equity beta inappropriate for credit ETF; global conditions are context only.
            reasons.append({'text': '非投資等級債主要另受信用利差、利率與匯率影響；股市風險分數不直接套用', 'direction': 0, 'type': '市場'})
        else:
            modifier = 1 if global_score >= 3 else -1 if global_score <= -3 else 0
            score += modifier
            reasons.append({'text': f'全球風險雷達 {int(global_score):+d} / 5（只作低權重背景參考）', 'direction': modifier, 'type': '市場'})
    incomplete = len(quote.get('history') or []) < 60 or ma60 is None
    return {'score': score, 'direction': '偏多觀察' if score >= 2 else '偏空觀察' if score <= -2 else '震盪觀察',
            'reasons': reasons, 'coverage': '不足' if incomplete else '具基本歷史樣本',
            'method': '20/60 日均線、5 日動能及有限權重全球風險的規則式解讀；非機器學習、非交易建議。'}


def impact_matrix(factors):
    """Map observable factors to risk narratives. Exposures are qualitative, not causality."""
    mapping = [
        ('^IXIC', '美國科技股', '大型科技與成長股情緒', {'0050': 2, '00702': 1, '00713': 1, '00929': 2, '00953B': 0}),
        ('SOXX', '半導體', '科技產業鏈與台積電風向', {'0050': 3, '00702': 0, '00713': 1, '00929': 3, '00953B': 0}),
        ('CL=F', '原油', '通膨、成本與地緣衝突風險', {'0050': -1, '00702': -1, '00713': -1, '00929': -1, '00953B': -1}),
        ('^TNX', '美國10年債殖利率', '利率與估值壓力；債券更看信用利差和存續期間', {'0050': -1, '00702': -1, '00713': -1, '00929': -2, '00953B': -2}),
        ('TWD=X', '美元／台幣', '匯率對海外資產換算的影響，方向須看實際避險', {'0050': 0, '00702': 1, '00713': 0, '00929': 0, '00953B': 1})
    ]
    return [{'key':key,'name':name,'context':context,'change_pct':(factors.get(key) or {}).get('change_pct'),
             'sensitivity': ex, 'asof':(factors.get(key) or {}).get('asof')}
            for key,name,context,ex in mapping]



# V4: 任意台灣股票代碼／美國股票代碼／台灣加權指數，和五檔原有 ETF 並行。
# 嚴格驗證代號，避免讓請求指定任何第三方網址。大眾可用頁面只使用固定資料來源。
TW_POPULAR = {'2330': '台積電', '2317': '鴻海', '2454': '聯發科', '2308': '台達電',
              '2882': '國泰金', '0050': '元大台灣50', '006208': '富邦台50',
              '00713': '元大台灣高息低波', '00929': '復華台灣科技優息',
              '00953B': '群益優選非投等債'}
TW_ALIASES = {'台積電': '2330', '鴻海': '2317', '聯發科': '2454', '台達電': '2308',
              '國泰金': '2882', '元大台灣50': '0050', '富邦台50': '006208',
              '復華台灣科技優息': '00929'}
US_POPULAR = {'NVDA': 'NVIDIA', 'AAPL': 'Apple', 'MSFT': 'Microsoft', 'GOOGL': 'Alphabet',
              'AMZN': 'Amazon', 'TSLA': 'Tesla', 'META': 'Meta', 'TSM': 'TSMC ADR',
              'SPY': 'SPDR S&P500 ETF', 'QQQ': 'Invesco QQQ'}
INDEX_POPULAR = {'^TWII': '臺灣加權股價指數', '^GSPC': 'S&P 500 指數',
                 '^IXIC': 'NASDAQ 綜合指數', '^DJI': '道瓊工業指數'}
INDEX_ALIASES = {'TAIEX':'^TWII', 'TWII':'^TWII', '台股':'^TWII',
                 '台股指數':'^TWII', '加權':'^TWII', '加權指數':'^TWII',
                 '臺灣加權指數':'^TWII', '台灣加權指數':'^TWII',
                 'SP500':'^GSPC', 'S&P500':'^GSPC', 'NASDAQ':'^IXIC', 'DJI':'^DJI'}


def resolve_asset(market, raw):
    market=(market or '').lower().strip()
    symbol=(raw or '').strip().upper()
    if len(symbol)>36 or market not in ('tw','us','index'):
        raise ValueError('市場或代號不正確。請選台股、美股或指數。')
    if market=='index':
        symbol=INDEX_ALIASES.get(symbol, symbol)
        if symbol not in INDEX_POPULAR:
            raise ValueError('指數目前支援 ^TWII、^GSPC、^IXIC、^DJI。')
        return {'symbol':symbol,'yahoo':symbol,'market':'index','name':INDEX_POPULAR[symbol],
                'kind':'台灣指數' if symbol=='^TWII' else '美國指數','unit':'點','sensitivity':1.0,
                'listing':'指數','source_market':'台灣' if symbol=='^TWII' else '美國'}
    if market=='tw':
        symbol=TW_ALIASES.get(symbol, symbol)
        symbol=re.sub(r'\.(?:TW|TWO)$','',symbol)
        if not re.fullmatch(r'[0-9]{4,6}[A-Z]?',symbol):
            raise ValueError('台股請輸入股票代號（例如 2330、0050、00953B）。')
        return {'symbol':symbol,'yahoo':symbol+'.TW','market':'tw',
                'name':TW_POPULAR.get(symbol,symbol),'kind':'台灣上市／上櫃股票或 ETF',
                'unit':'元','sensitivity':1.0,'listing':'上市','source_market':'台灣'}
    if not re.fullmatch(r'[A-Z][A-Z0-9.-]{0,11}',symbol):
        raise ValueError('美股請輸入英文字母代號（例如 AAPL、NVDA、MSFT）。')
    # Yahoo uses BRK-B rather than BRK.B for classes.
    yahoo=symbol.replace('.', '-')
    return {'symbol':symbol,'yahoo':yahoo,'market':'us',
            'name':US_POPULAR.get(symbol,symbol),'kind':'美國股票／ETF',
            'unit':'美元','sensitivity':1.0,'listing':'美股','source_market':'美國'}


def single_twse_mis(asset):
    symbol=asset['symbol']
    channel='tse_t00.tw' if asset['market']=='index' and symbol=='^TWII' else 'tse_'+symbol+'.tw'
    if asset['market']=='index' and symbol!='^TWII': return None
    url='https://mis.twse.com.tw/stock/api/getStockInfo.jsp?'+urllib.parse.urlencode({'ex_ch':channel,'json':'1','delay':'0'})
    try:
        data=json.loads(fetch(url, timeout=6))
        row=(data.get('msgArray') or [None])[0]
        if not row: return None
        price=num(row.get('z')) or num(row.get('pz'))
        prev=num(row.get('y'))
        if price is None: return None
        stamp=None
        if row.get('tlong'):
            try: stamp=dt.datetime.fromtimestamp(int(row['tlong'])/1000,TW).isoformat(timespec='seconds')
            except (OSError,ValueError): pass
        if not stamp and row.get('d') and row.get('t'):
            try: stamp=dt.datetime.strptime(row['d']+' '+row['t'],'%Y%m%d %H:%M:%S').replace(tzinfo=TW).isoformat(timespec='seconds')
            except ValueError: pass
        return {'price':price,'previous':prev,'change':price-prev if prev else None,
                'change_pct':round((price/prev-1)*100,3) if prev else None,
                'asof':stamp,'source':'臺灣證交所 MIS（盤中；時間依來源）',
                'url':'https://mis.twse.com.tw/stock/index.jsp'}
    except Exception: return None


def fetch_asset_history(asset):
    yahoo=asset['yahoo']
    try:
        return get_cached('v4-hist:'+yahoo,600,lambda: yahoo_chart(yahoo,period='5y')),yahoo
    except Exception:
        if asset['market']=='tw':
            yahoo=asset['symbol']+'.TWO'
            try:
                result=get_cached('v4-hist:'+yahoo,600,lambda: yahoo_chart(yahoo,period='5y'))
                asset['listing']='上櫃'
                asset['kind']='台灣上櫃股票或 ETF'
                return result,yahoo
            except Exception: pass
        return {'price':None,'history':[],'error':'外部歷史行情暫時無法取得'},asset['yahoo']


def dynamic_factors():
    def one(ticker):
        try: return ticker, get_cached('factor:'+ticker,90,lambda: yahoo_chart(ticker,period='5d'))
        except Exception: return ticker,{}
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        r=dict(pool.map(one,['^IXIC','SOXX','CL=F','^TNX','TWD=X']))
    risk=analyze_factors(r,[])
    risk['note']='全球風險分數僅參考公開市場波動，非新聞全文理解，也未按單一公司產業曝險校準。'
    risk['factors_ok']=sum(1 for x in r.values() if x.get('price') is not None)
    if risk['factors_ok']==0:
        risk['score']=0;risk['label']='國際因子無資料（未調整）'
    return risk,r


def get_dynamic_asset(market,symbol):
    asset=resolve_asset(market,symbol)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        history_f=pool.submit(fetch_asset_history,asset)
        live_f=pool.submit(single_twse_mis,asset) if (asset['market']=='tw' or asset['symbol']=='^TWII') else None
        history,yahoo=history_f.result()
        mis=live_f.result() if live_f else None
    quote=dict(mis or history)
    if mis and (history.get('history')):
        quote['history']=history['history']
    elif history.get('price') is not None:
        quote=history
    if quote.get('price') is None and history.get('price') is not None:
        quote=dict(history)
    quote['symbol']=asset['symbol']
    quote['yahoo_symbol']=yahoo
    quote['name']=TW_POPULAR.get(asset['symbol']) or INDEX_POPULAR.get(asset['symbol']) or US_POPULAR.get(asset['symbol']) or history.get('display_name') or asset['name']
    quote['market']=asset['market'];quote['market_label']=asset['source_market']
    quote['listing']=asset['listing'];quote['kind']=asset['kind'];quote['unit']=asset['unit']
    quote['currency']='TWD' if asset['market']=='tw' else ('USD' if asset['market']=='us' else 'INDEX')
    quote['history']=history.get('history') or []
    quote['stale']=True
    if quote.get('asof'):
        try:
            stamp=dt.datetime.fromisoformat(quote['asof'])
            quote['stale']=(now()-stamp).total_seconds()>900
        except (ValueError,TypeError): pass
    # 較新的 MIS 盤中價若恰無時間，保守不宣稱即時。
    risk,factors=dynamic_factors()
    quote['signal']=etf_signal(asset['symbol'],quote,factors,risk)
    quote['prediction']=get_cached('v4-pred:'+market+':'+asset['symbol']+':'+str(quote.get('price'))+':'+str(risk.get('score'))+':'+str((quote.get('history') or [{}])[-1].get('date')),600,
        lambda: directional_forecast(quote,risk,asset['symbol'],asset['sensitivity']))
    # 網頁只需近一年走勢；預測使用完整歷史，減輕傳輸量。
    quote['sample_days']=len(quote['history'])
    quote['history']=quote['history'][-260:]
    return {'mode':'live','generated_at':iso(),'asset':quote,'risk':risk,'version':4,
            'important':'預測為歷史相似情境統計。非實際勝率保證；行情可能延遲、休市或受到資料提供者限制。'}

def sample_data():
    # 僅供無網路視覺驗收；前端醒目顯示 DEMO 標記，絕非市場真實數據。
    import random
    random.seed(42)
    q = {}
    values = {'0050': 92.1, '00702': 26.1, '00713': 59.2, '00929': 22.5, '00953B': 9.6}
    for code, spot in values.items():
        seq = [spot * .92]
        for _ in range(630): seq.append(seq[-1] * math.exp(random.gauss(0.00085, 0.010)))
        seq = [v * spot / seq[-1] for v in seq]
        hist = [{'date': (now().date() - dt.timedelta(days=(630-i))).isoformat(), 'value': round(v, 4)} for i, v in enumerate(seq)]
        q[code] = {'price': spot, 'previous': round(spot * 1.006, 2), 'change': round(spot - spot*1.006, 3),
                   'change_pct': -0.6, 'asof': iso(), 'stale': False,
                   'source': '示範資料（非即時行情）', 'symbol': code, 'name': STOCKS[code]['name'],
                   'kind': STOCKS[code]['type'], 'history': hist}
    risk = {'score': -2, 'label': '偏空', 'reasons': [{'text': '示範：科技股走弱', 'direction': -1}],
            'method': '僅供介面示範，與真實行情無關'}
    for code in q: q[code]['analysis'] = forecast(q[code], risk, STOCKS[code]['sensitivity'])
    fs = {key: {'price': v, 'previous': v * .996, 'change_pct': .4, 'asof': iso(), 'source': '示範資料（非即時行情）'}
          for key, v in zip(FACTORS, [39000, 23000, 290, 74, 31.8, 4.1])}
    for code in q: q[code]['signal'] = etf_signal(code, q[code], fs, risk)
    for code in q: q[code]['prediction'] = directional_forecast(q[code], risk, code)
    return {'mode': 'demo', 'generated_at': iso(), 'quotes': q, 'factors': fs,
            'news': [], 'risk': risk, 'impact': impact_matrix(fs), 'version': 3, 'status': 'DEMO 模式：全部數字均為虛構',
            'important': '這是示範資料，請關閉 --demo 模式以接收實際市場資料。'}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / 'static'), **kwargs)
    def _send_json(self,code,obj):
        raw=json.dumps(obj,ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _authorized(self):
        # Local mode is unrestricted only on loopback. Public-bound processes
        # must have a configured user and password before startup.
        if not self.server.auth_user:
            return True
        header = self.headers.get('Authorization', '')
        if not header.startswith('Basic ') or len(header) > 8192:
            return False
        try:
            raw = base64.b64decode(header[6:], validate=True).decode('utf-8')
            user, sep, pwd = raw.partition(':')
            if not sep: return False
            return (hmac.compare_digest(user.encode('utf-8'), self.server.auth_user.encode('utf-8'))
                    and hmac.compare_digest(pwd.encode('utf-8'), self.server.auth_password.encode('utf-8')))
        except (ValueError, UnicodeDecodeError, binascii.Error):
            return False

    def _require_login(self):
        self.send_response(401)
        self.send_header('WWW-Authenticate', 'Basic realm="VECTOR Private ETF Forecast", charset="UTF-8"')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def do_GET(self):
        # Leave only the low-information Render health check unauthenticated.
        # Never expose quotes, forecasts or any website files without a login.
        if self.path.split('?', 1)[0] == '/api/health':
            raw = json.dumps({'app': 'VECTOR_ETF_FORECAST', 'status': 'ok'},
                             ensure_ascii=False).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if not self._authorized():
            self._require_login()
            return
        if self.path.split('?', 1)[0] == '/favicon.ico':
            self.send_response(204)
            self.send_header('Cache-Control','max-age=86400')
            self.end_headers()
            return
        if self.path.split('?', 1)[0] in ('/**','/%2A%2A'):
            self.send_response(302)
            self.send_header('Location','/')
            self.end_headers()
            return
        if self.path.split('?',1)[0] == '/api/asset':
            try:
                parsed=urllib.parse.urlsplit(self.path)
                query=urllib.parse.parse_qs(parsed.query,max_num_fields=10)
                market=(query.get('market') or [''])[0]
                symbol=(query.get('symbol') or [''])[0]
                # Basic per-client pressure limit for a publicly reachable endpoint.
                ip=self.client_address[0]
                stamp=time.monotonic()
                with _lock:
                    hits=_cache.get('v4-rate:'+ip,[])
                    hits=[t for t in hits if stamp-t<60]
                    if len(hits)>=16:
                        blocked=True
                    else:
                        blocked=False
                        hits.append(stamp)
                    _cache['v4-rate:'+ip]=hits
                if blocked:
                    self._send_json(429,{'error':'請求過於頻繁；請稍後再查詢。'})
                    return
                resolve_asset(market,symbol)
                data=get_cached('v4-asset:'+market+':'+symbol.upper().strip(),150,
                       lambda: get_dynamic_asset(market,symbol))
                self._send_json(200,data)
            except ValueError as e:
                self._send_json(400,{'error':str(e)})
            except Exception:
                self._send_json(503,{'error':'外部行情服務暫時無法使用，請稍後更新；未產生虛構預測。'})
            return
        if self.path.startswith('/api/overview'):
            try:
                data = sample_data() if self.server.demo else collect_live()
                raw = json.dumps(data, ensure_ascii=False).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except Exception as e:
                payload = json.dumps({'error': str(e), 'generated_at': iso()}).encode('utf-8')
                self.send_response(503)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            return
        super().do_GET()
    def log_message(self, fmt, *args):
        print('%s %s' % (self.log_date_time_string(), fmt % args))


def main():
    parser = argparse.ArgumentParser(description='ETF 國際情勢雷達')
    parser.add_argument('--port', type=int, default=int(os.environ.get('PORT', '8765')))
    parser.add_argument('--host', default='0.0.0.0' if os.environ.get('RENDER') else '127.0.0.1')
    parser.add_argument('--demo', action='store_true', help='展示用虛構資料，不連外')
    parser.add_argument('--open', action='store_true', help='伺服器啟動成功後自動開啟瀏覽器')
    args = parser.parse_args()
    username = os.environ.get('ETF_DASH_USER', '').strip()
    password = os.environ.get('ETF_DASH_PASSWORD', '')
    is_public_bind = args.host not in ('127.0.0.1', 'localhost', '::1')
    if (username and not password) or (password and not username):
        parser.error('ETF_DASH_USER 與 ETF_DASH_PASSWORD 必須同時設定。')
    missing = [f for f in ('index.html', 'app.js', 'styles.css')
               if not (ROOT / 'static' / f).is_file()]
    if missing:
        parser.error('網頁檔案缺失：' + ', '.join(missing) + '；請完整解壓縮 ZIP，保留 static 資料夾。')
    server = None
    for port in range(args.port, args.port + 10):
        try:
            server = ThreadingHTTPServer((args.host, port), Handler)
            break
        except OSError as exc:
            if exc.errno not in (48, 98, 10048):
                raise
            print(f'連接埠 {port} 已被其他程式使用，嘗試 {port + 1} ...', flush=True)
    if server is None:
        parser.error(f'從 {args.port} 開始連續 10 個埠都無法使用，請關閉其他伺服器再試。')
    server.demo = args.demo
    server.auth_user = username
    server.auth_password = password
    actual_port = server.server_address[1]
    url = f'http://{args.host}:{actual_port}/'
    print(f'啟動 ETF 雷達：{url} ' + ('(DEMO 展示資料)' if args.demo else '(真實資料來源)'), flush=True)
    print(f'檢測網址：{url}api/health', flush=True)
    print('保持此視窗開啟；按 Ctrl+C 停止。', flush=True)
    if args.open:
        opener = threading.Timer(0.7, lambda: webbrowser.open(url))
        opener.daemon = True
        opener.start()
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()


if __name__ == '__main__': main()
