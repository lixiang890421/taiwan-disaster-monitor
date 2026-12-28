import sys
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
import render_monitor as m

def sample(at):
    locs=[{"locationName":c,"hazardConditions":{"hazards":[]}} for c in m.CITIES]
    locs[0]["hazardConditions"]["hazards"]=[{"info":{"phenomena":"豪雨","significance":"特報"},
        "validTime":{"startTime":m.stamp(at-timedelta(hours=1)),"endTime":m.stamp(at+timedelta(hours=1))}}]
    return {"success":"true","records":{"location":locs}}

class Tests(unittest.TestCase):
    def setUp(self):
        m.STATE.clear(); m.LAST.clear()
    def test_weather_city_and_time(self):
        at=m.now(); data=sample(at)
        result=m.weather_events(data,at)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]["city"],m.CITIES[0])
        self.assertEqual(result[0]["type"],"豪雨特報")
        self.assertEqual(m.weather_events(data,at+timedelta(hours=2)),[])
    def test_empty(self):
        at=m.now(); data=sample(at); data["records"]["location"][0]["hazardConditions"]["hazards"]=[]
        self.assertEqual(m.weather_events(data,at),[])
    def test_invalid_response(self):
        with self.assertRaises(ValueError): m.weather_events({"success":"false"},m.now())
        data=sample(m.now()); data["records"]["location"].pop()
        with self.assertRaises(ValueError): m.weather_events(data,m.now())
    def test_failure_and_expiry(self):
        at=m.now(); m.LAST["cwa"]=m.weather_events(sample(at),at)
        m.STATE["cwa"]={"name":"CWA","url":m.WARNING,"status":"已更新","last_success":m.stamp(at),"checked_at":m.stamp(at)}
        with patch.dict(m.SOURCES,{"cwa":("CWA",m.WARNING,lambda t: (_ for _ in ()).throw(RuntimeError("SECRET")),60)}):
            with self.assertLogs(level="WARNING") as logs: m.poll_source("cwa")
            self.assertNotIn("SECRET",str(logs.output))
            snap=m.snapshot()
            self.assertIn("更新異常",snap["events"][0]["title"])
            self.assertNotIn("SECRET",str(snap))
            self.assertEqual(m.snapshot("臺南市")["events"],[])
            with patch.object(m,"now",return_value=at+timedelta(minutes=4)):
                self.assertEqual(m.snapshot()["events"],[])
    def test_startup_unknown(self):
        snap=m.snapshot()
        self.assertEqual(snap["events"],[])
        self.assertEqual(snap["sources"][0]["status"],"尚未取得資料")
    def test_dgpa_rows(self):
        try: import bs4
        except ImportError: self.skipTest("BeautifulSoup unavailable locally")
        at=m.now(); d=f"{at.year-1911}年 {at.month}月 {at.day}日 天然災害停止上班及上課情形"
        html=f"<h1>{d}</h1><table><tr><td>臺南市</td><td>山區停止上班及上課，其餘正常上班上課</td></tr></table>"
        result=m.dgpa_events(html,at)
        self.assertEqual(len(result),1); self.assertIn("其餘正常",result[0]["title"])
        self.assertEqual(m.dgpa_events(f"<h1>{d}</h1><p>無停班停課訊息</p>",at),[])
    def test_flask_routes(self):
        try: import flask
        except ImportError: self.skipTest("Flask unavailable locally")
        from app import app
        with app.test_client() as client:
            self.assertEqual(client.get("/health").status_code,200)
            self.assertIn(b"120s",client.get("/").data)
            for path in ("/city/tainan","/city/taipei","/api/ticker?city="+m.CITIES[0]):
                self.assertEqual(client.get(path).status_code,200)
            self.assertEqual(client.get("/api/ticker?city=invalid").status_code,400)
if __name__=="__main__": unittest.main()
