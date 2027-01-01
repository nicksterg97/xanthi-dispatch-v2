"""Integration test against a disposable, freshly-created PostgreSQL 16 dispatch DB.

Set TREXANTIRI_TEST_ROOT_DSN (postgres role), DB_HOST, DB_PORT, DB_NAME=dispatch,
DB_USER=dispatch_app, DB_PASSWORD. The database/role must be provisioned first.
Never run against a live NAS. The test refuses any existing application tables.
Install test-only httpx separately.
"""
import os
import unittest
from unittest.mock import patch
from pathlib import Path
import psycopg
from fastapi.testclient import TestClient
import main

ROOT_DSN=os.environ.get("TREXANTIRI_TEST_ROOT_DSN") or os.environ.get("FLEETORA_TEST_ROOT_DSN")

@unittest.skipUnless(ROOT_DSN,"requires disposable PostgreSQL instance")
class MultiCenterIntegration(unittest.TestCase):
    def test_migration_and_isolation(self):
        with psycopg.connect(ROOT_DSN) as c:
            self.assertEqual(c.execute("SELECT current_database()").fetchone()[0],"dispatch")
            self.assertIsNone(c.execute("SELECT to_regclass('public.users')").fetchone()[0],"Refusing test: already initialized")
        old="Local-test-old-admin-952!"
        new="Local-test-real-admin-952!"
        platform_pw="Local-test-platform-952!"
        os.environ.update(INITIAL_ADMIN_USER="admin",INITIAL_ADMIN_PASSWORD=old,
            SUPER_ADMIN_USERNAME="platformadmin",SUPER_ADMIN_PASSWORD=platform_pw)
        def post(client,path,json,expected=200):
            r=client.post(path,json=json)
            self.assertEqual(r.status_code,expected,f"{path}: {r.text}")
            return r.json()
        def login(client,un,pw,changed=None):
            data=post(client,"/api/login",{"username":un,"password":pw})
            client.headers["X-CSRF-Token"]=data["csrf"]
            if changed:post(client,"/api/password",{"old_password":pw,"new_password":changed})
        def state(client):return client.get("/api/state").json()
        def store(client,name):return post(client,"/api/stores",{"name":name,"address":"Test address","lat":41,"lon":24})["id"]
        def driver(client,un):
            d=post(client,"/api/users",{"name":un,"username":un,"role":"driver"})
            return d
        def order(client,storeid):
            # Old clients may still submit these fields; the server must ignore them.
            return post(client,"/api/order",{"store_id":storeid,"destination":"Test only","payment":"CASH","cash":99,"delivery_fee":7,"ready_at":"invalid-date"})["id"]

        # Start from the existing single-center schema, verify legacy operation.
        with TestClient(main.app) as a:
            self.assertFalse(a.get("/health").json()["tenant_mode"])
            self.assertEqual(a.get("/health").json()["product"],"Trexantiri")
            login(a,"admin",old,new)
            a_store=store(a,"A store")
            a_drv=driver(a,"driver.a")
            a_order=order(a,a_store)
            self.assertEqual(len(state(a)["orders"]),1)
            self.assertTrue({"payment","cash","delivery_fee","ready_at","settled_at"}.isdisjoint(state(a)["orders"][0]))
            with main.db() as c:
                stored=main.one(c,"SELECT payment,cash,delivery_fee,ready_at FROM orders WHERE id=%s",(a_order,))
                self.assertEqual((stored["payment"],stored["cash"],stored["delivery_fee"],stored["ready_at"]),("PREPAID",0,0,None))
            self.assertEqual(a.post("/api/platform/center",json={}).status_code,403)
        # Run the migration exactly as the production DBA would.
        migration=Path(__file__).resolve().parents[1]/"migrations/001-multi-center.sql"
        with psycopg.connect(ROOT_DSN,autocommit=True) as c:
            c.execute(migration.read_text())
            c.execute(migration.with_name("002-user-email.sql").read_text())
        with TestClient(main.app) as a,TestClient(main.app) as p,TestClient(main.app) as b,TestClient(main.app) as bd:
            self.assertTrue(a.get("/health").json()["tenant_mode"])
            self.assertEqual(a.get("/health").json()["product"],"Trexantiri")
            login(a,"admin",new)
            self.assertEqual(state(a)["orders"][0]["id"],a_order)
            login(p,"platformadmin",platform_pw,"Local-test-platform-new-952!")
            self.assertEqual(p.get("/api/me").json()["name"],"Διαχειριστής Trexantiri")
            self.assertEqual(p.get("/api/me").json()["center_name"],"Trexantiri Platform")
            center={"name":"B center","slug":"b-center","map_lat":40.6,"map_lon":22.9,"map_zoom":12,"max_active_orders":3}
            result=post(p,"/api/platform/center",{**center,"admin_username":"admin.b","admin_name":"Admin B"})
            cid=result["id"]
            self.assertGreater(cid,1)
            login(b,"admin.b",result["temporary_password"],"Local-test-admin-b-new-952!")
            self.assertFalse(state(b)["orders"])
            self.assertFalse(state(b)["drivers"])
            self.assertEqual(state(b)["max_load"],3)
            b_store=store(b,"B store")
            b_drv=driver(b,"driver.b")
            b_order=order(b,b_store)
            self.assertEqual([x["id"] for x in state(a)["orders"]],[a_order])
            self.assertEqual([x["id"] for x in state(a)["drivers"]],[a_drv["id"]])
            self.assertEqual([x["id"] for x in state(b)["orders"]],[b_order])
            self.assertEqual([x["id"] for x in state(b)["stores"]],[b_store])
            self.assertEqual(b.get(f"/api/order/{a_order}/events").status_code,404)
            self.assertEqual(b.get(f"/api/suggest/{a_order}").status_code,404)
            post(b,"/api/stores",{"id":a_store,"name":"Other tenant","address":"Test"},404)
            post(b,"/api/order",{"store_id":a_store,"destination":"Test"},400)
            post(b,"/api/users/reset",{"id":a_drv["id"]},404)
            post(b,"/api/users/remove",{"id":a_drv["id"]},404)
            post(b,"/api/users/enabled",{"id":a_drv["id"],"enabled":False},404)
            post(b,"/api/users",{"id":a_drv["id"],"name":"Other tenant","role":"dispatch"},404)
            own=state(b)["user"]["id"]
            post(b,"/api/users",{"id":own,"name":"Admin B","role":"dispatch"},409)
            post(b,"/api/users/enabled",{"id":own,"enabled":False},409)
            post(b,"/api/users/remove",{"id":own},409)
            post(b,"/api/users",{"username":"bad.role","name":"Invalid","role":"superadmin"},400)
            post(b,"/api/platform/center",{**center,"id":1},403)
            reports=b.get("/api/report",params={"start":"2000-01-01","end":"2000-01-02"})
            self.assertEqual(reports.status_code,200)
            from datetime import date
            today=main.utc().astimezone(main.TZ).date().isoformat()
            self.assertEqual([o["id"] for o in b.get("/api/report",params={"start":today,"end":today}).json()["orders"]],[b_order])
            self.assertNotIn("A store",b.get("/api/report.csv",params={"start":today,"end":today}).text)
            forbidden={"payment","cash","delivery_fee","ready_at","settled_at"}
            self.assertTrue(forbidden.isdisjoint(state(b)["orders"][0]))
            self.assertNotIn("delivery_fee",state(b)["stores"][0])
            self.assertTrue(forbidden.isdisjoint(b.get("/api/report",params={"start":today,"end":today}).json()["orders"][0]))
            csv_text=b.get("/api/report.csv",params={"start":today,"end":today}).text
            self.assertEqual(csv_text.splitlines()[0].lstrip("\ufeff"),"Order,Store,Driver,Status,Created,Delivered")
            self.assertEqual({x["id"] for x in state(p)["centers"]},{1,cid})
            self.assertEqual(state(p)["orders"],[])
            login(bd,"driver.b",b_drv["temporary_password"],"Local-test-driver-b-new-952!")
            bg="/api/driver/background"
            self.assertFalse(post(bd,bg,{"shift_id":1})["active"])
            post(b,bg,{"shift_id":1},403)
            first_shift=post(bd,"/api/shift",{"active":True})["shift_id"]
            self.assertTrue(post(bd,bg,{"shift_id":first_shift})["active"])
            self.assertFalse(post(bd,bg,{"shift_id":first_shift+100000})["active"])
            post(bd,bg,{"shift_id":first_shift,"lat":41},400)
            self.assertEqual(bd.post(bg,json={"shift_id":first_shift},headers={"X-CSRF-Token":"invalid"}).status_code,403)
            post(bd,"/api/shift",{"active":False})
            self.assertFalse(post(bd,bg,{"shift_id":first_shift})["active"])
            active_shift=post(bd,"/api/shift",{"active":True})["shift_id"]
            self.assertNotEqual(first_shift,active_shift)
            self.assertFalse(post(bd,bg,{"shift_id":first_shift})["active"])
            post(b,"/api/assign",{"order_id":b_order,"driver_id":a_drv["id"]},409)
            post(b,"/api/assign",{"order_id":b_order,"driver_id":b_drv["id"]})
            post(b,"/api/users/remove",{"id":b_drv["id"]},409)
            post(b,"/api/users/enabled",{"id":b_drv["id"],"enabled":False},409)
            post(b,"/api/users",{"id":b_drv["id"],"name":"Driver B","role":"dispatch"},409)
            post(bd,"/api/users/remove",{"id":b_drv["id"]},403)
            fix={"shift_id":active_shift,"lat":40.6,"lon":22.9,"accuracy":10,"timestamp":int(main.utc().timestamp()*1000)}
            result_bg=post(bd,bg,fix)
            self.assertTrue(result_bg["stored"])
            self.assertEqual(result_bg["assigned"],[b_order])
            self.assertFalse(post(bd,bg,fix)["stored"])
            self.assertIsNone(state(a)["drivers"][0]["lat"])
            tr=post(bd,"/api/tracker",{"enable":True})["identifier"]
            self.assertEqual(bd.post("/gps",json={"id":tr,"lat":40.6,"lon":22.9}).status_code,200)
            self.assertFalse(any(d.get("lat") is not None for d in state(a)["drivers"]))
            self.assertTrue(any(d.get("lat") is not None for d in state(b)["drivers"]))
            # SQL isolation is enforced for the restricted application role even
            # if a developer forgets the center predicate on an operational query.
            with main.db() as c:
                self.assertEqual(main.one(c,"SELECT count(*) n FROM orders")["n"],0)
                main.set_scope(c,cid)
                self.assertEqual(main.one(c,"SELECT count(*) n FROM orders")["n"],1)
                self.assertFalse(main.one(c,"SELECT id FROM orders WHERE id=%s",(a_order,)))
                with self.assertRaises(psycopg.errors.ForeignKeyViolation):
                    with c.transaction():
                        c.execute("UPDATE orders SET store_id=%s WHERE id=%s",(a_store,b_order))
            post(p,"/api/platform/center",{**center,"id":cid,"active":False})
            self.assertEqual(b.get("/api/state").status_code,401)
            self.assertEqual(bd.post("/gps",json={"id":tr,"lat":40.6,"lon":22.9}).status_code,403)
            post(bd,bg,{"shift_id":active_shift},401)
            self.assertEqual(a.get("/api/state").status_code,200)
            post(p,"/api/platform/center",{**center,"id":cid,"active":True})
            login(b,"admin.b","Local-test-admin-b-new-952!")
            self.assertEqual(len(state(b)["orders"]),1)
            reset=post(p,"/api/platform/admin-reset",{"center_id":cid,"username":"admin.b"})
            self.assertEqual(b.get("/api/state").status_code,401)
            login(b,"admin.b",reset["temporary_password"],"Local-test-admin-b-reset-952!")
            self.assertEqual(b.get("/api/state").status_code,200)
            # Email address belongs to the scoped account. SMTP is mocked; no real mail.
            with patch("mailer.deliver_credentials",return_value="sent") as send:
                created=post(b,"/api/users",{"name":"Mail driver","username":"driver.mail","role":"driver","email":"mail@example.com"})
                self.assertTrue(created["email_sent"])
                self.assertIsNone(created["temporary_password"])
                recipient,un,first_pw,_=send.call_args.args
                self.assertEqual((recipient,un),("mail@example.com","driver.mail"))
                self.assertNotIn("mail@example.com",str(state(a)["users"]))
                self.assertEqual(next(x for x in state(b)["users"] if x["id"]==created["id"])["email"],recipient)
                login(bd,"driver.mail",first_pw,"Local-mail-driver-changed-952!")
                post(a,"/api/users/reset",{"id":created["id"]},404)
                self.assertEqual(send.call_count,1)
                post(b,"/api/users",{"id":created["id"],"role":"driver","name":"Mail driver","email":"new@example.com","enabled":True})
                reset=post(b,"/api/users/reset",{"id":created["id"]})
                self.assertTrue(reset["email_sent"])
                self.assertIsNone(reset["temporary_password"])
                recipient,un,second_pw,is_reset=send.call_args.args
                self.assertEqual((recipient,un,is_reset),("new@example.com","driver.mail",True))
                self.assertNotEqual(first_pw,second_pw)
                self.assertEqual(bd.get("/api/state").status_code,401)
                post(bd,"/api/login",{"username":"driver.mail","password":"Local-mail-driver-changed-952!"},401)
                login(bd,"driver.mail",second_pw,"Local-mail-driver-reset-952!")
                post(b,"/api/users",{"name":"Bad","username":"invalid.mail","role":"driver","email":"not email"},400)
                self.assertEqual(send.call_count,2)
            # Role transitions revoke sessions and require a scoped store when appropriate.
            uid=created["id"]
            edited={"id":uid,"name":"Mail driver","role":"store"}
            post(b,"/api/users",edited,400)
            post(b,"/api/users",{**edited,"store_id":a_store},400)
            post(b,"/api/users",{**edited,"store_id":b_store})
            self.assertEqual(bd.get("/api/state").status_code,401)
            login(bd,"driver.mail","Local-mail-driver-reset-952!")
            self.assertEqual(state(bd)["user"]["role"],"store")
            self.assertEqual(state(bd)["store"]["id"],b_store)
            self.assertNotIn("delivery_fee",state(bd)["store"])
            post(b,"/api/users",{**edited,"role":"dispatch"})
            self.assertEqual(bd.get("/api/state").status_code,401)
            login(bd,"driver.mail","Local-mail-driver-reset-952!")
            self.assertEqual(state(bd)["user"]["role"],"dispatch")
            post(b,"/api/users/enabled",{"id":uid,"enabled":False})
            self.assertEqual(bd.get("/api/state").status_code,401)
            post(bd,"/api/login",{"username":"driver.mail","password":"Local-mail-driver-reset-952!"},401)
            self.assertFalse(next(x for x in state(b)["users"] if x["id"]==uid)["enabled"])
            post(b,"/api/users/enabled",{"id":uid,"enabled":True})
            login(bd,"driver.mail","Local-mail-driver-reset-952!")
            post(b,"/api/users/remove",{"id":uid})
            self.assertEqual(bd.get("/api/state").status_code,401)
            self.assertNotIn(uid,[x["id"] for x in state(b)["users"]])
            post(b,"/api/users/enabled",{"id":uid,"enabled":True},404)
            post(b,"/api/users/reset",{"id":uid},404)
            post(b,"/api/users",{**edited,"role":"driver"},404)
            with main.db() as c:
                main.set_scope(c,cid)
                archived=main.one(c,"SELECT enabled,username,email FROM users WHERE id=%s",(uid,))
                self.assertFalse(archived["enabled"])
                self.assertTrue(archived["username"].startswith("~removed:"))
                self.assertEqual(archived["email"],"")
                self.assertGreater(main.one(c,"SELECT count(*) n FROM audit WHERE user_id=%s",(uid,))["n"],0)
            replacement=driver(b,"driver.mail")
            self.assertNotEqual(replacement["id"],uid)

if __name__=="__main__":
    unittest.main()
