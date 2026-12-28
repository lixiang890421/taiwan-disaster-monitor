"""Single-instance polling for Render. No credentials or raw errors reach visitors."""
import json
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlsplit, urlencode
from urllib.request import Request, urlopen

TW = timezone(timedelta(hours=8))
CITIES = "基隆市 臺北市 新北市 桃園市 新竹市 新竹縣 苗栗縣 臺中市 彰化縣 南投縣 雲林縣 嘉義市 嘉義縣 臺南市 高雄市 屏東縣 宜蘭縣 花蓮縣 臺東縣 澎湖縣 金門縣 連江縣".split()
WARNING = "https://www.cwa.gov.tw/V8/C/P/Warning/W26.html"
API = "https://opendata.cwa.gov.tw/api/v1/rest/datastore/W-C0033-001"
DGPA = "https://www.dgpa.gov.tw/typh/daily/nds.html"
TAINAN = "https://www.tainan.gov.tw/News.aspx?n=13370&sms=9748"
TSUNAMI = "https://scweb.cwa.gov.tw/zh-tw/tsunami"
INTERVAL = max(60, int(os.getenv("CHECK_INTERVAL", "60")))
LOCK = threading.Lock()
STATE = {}
LAST = {}
FAILURES = {}
_STARTED = False

def now():
    return datetime.now(TW)

def stamp(t):
    return t.isoformat(timespec="seconds")

def parse_time(v):
    if not isinstance(v, str) or not v:
        raise ValueError("invalid timestamp")
    t = datetime.fromisoformat(v.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("missing timezone")
    return t

def get(url, params=None):
    if params:
        url += "?" + urlencode(params)
    with urlopen(Request(url, headers={"User-Agent": "TaiwanDisasterMonitor/Render (public information aggregator)"}), timeout=12) as res:
        body = res.read(2_000_001)
        if len(body) > 2_000_000:
            raise ValueError("response exceeds limit")
        return body.decode("utf-8-sig")

def event(source, city, typ, title, url, level="L1", expires=None, verified=True):
    return dict(source=source, city=city, type=typ, title=title, url=url,
                level=level, verified=verified, expires_at=stamp(expires) if expires else None)

def field(d, key):
    if isinstance(d, dict):
        if key in d:
            return d[key]
        for value in d.values():
            v = field(value, key)
            if v is not None:
                return v
    elif isinstance(d, list):
        for value in d:
            v = field(value, key)
            if v is not None:
                return v
    return None

def weather_events(payload, at):
    if str(payload.get("success")).lower() != "true":
        raise ValueError("CWA response unsuccessful")
    locations = payload["records"]["location"]
    if not isinstance(locations, list):
        raise ValueError("unexpected location structure")
    seen, out = set(), []
    for loc in locations:
        city = loc["locationName"].replace("台", "臺")
        if city not in CITIES:
            continue
        seen.add(city)
        hazards = loc["hazardConditions"]["hazards"]
        if not isinstance(hazards, list):
            raise ValueError("unexpected hazard structure")
        for hazard in hazards:
            phenomenon = field(hazard, "phenomena")
            significance = field(hazard, "significance")
            if not isinstance(phenomenon, str) or not phenomenon.strip():
                raise ValueError("missing phenomenon")
            if not isinstance(significance, str):
                raise ValueError("missing significance")
            start = parse_time(field(hazard, "startTime"))
            end = parse_time(field(hazard, "endTime"))
            if not start <= at < end:
                continue
            label = phenomenon if phenomenon.endswith(significance) else phenomenon + significance
            level = "L1"
            for word, candidate in [("超大豪雨","L4"),("大豪雨","L3"),("豪雨","L2"),("颱風","L3")]:
                if word in phenomenon:
                    level = candidate
                    break
            out.append(event("中央氣象署", city, label, city+"："+label, WARNING, level, end))
    if seen != set(CITIES):
        raise ValueError("incomplete county coverage")
    return out

def cwa(at):
    key = os.getenv("CWA_API_KEY", "").strip()
    if not key:
        raise RuntimeError("missing configuration")
    return weather_events(json.loads(get(API, {"Authorization": key, "format": "JSON"})), at)

def dgpa_events(html, at):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(" ", strip=True)
    date = re.search(r"(\d{3})年\s*(\d{1,2})月\s*(\d{1,2})日\s*天然災害停止上班及上課情形", text)
    if not date or (int(date[1])+1911, int(date[2]), int(date[3])) != (at.year, at.month, at.day):
        raise ValueError("missing/current date mismatch")
    if "無停班停課訊息" in text:
        return []
    out, found = [], False
    for row in soup.select("tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) < 2:
            continue
        city = re.sub(r"\s+", "", cells[0].get_text()).replace("台","臺")
        if city not in CITIES:
            continue
        found = True
        content = " ".join(c.get_text(" ", strip=True) for c in cells[1:])
        if not content:
            raise ValueError("missing closure decision")
        # Preserve actual district, time and normal-work wording; never infer entire city.
        out.append(event("人事行政總處", city, "停班停課公告", content, DGPA,
                         "L1", at+timedelta(minutes=10)))
    if not found:
        raise ValueError("unrecognised closure table")
    return out

def local_events(html, at):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    out, recognised = [], False
    keywords = ("災害應變中心", "預防性撤離", "收容所", "淹水警戒", "停班停課", "停止上班", "水情應變")
    for row in soup.select("tr"):
        cells = row.find_all("td", recursive=False)
        if not cells:
            continue
        date = re.fullmatch(r"(\d{3})-(\d{2})-(\d{2})", cells[0].get_text(strip=True))
        if not date:
            continue
        recognised = True
        date_obj = datetime(int(date[1])+1911,int(date[2]),int(date[3]),tzinfo=TW)
        if not (at.date()-timedelta(days=1) <= date_obj.date() <= at.date()):
            continue
        for a in row.find_all("a", href=True):
            title = a.get_text(" ", strip=True)
            url = urljoin(TAINAN, a["href"])
            u = urlsplit(url)
            if u.scheme != "https" or u.hostname != "www.tainan.gov.tw" or "News_Content.aspx" not in u.path:
                continue
            if any(k in title for k in keywords):
                out.append(event("臺南市政府", "臺南市", "地方公告", title, url, "L1",
                                 date_obj+timedelta(days=2), False))
    if not recognised:
        raise ValueError("unrecognised local news list")
    return out

SOURCES = {
    "cwa": ("中央氣象署天氣警特報", WARNING, cwa, INTERVAL),
    "dgpa": ("人事行政總處停班停課", DGPA, lambda t: dgpa_events(get(DGPA),t), INTERVAL),
    "tainan": ("臺南市府新聞", TAINAN, lambda t: local_events(get(TAINAN),t), max(180,INTERVAL)),
}

def poll_source(key):
    name, url, fn, interval = SOURCES[key]
    at = now()
    try:
        result = fn(at)
        with LOCK:
            LAST[key] = result
            FAILURES[key] = 0
            STATE[key] = dict(name=name,url=url,status="已更新",checked_at=stamp(at),last_success=stamp(at))
        logging.info("source=%s ok events=%d",key,len(result))
    except Exception as exc:
        # HTTP errors can contain the Authorization query string; log only exception class.
        with LOCK:
            prev = STATE.get(key,{})
            FAILURES[key] = min(FAILURES.get(key,0)+1,5)
            STATE[key] = dict(name=name,url=url,status="資料暫時無法確認",checked_at=stamp(at),
                              last_success=prev.get("last_success"))
        logging.warning("source=%s error=%s",key,type(exc).__name__)

def snapshot(city=None):
    at = now()
    with LOCK:
        statuses = []
        events = []
        for key,(name,url,fn,interval) in SOURCES.items():
            status = dict(STATE.get(key,dict(name=name,url=url,status="尚未取得資料",checked_at=None,last_success=None)))
            last = status.get("last_success")
            fresh = bool(last and at-parse_time(last) <= timedelta(seconds=interval*3))
            if status["status"] == "已更新" and not fresh:
                status["status"] = "資料逾時"
            statuses.append(status)
            if not fresh:
                continue
            for item in LAST.get(key,[]):
                if item["expires_at"] and parse_time(item["expires_at"]) <= at:
                    continue
                if city and item["city"] != city:
                    continue
                copy = dict(item)
                if status["status"] != "已更新":
                    copy["title"] = "上次取得（更新異常，請查證）｜"+copy["title"]
                events.append(copy)
        statuses.append(dict(name="中央氣象署地震／海嘯",url=TSUNAMI,status="僅官方連結，尚未自動判讀",checked_at=None,last_success=None))
        statuses.append(dict(name="臺南災害應變告示網",url="https://disaster.tainan.gov.tw/",status="僅官方連結，尚未自動判讀",checked_at=None,last_success=None))
    unique = {(e["source"],e["city"],e["title"],e["url"]):e for e in events}
    events = sorted(unique.values(), key=lambda e:e["level"], reverse=True)
    return {"events":events,"sources":statuses}

def loop():
    due = {key:0.0 for key in SOURCES}
    with ThreadPoolExecutor(max_workers=3) as pool:
        while True:
            tick = time.monotonic()
            keys = [key for key,when in due.items() if tick >= when]
            if keys:
                list(pool.map(poll_source,keys))
                for key in keys:
                    # Never overlap cycles; skip missed ticks rather than hammering source.
                    delay = min(900, SOURCES[key][3] * (2 ** FAILURES.get(key,0)))
                    due[key] = max(tick+delay,time.monotonic()+1)
            time.sleep(1)

def start():
    global _STARTED
    with LOCK:
        if _STARTED:
            return
        _STARTED = True
    threading.Thread(target=loop,name="disaster-monitor",daemon=True).start()
