import unittest,datetime
from logic import *
class LogicTest(unittest.TestCase):
 def test_brand_legacy_system_identity(self):
  old={"role":"superadmin","center_id":0,"name":"Διαχειριστής Fleetora","center_name":"Fleetora Platform","id":9}
  new=public_identity(old)
  self.assertEqual(PRODUCT_NAME,"Deliuno")
  self.assertEqual(new["name"],"Διαχειριστής Deliuno")
  self.assertEqual(new["center_name"],"Deliuno Platform")
  self.assertEqual(new["id"],9)
  self.assertEqual(old["name"],"Διαχειριστής Fleetora")
  old2={**old,"name":"Διαχειριστής Trexantiri","center_name":"Trexantiri Platform"}
  self.assertEqual(public_identity(old2),new)
  self.assertEqual(old2["name"],"Διαχειριστής Trexantiri")
  custom={**old,"name":"My admin","center_name":"Custom"}
  self.assertEqual(public_identity(custom),custom)
  tenant={**old,"role":"admin","center_id":1}
  self.assertEqual(public_identity(tenant),tenant)
 def test_hash(self):
  p="strong-password-123"
  h=password_hash(p)
  self.assertTrue(password_ok(p,h))
  self.assertFalse(password_ok("bad",h))
  self.assertNotEqual(h,password_hash(p))
 def test_coords_money(self):
  self.assertEqual(coords("41.1","24.9"),(41.1,24.9))
  self.assertEqual(coords("","",True),(None,None))
  for val in [(91,0),(0,181),("nan",2),(None,2)]:
   with self.assertRaises(ValueError):coords(*val)
  self.assertEqual(amount("12.34"),Decimal("12.34"))
  for val in ["NaN","-1","Infinity","99999999"]:
   with self.assertRaises(ValueError):amount(val)
 def test_distance(self):
  self.assertAlmostEqual(distance(41,24,41,24),0)
  self.assertTrue(110000<distance(41,24,42,24)<112000)
 def test_ranking(self):
  now=utc()
  drivers=[dict(id=1,shift_id=1,enabled=True,load=0,lat=41.001,lon=24,fix_at=now),dict(id=2,shift_id=2,enabled=True,load=2,lat=41,lon=24,fix_at=now),dict(id=3,shift_id=None,enabled=True,load=0,lat=41,lon=24,fix_at=now),dict(id=4,shift_id=4,enabled=True,load=0,lat=41,lon=24,fix_at=now-timedelta(minutes=10))]
  ranked=ranking(drivers,{"lat":41,"lon":24},2)
  self.assertEqual([x["id"] for x in ranked],[1,4])
  self.assertTrue(ranked[0]["gps_fresh"])
  self.assertIsNone(ranked[1]["km"])
 def test_datetime(self):
  self.assertTrue(fresh(utc()))
  self.assertFalse(fresh(utc()-timedelta(minutes=4)))
  self.assertFalse(fresh(utc()+timedelta(minutes=5)))
  self.assertEqual(parse_time(1700000000000),parse_time(1700000000))
  with self.assertRaises(ValueError):parse_time("2026-01-01T10:00")
 def test_transitions(self):
  self.assertEqual(NEXT["ASSIGNED"],"ACCEPTED")
  self.assertEqual(NEXT["PICKED_UP"],"DELIVERED")
  self.assertNotIn("DELIVERED",NEXT)
if __name__=="__main__":unittest.main(verbosity=2)
