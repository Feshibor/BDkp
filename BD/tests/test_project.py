import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient

from app.db import ROOT, connect
from app.main import app
from scripts.concurrency import naive_example, protected
from scripts.setup_db import admin, migrate, temporary_db

FIXED = "2025-02-01 12:00:00+03"


def control_rows(db):
    for day,minutes,amount in [(1,10,199),(3,20,169)]:
        key = db.execute("""INSERT INTO bookings(client_id,scooter_id,tariff_id,created_at,
            starts_at,ends_at,state,start_price,minute_price)
            SELECT 1,35,1,t,t,t+interval '30 min','done',49,6
            FROM (SELECT make_timestamptz(2020,1,%s,12,0,0,'Europe/Moscow') AS t) q
            RETURNING id""",(day,)).fetchone()[0]
        db.execute("""INSERT INTO rides SELECT id,starts_at,90,starts_at+make_interval(mins=>%s),70
                      FROM bookings WHERE id=%s""",(minutes,key))
        db.execute("""INSERT INTO payments SELECT booking_id,returned_at,'card',%s FROM rides
                      WHERE booking_id=%s""",(amount,key))
        if day==1:
            db.execute("INSERT INTO booking_extras VALUES (%s,4,90)",(key,))
    db.execute("""INSERT INTO repairs(scooter_id,reason,opened_at,closed_at,cost)
                  VALUES (35,'Тормоза','2020-01-02 10:00+03','2020-01-02 12:00+03',80)""")


class DatabaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = temporary_db()
        name = temp.__enter__()
        cls.addClassCleanup(temp.__exit__,None,None,None)
        env = patch.dict(os.environ, {"PGDATABASE":name})
        env.start()
        cls.addClassCleanup(env.stop)
        migrate(name,anchor=FIXED,before_rules=control_rows)
        cls.http = TestClient(app)
        cls.addClassCleanup(cls.http.close)

    def call(self, method, url, data=None, expected=200):
        response = self.http.request(method, "/api/"+url, json=data)
        self.assertEqual(response.status_code,expected,response.text[:300])
        return response.json()

    def book(self, unit=35, **params):
        data = {"client_id":1,"scooter_id":unit,"tariff_id":1,"minutes":30,"extra_ids":[1]}
        return self.call("POST","bookings",data|params,201)["id"]

    def table(self, key):
        return self.call("GET",f"reports/{key}?start=2020-01-01&end=2020-01-03")["items"]

    def test_swagger_and_openapi(self):
        response = self.http.get("/")
        self.assertEqual(response.url.path,"/docs")
        self.assertIn("SwaggerUIBundle",response.text)
        self.assertNotIn("cdn.jsdelivr.net",response.text)
        schema = self.http.get("/openapi.json").json()
        self.assertTrue(all(path.startswith("/api/") for path in schema["paths"]))
        sample = schema["components"]["schemas"]["Reservation"]["example"]
        key = self.call("POST","bookings",sample,201)["id"]
        self.call("DELETE",f"bookings/{key}")
        examples = schema["paths"]["/api/bookings/{item_id}/return"]["post"]["requestBody"]
        self.assertEqual(set(examples["content"]["application/json"]["examples"]),{"normal","damaged"})
        self.assertEqual(self.call("GET","reports/daily")["total"],30)
        self.assertEqual(len(self.call("GET","reports")),9)
        self.call("GET","scooters?status=wrong",expected=422)

    def test_create_update_read_delete(self):
        forms = {
            "clients":({"full_name":"Иван Петров","phone":"+70008888123"},{"enabled":False}),
            "scooters":({"code":"DEMO-1","model_id":1,"battery":80},{"battery":71}),
            "models":({"name":"Учебная модель","range_km":45},{"range_km":70}),
            "tariffs":({"name":"Тест","start_price":5,"minute_price":3},{"minute_price":4}),
            "extras":({"name":"Очки","price":80},{"price":99})
        }
        for key,(data,change) in forms.items():
            with self.subTest(key=key):
                row = self.call("POST",key,data,201)
                url = f"{key}/{row['id']}"
                self.call("PUT",url,data|change)
                item = self.call("GET",url)
                for k,v in change.items():
                    self.assertEqual(item[k],v)
                self.call("DELETE",url)
                self.call("GET",url,expected=404)
                if key=="scooters":
                    with connect() as db:
                        audit = db.execute("""SELECT * FROM audit_log WHERE entity='scooters'
                                      AND object_id=%s ORDER BY id""",(row["id"],)).fetchall()
                        self.assertEqual([r["operation"] for r in audit],["INSERT","UPDATE","DELETE"])
                        self.assertEqual((audit[1]["before_row"]["battery"],audit[1]["after_row"]["battery"]),(80,71))

    def test_inputs_pagination_and_foreign_key(self):
        self.call("POST","clients",{"full_name":"Тест","phone":"1"},422)
        self.call("POST","scooters",{"code":"ABC","model_id":1,"battery":101},422)
        self.call("DELETE","models/1",expected=409)
        self.call("GET","clients?sort=bad",expected=422)
        row = self.call("GET","scooters?q=VR-&sort=code&order=asc&page=2&size=3")
        self.assertEqual(row["items"][0]["code"],"VR-004")
        self.assertEqual(self.call("GET","scooters?status=low")["total"],2)
        self.assertIn("/api/bookings/{item_id}/return",self.http.get("/openapi.json").json()["paths"])

    def test_batch_and_malformed_file(self):
        url = "/api/import/clients"
        response = self.http.post(url, content=(ROOT/"data/clients.csv").read_bytes(),
                                  headers={"Content-Type":"text/csv"})
        self.assertEqual(response.json()["inserted"],3,response.text)
        self.assertEqual([e["line"] for e in response.json()["errors"]],[4,5])
        self.assertEqual(self.http.post(url,content=b"wrong\n",headers={"Content-Type":"text/csv"}).status_code,422)

    def test_russian_search_under_c_locale(self):
        x = self.call("GET","clients?q=кирилл&sort=full_name")
        self.assertEqual(x["total"],12)
        self.assertEqual(x,self.call("GET","clients?q=КИРИЛЛ&sort=full_name"))
        self.assertEqual(self.call("GET","clients?q=%25")["total"],0)

    def test_business_constraints(self):
        data = {"client_id":1,"scooter_id":12,"tariff_id":1,"minutes":5}
        for change in ({},{"scooter_id":9},{"scooter_id":14,"client_id":239},
                       {"scooter_id":14,"tariff_id":4}):
            self.call("POST","bookings",data|change,409)
        key = self.book(unit=13,minutes=5)
        self.call("DELETE",f"bookings/{key}")
        self.call("POST",f"bookings/{key}/issue",expected=409)
        self.call("POST","repairs",{"scooter_id":1,"reason":"Проверка"},409)

    def test_adjacent_slots_and_reschedule(self):
        t = datetime.now(timezone.utc)+timedelta(days=3)
        key = self.book(starts_at=t.isoformat())
        other = self.book(starts_at=(t+timedelta(minutes=30)).isoformat())
        self.call("POST",f"bookings/{key}/issue",expected=409)
        self.call("PUT",f"bookings/{other}",{"starts_at":t.isoformat(),"minutes":10},409)
        self.call("DELETE",f"bookings/{key}")
        self.call("PUT",f"bookings/{other}",{"starts_at":t.isoformat(),"minutes":10})
        self.call("DELETE",f"bookings/{other}")

    def test_atomic_issue_return_repair(self):
        key = self.book()
        url = f"bookings/{key}"
        self.call("POST",url+"/issue")
        self.call("POST",url+"/issue",expected=409)
        self.assertEqual(self.call("GET",url)["state"],"active")
        with connect() as db:
            original = db.execute("SELECT battery FROM scooters WHERE id=35").fetchone()
        with self.assertRaises(psycopg.errors.CheckViolation):
            with connect() as db:
                db.execute("SELECT accept_return(%s,2,'cash','X')",(key,))
        with connect() as db:
            self.assertEqual(db.execute("SELECT battery FROM scooters WHERE id=35").fetchone(),original)
            self.assertIsNone(db.execute("SELECT FROM payments WHERE booking_id=%s",(key,)).fetchone())
            self.assertIsNone(db.execute("SELECT returned_at FROM rides WHERE booking_id=%s",(key,)).fetchone()["returned_at"])
            self.assertEqual(db.execute("""SELECT count(*) AS n FROM audit_log WHERE entity='bookings'
                                        AND object_id=%s""",(key,)).fetchone()["n"],2)
        self.assertEqual(self.call("GET",url)["state"],"active")
        result = self.call("POST",url+"/return",{"battery":12,"method":"card","issue":"Замена фары"})
        self.assertEqual(result["amount"],105)
        self.assertEqual(self.call("GET",url)["state"],"done")
        self.call("POST",url+"/return",{"battery":10,"method":"cash"},409)
        self.assertEqual(self.call("GET","scooters/35")["status"],"repair")
        job = self.call("GET","repairs?status=open&q=VR-035")["items"][0]
        self.call("POST",f"repairs/{job['id']}/close",{"cost":550,"battery":90})
        self.assertEqual(self.call("GET","scooters/35")["status"],"free")
        history = self.call("GET","scooters/35/history")
        self.assertIn(key,[r["id"] for r in history if r["state"]=="done"])
        times = [datetime.fromisoformat(r["starts_at"]) for r in history]
        self.assertEqual(times, sorted(times, reverse=True))

    def test_rollback_bad_extra(self):
        with connect() as db:
            before = db.execute("SELECT count(*) AS n FROM bookings").fetchone()
            with self.assertRaises(psycopg.errors.RaiseException):
                with db.transaction():
                    db.execute("SELECT reserve(1,35,1,NULL,60,ARRAY[1,9999])")
            self.assertEqual(before,db.execute("SELECT count(*) AS n FROM bookings").fetchone())

    def test_price_snapshot(self):
        self.call("PUT","tariffs/2",{"name":"Прогулка","start_price":99,"minute_price":4.5})
        key = self.book(unit=34,tariff_id=2)
        self.call("PUT","tariffs/2",{"name":"Прогулка","start_price":199,"minute_price":10})
        row = self.call("GET",f"bookings/{key}")
        self.assertEqual((row["start_price"],row["minute_price"]),(99,4.5))
        self.call("DELETE",f"bookings/{key}")

    def test_privileges(self):
        with connect() as db:
            self.assertEqual(db.execute("SELECT current_user").fetchone()["current_user"],"virazh_app")
            for command in ["DELETE FROM bookings","UPDATE payments SET amount=10",
                            "DELETE FROM audit_log","CREATE TABLE rental.hack(x int)"]:
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    with db.transaction():
                        db.execute(command)

    def test_api_overlap_and_repair_lifecycle(self):
        start = (datetime.now(timezone.utc)+timedelta(days=12)).isoformat()
        key = self.book(unit=31,starts_at=start)
        response = self.call("POST","bookings",{"client_id":2,"scooter_id":31,
                             "tariff_id":2,"starts_at":start,"minutes":45},409)
        self.assertEqual(response["sqlstate"],"23P01")
        self.call("DELETE",f"bookings/{key}")
        payload = {"scooter_id":31,"reason":"Проверка руля"}
        job = self.call("POST","repairs",payload,201)
        self.call("POST","repairs",payload,409)
        self.assertEqual(self.call("GET","scooters/31")["status"],"repair")
        url = f"repairs/{job['id']}/close"
        self.call("POST",url,{"cost":0,"battery":100})
        self.call("POST",url,{"cost":0,"battery":100},409)
        self.assertEqual(self.call("GET","scooters/31")["status"],"free")

    def test_report_daily(self):
        self.call("POST","reports/daily/refresh")
        rows = self.table("daily")
        self.assertEqual([r["revenue"] for r in rows],[199,0,169])
        self.assertEqual([r["delta"] for r in rows],[None,-199,169])
        self.assertEqual(rows[-1]["running"],368)

    def test_report_fleet(self):
        row = self.table("fleet")[0]
        self.assertEqual([row[k] for k in ("code","revenue","costs","margin","position")],
                         ["VR-035",368,80,288,1])

    def test_report_clients(self):
        rows = self.table("clients")
        self.assertEqual(len(rows),1)
        self.assertEqual((rows[0]["trips"],rows[0]["avg_check"]),(2,184))

    def test_report_others(self):
        self.assertEqual(self.table("extras")[0]["revenue"],90)
        self.assertEqual(self.table("repairs")[0]["avg_hours"],2)
        self.assertEqual(self.table("demand")[0]["issued"],2)
        self.assertEqual(self.table("tariffs")[0]["avg_minutes"],15)
        self.assertEqual(self.table("inactive"),[])
        self.assertEqual(self.table("late"),[])

    def test_two_connections(self):
        name = os.environ["PGDATABASE"]
        self.assertEqual(naive_example(name),2)
        t = datetime.now(timezone.utc)+timedelta(days=8)
        self.assertEqual(protected(name,t),"23P01")
        self.assertEqual(protected(name,t+timedelta(hours=1),2),"23P01")
        self.assertEqual(protected(name,t+timedelta(hours=2),rollback=True),"COMMIT")


class MigrationTest(unittest.TestCase):
    def test_upgrade_preserves_clients(self):
        with temporary_db() as name:
            migrate(name,limit=1,anchor=FIXED)
            with admin(name) as db:
                rows = db.execute("SELECT id,full_name,phone FROM clients ORDER BY id").fetchall()
                self.assertEqual(len(rows),240)
            migrate(name)
            migrate(name)
            with admin(name) as db:
                self.assertEqual(rows,db.execute("SELECT id,full_name,phone FROM clients WHERE email IS NULL ORDER BY id").fetchall())
                self.assertEqual(db.execute("SELECT count(*) FROM bookings").fetchone()[0],1694)
