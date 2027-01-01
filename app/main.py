import ipaddress
import os, json, time, threading, secrets, logging, tempfile, csv, io, re, math
from pathlib import Path
from datetime import datetime, date, timedelta, timezone
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.encoders import jsonable_encoder
from starlette.concurrency import run_in_threadpool
from contextlib import asynccontextmanager
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from logic import *
from mailer import email_address, smtp_config, credential_result
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pywebpush import webpush, WebPushException

BASE=Path(__file__).parent
with (BASE/"Athens.tz").open("rb") as f: TZ=ZoneInfo.from_file(f,key="Europe/Athens")
MAX_LOAD=int(os.getenv("MAX_ACTIVE_ORDERS","2"))
SECURE=os.getenv("COOKIE_SECURE","false").lower()=="true"
VAPID_EMAIL=os.getenv("VAPID_EMAIL","")
PUBLIC_URL=os.getenv("PUBLIC_URL","").rstrip("/")
TRUST_CLOUDFLARE=os.getenv("TRUST_CLOUDFLARE","false").lower()=="true"
MAPTILER_API_KEY=os.getenv("MAPTILER_API_KEY","").strip()
log=logging.getLogger("dispatch")
LIMITS={}; LOCK=threading.Lock()
def db():
    return psycopg.connect(host=os.getenv("DB_HOST","db"),port=int(os.getenv("DB_PORT","5432")),dbname=os.getenv("DB_NAME","dispatch"),user=os.getenv("DB_USER","dispatch"),password=os.environ["DB_PASSWORD"],row_factory=dict_row,connect_timeout=8)
def one(c,q,args=()):return c.execute(q,args).fetchone()
def allrows(c,q,args=()):return c.execute(q,args).fetchall()
def fail(s,msg):raise HTTPException(s,msg)
def tenant_mode(c):
    return one(c,"SELECT to_regclass('public.centers') IS NOT NULL AS enabled")["enabled"]
def set_scope(c,center_id):
    # Transaction-local, set from server-authenticated identity, never request JSON.
    c.execute("SELECT set_config('dispatch.center_id',%s,true)",(str(center_id),))
def max_load(u):return u.get("max_active_orders",MAX_LOAD)
def audit(c,uid,action,detail=""):c.execute("INSERT INTO audit(user_id,action,detail) VALUES(%s,%s,%s)",(uid,action,str(detail)[:500]))
def event(c,uid,oid,action,detail=""):c.execute("INSERT INTO order_events(user_id,order_id,action,detail) VALUES(%s,%s,%s,%s)",(uid,oid,action,str(detail)[:500]))
def settings(c,key):r=one(c,"SELECT value FROM settings WHERE key=%s",(key,));return r["value"] if r else None
def initialize():
    for k in range(60):
        try:
            with db() as c:
                c.execute("SELECT pg_advisory_xact_lock(6503087)")
                multi=tenant_mode(c)
                if os.getenv("MULTI_TENANT","false").lower() in ("true","1") and not multi:
                    raise RuntimeError("MULTI_TENANT enabled but database migration is missing; see DEPLOY-MULTITENANT-EMAIL.md.")
                if multi:
                    if not one(c,"SELECT 1 FROM information_schema.columns WHERE table_schema='public' AND table_name='users' AND column_name='email'"):
                        raise RuntimeError(f"Run migrations/002-user-email.sql as postgres before updating multi-tenant {PRODUCT_NAME}.")
                    set_scope(c,0)
                    if not one(c,"SELECT id FROM users WHERE role='superadmin' LIMIT 1"):
                        pw=validate_password(os.environ.get("SUPER_ADMIN_PASSWORD"))
                        c.execute("INSERT INTO users(username,name,role,password_hash,must_change) VALUES(%s,%s,'superadmin',%s,true)",(username(os.getenv("SUPER_ADMIN_USERNAME","platformadmin")),f"Διαχειριστής {PRODUCT_NAME}",password_hash(pw)))
                else:
                    c.execute((BASE/"schema.sql").read_text())
                    c.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS email text NOT NULL DEFAULT ''")
                    if not one(c,"SELECT id FROM users WHERE role='admin' LIMIT 1"):
                        pw=validate_password(os.environ["INITIAL_ADMIN_PASSWORD"])
                        c.execute("INSERT INTO users(username,name,role,password_hash,must_change) VALUES(%s,%s,'admin',%s,true)",(username(os.getenv("INITIAL_ADMIN_USER","admin")),"Διαχειριστής",password_hash(pw)))
                if not settings(c,"vapid_private"):
                    key=ec.generate_private_key(ec.SECP256R1())
                    priv=key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()).decode()
                    pub=base64.urlsafe_b64encode(key.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)).decode().rstrip("=")
                    c.execute("INSERT INTO settings(key,value) VALUES ('vapid_private',%s),('vapid_public',%s)",(priv,pub))
                if not multi:c.execute("DELETE FROM sessions WHERE expires_at < now()")
            return
        except (psycopg.OperationalError,psycopg.InterfaceError):
            if k==59:raise
            time.sleep(2)
@asynccontextmanager
async def lifespan(app):
    await run_in_threadpool(initialize)
    yield
app=FastAPI(title=PRODUCT_NAME,docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
@app.middleware("http")
async def headers(req,call_next):
    resp=await call_next(req)
    resp.headers["Cache-Control"]="no-store" if req.url.path.startswith("/api") or req.url.path in ("/","/gps") else "no-cache"
    resp.headers["X-Content-Type-Options"]="nosniff"
    # Keep cross-origin referrers at origin granularity for the map document.
    # OSM policy requires an accurate Referer; never send document paths,
    # customer data, or session tokens to tile providers.
    resp.headers["Referrer-Policy"]="strict-origin-when-cross-origin" if req.url.path=="/" else "no-referrer"
    resp.headers["X-Frame-Options"]="DENY"
    resp.headers["Permissions-Policy"]="geolocation=(self)"
    resp.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://tiles.openfreemap.org https://api.maptiler.com; connect-src 'self' https://tiles.openfreemap.org https://api.maptiler.com; worker-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'self'; object-src 'none'"
    return resp
@app.exception_handler(psycopg.errors.InsufficientPrivilege)
async def scope_error(req,e):return JSONResponse({"detail":"Δεν επιτρέπεται η πρόσβαση σε αυτά τα δεδομένα."},403)
@app.exception_handler(ValueError)
async def value_error(req,e):return JSONResponse({"detail":str(e)},400)
@app.exception_handler(psycopg.errors.UniqueViolation)
async def conflict(req,e):return JSONResponse({"detail":"Υπάρχει ήδη εγγραφή με αυτά τα στοιχεία."},409)
@app.exception_handler(psycopg.errors.ForeignKeyViolation)
async def fk(req,e):return JSONResponse({"detail":"Η συσχετιζόμενη εγγραφή δεν βρέθηκε."},400)
@app.exception_handler(psycopg.errors.DeadlockDetected)
async def deadlock(req,e):return JSONResponse({"detail":"Ταυτόχρονη αλλαγή. Δοκιμάστε ξανά."},409)
def checked(c,req,roles=None,mutate=False,allow_change=False):
    sid=req.cookies.get("sid","")
    if len(sid)<30 or len(sid)>120:fail(401,"Συνδεθείτε.")
    if tenant_mode(c):
        u=one(c,"SELECT * FROM public.dispatch_auth_session(%s)",(digest(sid),))
        if u:set_scope(c,u["center_id"])
    else:
        u=one(c,"""SELECT u.id,u.username,u.name,u.role,u.store_id,u.phone,u.must_change,u.enabled,u.session_version,s.csrf
          FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=%s AND s.expires_at>now() AND s.version=u.session_version AND u.enabled""",(digest(sid),))
    if not u:fail(401,"Η σύνδεση έληξε.")
    if roles and u["role"] not in roles:fail(403,"Δεν έχετε πρόσβαση.")
    if u["must_change"] and not allow_change:fail(428,"Αλλάξτε τον προσωρινό κωδικό.")
    if mutate and not hmac.compare_digest(str(req.headers.get("X-CSRF-Token","")),u["csrf"]):fail(403,"Μη έγκυρο αίτημα ασφαλείας.")
    return public_identity(u)
def throttle(key,maximum,seconds):
    with LOCK:
        n=time.monotonic()
        if len(LIMITS)>20000:
            for k,v in list(LIMITS.items()):
                if v[1]<n:LIMITS.pop(k,None)
        count,end=LIMITS.get(key,(0,n+seconds))
        if end<n:count,end=0,n+seconds
        if count>=maximum:fail(429,"Πολλές προσπάθειες. Προσπαθήστε αργότερα.")
        LIMITS[key]=(count+1,end)
@app.get("/health")
def health():
    with db() as c:multi=tenant_mode(c)
    return {"ok":True,"database":"PostgreSQL","product":PRODUCT_NAME,"tenant_mode":multi}
@app.get("/")
def index():return FileResponse(BASE/"static/index.html")
@app.get("/sw.js")
def sw():return FileResponse(BASE/"static/sw.js",media_type="application/javascript",headers={"Service-Worker-Allowed":"/"})
@app.get("/manifest.webmanifest")
def manifest():return FileResponse(BASE/"static/manifest.webmanifest",media_type="application/manifest+json")
@app.post("/api/login")
def login(req:Request,b:dict):
    ip=req.client.host if req.client else "unknown"
    if TRUST_CLOUDFLARE:
        try:ip=str(ipaddress.ip_address(req.headers.get("CF-Connecting-IP","")))
        except ValueError:pass
    un=username(b.get("username",""));pw=b.get("password","")
    throttle("login:"+ip,80,900);throttle("user:"+un,12,900)
    with db() as c:
        multi=tenant_mode(c)
        u=one(c,"SELECT * FROM public.dispatch_auth_login(%s)" if multi else "SELECT * FROM users WHERE username=%s AND enabled",(un,))
        if not u or not password_ok(pw,u["password_hash"]):fail(401,"Λανθασμένα στοιχεία σύνδεσης.")
        if multi:set_scope(c,u["center_id"])
        sid=token();csrf=token()
        c.execute("DELETE FROM sessions WHERE expires_at < now()")
        c.execute("INSERT INTO sessions(token_hash,user_id,csrf,version,expires_at) VALUES(%s,%s,%s,%s,now()+interval '12 hours')",(digest(sid),u["id"],csrf,u["session_version"]))
        audit(c,u["id"],"LOGIN")
    out=JSONResponse({"ok":True,"csrf":csrf,"must_change":u["must_change"],"role":u["role"]})
    out.set_cookie("sid",sid,max_age=43200,httponly=True,secure=SECURE,samesite="strict",path="/")
    return out
@app.get("/api/me")
def me(req:Request):
    with db() as c:u=checked(c,req,allow_change=True)
    return u
@app.post("/api/logout")
def logout(req:Request):
    with db() as c:
        checked(c,req,mutate=True,allow_change=True)
        c.execute("DELETE FROM sessions WHERE token_hash=%s",(digest(req.cookies["sid"]),))
    r=JSONResponse({"ok":True});r.delete_cookie("sid",path="/");return r
@app.post("/api/password")
def change_password(req:Request,b:dict):
    p=validate_password(b.get("new_password"))
    with db() as c:
        u=checked(c,req,mutate=True,allow_change=True)
        old=one(c,"SELECT * FROM users WHERE id=%s FOR UPDATE",(u["id"],))
        if not password_ok(b.get("old_password",""),old["password_hash"]):fail(403,"Λανθασμένος προηγούμενος κωδικός.")
        ver=old["session_version"]+1
        c.execute("UPDATE users SET password_hash=%s,must_change=false,session_version=%s WHERE id=%s",(password_hash(p),ver,u["id"]))
        c.execute("DELETE FROM sessions WHERE user_id=%s AND token_hash<>%s",(u["id"],digest(req.cookies["sid"])))
        c.execute("UPDATE sessions SET version=%s WHERE token_hash=%s",(ver,digest(req.cookies["sid"])))
        audit(c,u["id"],"PASSWORD_CHANGED")
    return {"ok":True}
def drivers(c):
    return allrows(c,"""SELECT u.id,u.name,u.username,u.enabled,u.phone,s.id shift_id,s.started_at,s.distance_m,
      p.lat,p.lon,p.accuracy,p.source,p.fix_at,p.received_at,
      (SELECT count(*) FROM orders o WHERE o.driver_id=u.id AND o.status=ANY(%s))::int AS load,
      (SELECT count(*) FROM orders o WHERE o.driver_id=u.id AND o.delivered_at >= (date_trunc('day',now() AT TIME ZONE 'Europe/Athens') AT TIME ZONE 'Europe/Athens'))::int AS deliveries
      FROM users u LEFT JOIN shifts s ON s.driver_id=u.id AND s.ended_at IS NULL
      LEFT JOIN last_positions p ON p.driver_id=u.id AND p.shift_id=s.id WHERE u.role='driver' AND left(u.username,9)<>'~removed:' ORDER BY u.name""",(list(ACTIVE),))
ORDER_FIELDS="o.id,o.store_id,o.driver_id,o.created_by,o.destination,o.customer_phone,o.notes,o.drop_lat,o.drop_lon,o.status,o.created_at,o.updated_at,o.assigned_at,o.accepted_at,o.picked_up_at,o.delivered_at,o.cancelled_reason"
STORE_FIELDS="id,name,address,phone,lat,lon,active,created_at"
def orders(c,u,start=None,end=None):
    q=f"""SELECT {ORDER_FIELDS},s.name store_name,s.address store_address,s.lat store_lat,s.lon store_lon,d.name driver_name
      FROM orders o JOIN stores s ON s.id=o.store_id LEFT JOIN users d ON d.id=o.driver_id WHERE true"""
    vals=[]
    if u["role"]=="driver":q+=" AND o.driver_id=%s";vals.append(u["id"])
    if u["role"]=="store":q+=" AND o.store_id=%s";vals.append(u["store_id"])
    if start and end:q+=" AND o.created_at >= %s AND o.created_at < %s";vals.extend([start,end])
    else:q+=" AND (o.status<>ALL(%s) OR o.created_at >= now()-interval '14 days')";vals.append(list(TERMINAL))
    rows=allrows(c,q+" ORDER BY o.id DESC LIMIT 2000",vals)
    if u["role"]=="driver":
        for row in rows:
            if row["status"] in TERMINAL:
                row.update(customer_phone="",destination="Ολοκληρωμένη παραγγελία",notes="",drop_lat=None,drop_lon=None)
    return rows
@app.get("/api/state")
def state(req:Request):
    with db() as c:
        u=checked(c,req)
        if u["role"]=="superadmin":
            return {"user":u,"orders":[],"centers":platform_centers(c),"email_configured":bool(smtp_config())}
        o=orders(c,u)
        d={"user":u,"orders":o,"max_load":max_load(u),"gps_stale_seconds":180}
        if u["role"] in ("admin","dispatch"):
            ds=drivers(c)
            for x in ds:x["gps_fresh"]=bool(x["fix_at"] and fresh(x["fix_at"]))
            d["drivers"]=ds;d["stores"]=allrows(c,f"SELECT {STORE_FIELDS} FROM stores ORDER BY name")
            # MapTiler browser-origin key, not a private server credential.
            d["map_config"]={"provider":"maptiler","key":MAPTILER_API_KEY} if MAPTILER_API_KEY else {"provider":"openfreemap"}
            d["audit"]=allrows(c,"SELECT a.action,a.detail,a.at,u.name FROM audit a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 50") if u["role"]=="admin" else []
            if u["role"]=="admin":
                d["users"]=allrows(c,"SELECT id,username,name,role,enabled,phone,email,store_id,must_change FROM users WHERE left(username,9)<>'~removed:' ORDER BY name")
                d["email_configured"]=bool(smtp_config())
        elif u["role"]=="driver":
            x=one(c,"""SELECT u.id,u.name,s.id shift_id,s.started_at,s.distance_m,p.lat,p.lon,p.source,p.fix_at,
                 (u.tracker_hash IS NOT NULL) tracker_configured FROM users u LEFT JOIN shifts s ON s.driver_id=u.id AND s.ended_at IS NULL LEFT JOIN last_positions p ON p.driver_id=u.id AND p.shift_id=s.id WHERE u.id=%s""",(u["id"],))
            d["driver"]=x;d["push_public"]=settings(c,"vapid_public");d["push_enabled"]=bool(VAPID_EMAIL);d["public_url"]=PUBLIC_URL
        else:d["store"]=one(c,f"SELECT {STORE_FIELDS} FROM stores WHERE id=%s",(u["store_id"],))
        return d
@app.post("/api/stores")
def store_save(req:Request,b:dict):
    with db() as c:
        u=checked(c,req,{"admin","dispatch"},True)
        a,lon=coords(b.get("lat"),b.get("lon"),True)
        values=(text(b.get("name"),100,True),text(b.get("address"),250,True),text(b.get("phone"),40),a,lon,bool(b.get("active",True)))
        if b.get("id"):
            r=one(c,"UPDATE stores SET name=%s,address=%s,phone=%s,lat=%s,lon=%s,active=%s WHERE id=%s RETURNING id",(*values,int(b["id"])))
            if not r:fail(404,"Το κατάστημα δεν βρέθηκε.")
        else:r=one(c,"INSERT INTO stores(name,address,phone,lat,lon,active) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id",values)
        audit(c,u["id"],"STORE_SAVED",r["id"])
        return r
# User lifecycle changes are serialized so two administrators cannot disable
# or demote each other at the same time. Row locks also coordinate with shifts.
def managed_user(c,uid):
    try:uid=int(uid)
    except (ValueError,TypeError):fail(400,"Μη έγκυρος χρήστης.")
    old=one(c,"SELECT * FROM users WHERE id=%s AND role<>'superadmin' AND left(username,9)<>'~removed:' FOR UPDATE",(uid,))
    if not old:fail(404,"Ο χρήστης δεν βρέθηκε.")
    return old

def management_admin(c,req):
    u=checked(c,req,{"admin"},True)
    c.execute("SELECT pg_advisory_xact_lock(6503088)")
    return checked(c,req,{"admin"},True)

def protect_user_change(c,u,old,role,enabled,remove=False):
    if old["id"]==u["id"] and (remove or not enabled or role!=old["role"]):
        fail(409,"Δεν μπορείτε να αφαιρέσετε, να απενεργοποιήσετε ή να αλλάξετε τον δικό σας ρόλο.")
    if old["role"]=="admin" and old["enabled"] and (remove or not enabled or role!="admin"):
        if one(c,"SELECT count(*) n FROM users WHERE role='admin' AND enabled")["n"]<=1:
            fail(409,"Πρέπει να παραμείνει τουλάχιστον ένας ενεργός διαχειριστής.")
    if remove or not enabled or role!=old["role"]:
        if one(c,"SELECT id FROM shifts WHERE driver_id=%s AND ended_at IS NULL",(old["id"],)) or one(c,"SELECT id FROM orders WHERE driver_id=%s AND status=ANY(%s)",(old["id"],list(ACTIVE))):
            fail(409,"Λήξτε πρώτα τη βάρδια και ολοκληρώστε τις εκκρεμότητες.")

def revoke_user_access(c,uid):
    c.execute("UPDATE users SET session_version=session_version+1,tracker_hash=NULL WHERE id=%s",(uid,))
    c.execute("DELETE FROM sessions WHERE user_id=%s",(uid,))
    c.execute("DELETE FROM push_subscriptions WHERE user_id=%s",(uid,))
    c.execute("DELETE FROM last_positions WHERE driver_id=%s",(uid,))

def user_store(c,role,value):
    if role!="store":return None
    try:st=int(value)
    except (ValueError,TypeError):fail(400,"Επιλέξτε συνδεδεμένο κατάστημα.")
    if not one(c,"SELECT id FROM stores WHERE id=%s",(st,)):fail(400,"Το κατάστημα δεν βρέθηκε.")
    return st

def user_enabled(value):
    if not isinstance(value,bool):fail(400,"Μη έγκυρη κατάσταση χρήστη.")
    return value

@app.post("/api/users")
def user_save(req:Request,b:dict):
    with db() as c:
        u=management_admin(c,req);r=b.get("role")
        if r not in ROLES:fail(400,"Μη έγκυρος ρόλος.")
        st=user_store(c,r,b.get("store_id"))
        name=text(b.get("name"),100,True);phone=text(b.get("phone"),40)
        if b.get("id"):
            old=managed_user(c,b["id"])
            enabled=user_enabled(b.get("enabled",old["enabled"]))
            protect_user_change(c,u,old,r,enabled)
            email=email_address(b.get("email",old["email"]))
            c.execute("UPDATE users SET name=%s,phone=%s,email=%s,role=%s,store_id=%s,enabled=%s WHERE id=%s",(name,phone,email,r,st,enabled,old["id"]))
            if (r,st,enabled)!=(old["role"],old["store_id"],old["enabled"]):
                revoke_user_access(c,old["id"])
            uid=old["id"];temp=None;un=old["username"]
        else:
            temp=validate_password(b.get("password") or ("Xd-"+secrets.token_urlsafe(15)))
            email=email_address(b.get("email"));un=username(b.get("username"))
            uid=one(c,"INSERT INTO users(username,name,role,store_id,phone,email,password_hash,must_change) VALUES(%s,%s,%s,%s,%s,%s,%s,true) RETURNING id",(un,name,r,st,phone,email,password_hash(temp)))["id"]
        audit(c,u["id"],"USER_SAVED",uid)
    return {"id":uid,**(credential_result(email,un,temp) if temp else {"temporary_password":None})}

@app.post("/api/users/enabled")
def set_user_enabled(req:Request,b:dict):
    with db() as c:
        u=management_admin(c,req);old=managed_user(c,b.get("id"))
        enabled=user_enabled(b.get("enabled"))
        protect_user_change(c,u,old,old["role"],enabled)
        if enabled!=old["enabled"]:
            c.execute("UPDATE users SET enabled=%s WHERE id=%s",(enabled,old["id"]))
            revoke_user_access(c,old["id"])
            audit(c,u["id"],"USER_ENABLED" if enabled else "USER_DISABLED",old["id"])
    return {"ok":True}

@app.post("/api/users/remove")
def remove_user(req:Request,b:dict):
    with db() as c:
        u=management_admin(c,req);old=managed_user(c,b.get("id"))
        protect_user_change(c,u,old,old["role"],False,remove=True)
        # A reserved, non-login username preserves foreign keys for past orders,
        # shifts and audit records, while freeing the old username for reuse.
        c.execute("UPDATE users SET username=%s,enabled=false,email='',phone='',password_hash=%s,must_change=true WHERE id=%s",
                  (f"~removed:{old['id']}",password_hash(secrets.token_urlsafe(32)),old["id"]))
        revoke_user_access(c,old["id"])
        audit(c,u["id"],"USER_REMOVED",old["id"])
    return {"ok":True}

@app.post("/api/users/reset")
def reset_password(req:Request,b:dict):
    with db() as c:
        u=management_admin(c,req);uid=managed_user(c,b.get("id"))["id"]
        if uid==u["id"]:fail(400,"Χρησιμοποιήστε την αλλαγή δικού σας κωδικού.")
        temp="Xd-"+secrets.token_urlsafe(15)
        result=one(c,"UPDATE users SET password_hash=%s,must_change=true,session_version=session_version+1,tracker_hash=NULL WHERE id=%s RETURNING username,email",(password_hash(temp),uid))
        if not result:fail(404,"Ο χρήστης δεν βρέθηκε.")
        c.execute("DELETE FROM sessions WHERE user_id=%s",(uid,));c.execute("DELETE FROM push_subscriptions WHERE user_id=%s",(uid,))
        audit(c,u["id"],"PASSWORD_RESET",uid)
        return {"id":uid,**credential_result(result["email"],result["username"],temp,reset=True)}
@app.post("/api/order")
def new_order(req:Request,b:dict):
    with db() as c:
        u=checked(c,req,{"admin","dispatch","store"},True)
        sid=u["store_id"] if u["role"]=="store" else int(b["store_id"])
        s=one(c,"SELECT * FROM stores WHERE id=%s AND active",(sid,))
        if not s:fail(400,"Μη ενεργό κατάστημα.")
        lat,lon=coords(b.get("drop_lat"),b.get("drop_lon"),True)
        row=one(c,"""INSERT INTO orders(store_id,created_by,destination,customer_phone,notes,drop_lat,drop_lon)
        VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id""",(sid,u["id"],text(b.get("destination"),250,True),text(b.get("customer_phone"),40),text(b.get("notes"),500),lat,lon))
        event(c,u["id"],row["id"],"NEW");return row
@app.get("/api/suggest/{oid}")
def suggest(req:Request,oid:int):
    with db() as c:
        u=checked(c,req,{"admin","dispatch"})
        o=one(c,"SELECT s.lat,s.lon FROM orders o JOIN stores s ON s.id=o.store_id WHERE o.id=%s",(oid,))
        if not o:fail(404,"Δεν βρέθηκε.")
        ranked=ranking(drivers(c),o,max_load(u))
        if o["lat"] is not None and one(c,"SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname='postgis') available")["available"]:
            for d in ranked:
                if d["km"] is not None:
                    d["km"]=one(c,"SELECT round((ST_Distance(ST_SetSRID(ST_MakePoint(%s,%s),4326)::geography,ST_SetSRID(ST_MakePoint(%s,%s),4326)::geography)/1000)::numeric,2)::float8 km",(d["lon"],d["lat"],o["lon"],o["lat"]))["km"]
                    d["score"]=d["km"]+d["load"]*2
            ranked.sort(key=lambda d:(d["score"],d["id"]))
        return ranked
def valid_endpoint(e):
    try:
        p=urlparse(e);h=p.hostname or ""
        return p.scheme=="https" and not p.username and not p.password and p.port in (None,443) and (h=="fcm.googleapis.com" or h=="web.push.apple.com" or h.endswith(".push.apple.com") or h=="updates.push.services.mozilla.com" or h.endswith(".push.services.mozilla.com") or h.endswith(".notify.windows.com"))
    except ValueError:return False
def notify_driver(uid,oid,center_id=None):
    if not VAPID_EMAIL:return
    try:
        with db() as c:
            if tenant_mode(c):
                if center_id is None:return
                set_scope(c,center_id)
                if not one(c,"SELECT id FROM centers WHERE id=%s AND active",(center_id,)):return
            subs=allrows(c,"SELECT * FROM push_subscriptions WHERE user_id=%s",(uid,));pem=settings(c,"vapid_private")
        with tempfile.NamedTemporaryFile(mode="w",suffix=".pem") as f:
            f.write(pem);f.flush()
            for s in subs:
                if not valid_endpoint(s["endpoint"]):continue
                try:webpush(subscription_info=s["subscription"],data=json.dumps({"title":"Νέα ανάθεση","body":f"Παραγγελία #{oid} — ανοίξτε την εφαρμογή όταν είστε σταματημένοι.","order_id":oid},ensure_ascii=False),vapid_private_key=f.name,vapid_claims={"sub":"mailto:"+VAPID_EMAIL},ttl=120,timeout=8)
                except WebPushException as e:
                    if e.response is not None and e.response.status_code in (404,410):
                        with db() as c:
                            if tenant_mode(c):
                                if center_id is None:continue
                                set_scope(c,center_id)
                            c.execute("DELETE FROM push_subscriptions WHERE id=%s",(s["id"],))
                    else:log.warning("Push delivery failed for driver id=%s",uid)
                except Exception:log.warning("Push delivery failed for driver id=%s",uid)
    except Exception:log.warning("Push unavailable for driver id=%s",uid)
@app.post("/api/assign")
def assign(req:Request,b:dict,tasks:BackgroundTasks):
    with db() as c:
        u=checked(c,req,{"admin","dispatch"},True);oid=int(b["order_id"])
        o=one(c,"SELECT * FROM orders WHERE id=%s FOR UPDATE",(oid,))
        if not o or o["status"] not in ("NEW","ASSIGNED","ACCEPTED","AT_STORE"):fail(409,"Η παραγγελία δεν μπορεί να ανατεθεί ξανά.")
        did=int(b["driver_id"]) if b.get("driver_id") else None
        if not did:
            st=one(c,"SELECT lat,lon FROM stores WHERE id=%s",(o["store_id"],))
            choices=ranking(drivers(c),st,max_load(u))
            choices=[x for x in choices if x["km"] is not None and x["gps_fresh"]]
            if not choices:fail(409,"Δεν υπάρχει διαθέσιμος διανομέας με πρόσφατο GPS και γεωγραφική θέση καταστήματος. Επιλέξτε χειροκίνητα.")
            did=choices[0]["id"]
        drv=one(c,"SELECT id,enabled,role FROM users WHERE id=%s FOR UPDATE",(did,))
        if not drv or not drv["enabled"] or drv["role"]!="driver" or not one(c,"SELECT id FROM shifts WHERE driver_id=%s AND ended_at IS NULL",(did,)):fail(409,"Ο διανομέας δεν βρίσκεται σε ενεργή βάρδια.")
        n=one(c,"SELECT count(*) n FROM orders WHERE driver_id=%s AND status=ANY(%s) AND id<>%s",(did,list(ACTIVE),oid))["n"]
        if n>=max_load(u):fail(409,"Ο διανομέας έχει μέγιστο φόρτο.")
        c.execute("UPDATE orders SET status='ASSIGNED',driver_id=%s,assigned_at=now(),accepted_at=NULL,picked_up_at=NULL,updated_at=now() WHERE id=%s",(did,oid))
        event(c,u["id"],oid,"ASSIGNED",f"driver:{did}; previous:{o['driver_id']}")
    tasks.add_task(notify_driver,did,oid,u.get("center_id"))
    return {"ok":True,"driver_id":did}
@app.post("/api/status")
def status(req:Request,b:dict):
    with db() as c:
        u=checked(c,req,{"driver"},True);oid=int(b["order_id"]);target=b.get("status")
        o=one(c,"SELECT * FROM orders WHERE id=%s AND driver_id=%s FOR UPDATE",(oid,u["id"]))
        if not o:fail(404,"Δεν βρέθηκε.")
        if target=="NEW" and o["status"]=="ASSIGNED":
            c.execute("UPDATE orders SET status='NEW',driver_id=NULL,assigned_at=NULL,updated_at=now() WHERE id=%s",(oid,));event(c,u["id"],oid,"DECLINED");return {"ok":True}
        if NEXT.get(o["status"])!=target:fail(409,"Μη έγκυρη μετάβαση.")
        if not one(c,"SELECT id FROM shifts WHERE driver_id=%s AND ended_at IS NULL",(u["id"],)):fail(409,"Η βάρδια δεν είναι ενεργή.")
        c.execute("""UPDATE orders SET status=%s,updated_at=now(),
        accepted_at=CASE WHEN %s='ACCEPTED' THEN now() ELSE accepted_at END,
        picked_up_at=CASE WHEN %s='PICKED_UP' THEN now() ELSE picked_up_at END,
        delivered_at=CASE WHEN %s='DELIVERED' THEN now() ELSE delivered_at END WHERE id=%s""",(target,target,target,target,oid))
        event(c,u["id"],oid,target)
    return {"ok":True}
@app.post("/api/cancel")
def cancel(req:Request,b:dict):
    with db() as c:
        u=checked(c,req,{"admin","dispatch","store"},True);oid=int(b["order_id"])
        o=one(c,"SELECT * FROM orders WHERE id=%s FOR UPDATE",(oid,))
        if not o or (u["role"]=="store" and o["store_id"]!=u["store_id"]):fail(404,"Δεν βρέθηκε.")
        if o["status"] in TERMINAL or o["status"]=="PICKED_UP" or (u["role"]=="store" and o["status"]!="NEW"):fail(409,"Δεν επιτρέπεται αυτόματη ακύρωση σε αυτή την κατάσταση. Επικοινωνήστε με το κέντρο.")
        reason=text(b.get("reason"),200,True)
        c.execute("UPDATE orders SET status='CANCELLED',cancelled_reason=%s,updated_at=now() WHERE id=%s",(reason,oid));event(c,u["id"],oid,"CANCELLED",reason)
    return {"ok":True}
@app.post("/api/shift")
def shift(req:Request,b:dict):
    with db() as c:
        u=checked(c,req,{"driver"},True)
        one(c,"SELECT id FROM users WHERE id=%s FOR UPDATE",(u["id"],))
        u=checked(c,req,{"driver"},True)
        s=one(c,"SELECT id FROM shifts WHERE driver_id=%s AND ended_at IS NULL",(u["id"],))
        if b.get("active"):
            if not s:
                s=one(c,"INSERT INTO shifts(driver_id) VALUES(%s) RETURNING id",(u["id"],));audit(c,u["id"],"SHIFT_START")
        elif s:
            if one(c,"SELECT id FROM orders WHERE driver_id=%s AND status=ANY(%s)",(u["id"],list(ACTIVE))):fail(409,"Ολοκληρώστε πρώτα τις ενεργές παραγγελίες.")
            c.execute("UPDATE shifts SET ended_at=now() WHERE id=%s",(s["id"],));c.execute("DELETE FROM last_positions WHERE driver_id=%s",(u["id"],));audit(c,u["id"],"SHIFT_END")
            s=None
    return {"ok":True,"shift_id":s["id"] if s else None}
@app.post("/api/shift/end")
def close_shift(req:Request,b:dict):
    with db() as c:
        u=checked(c,req,{"admin","dispatch"},True);did=int(b["driver_id"]);reason=text(b.get("reason"),200,True)
        d=one(c,"SELECT id FROM users WHERE id=%s AND role='driver' FOR UPDATE",(did,))
        if not d:fail(404,"Δεν βρέθηκε διανομέας.")
        if one(c,"SELECT id FROM orders WHERE driver_id=%s AND status=ANY(%s)",(did,list(ACTIVE))):fail(409,"Υπάρχουν ενεργές παραγγελίες.")
        c.execute("UPDATE shifts SET ended_at=now() WHERE driver_id=%s AND ended_at IS NULL",(did,))
        c.execute("DELETE FROM last_positions WHERE driver_id=%s",(did,));audit(c,u["id"],"SHIFT_END_OVERRIDE",f"{did}: {reason}")
    return {"ok":True}
@app.post("/api/resolve")
def resolve(req:Request,b:dict):
    with db() as c:
        u=checked(c,req,{"admin","dispatch"},True);oid=int(b["order_id"]);target=b.get("status")
        reason=text(b.get("reason"),300,True)
        o=one(c,"SELECT status FROM orders WHERE id=%s FOR UPDATE",(oid,))
        if not o or o["status"]!="PICKED_UP" or target not in ("DELIVERED","CANCELLED"):fail(409,"Διαθέσιμο μόνο για εκκρεμή παραλαβή.")
        c.execute("UPDATE orders SET status=%s,updated_at=now(),delivered_at=CASE WHEN %s='DELIVERED' THEN now() END,cancelled_reason=CASE WHEN %s='CANCELLED' THEN %s END WHERE id=%s",(target,target,target,reason,oid))
        event(c,u["id"],oid,"MANUAL_"+target,reason)
    return {"ok":True}
@app.post("/api/tracker")
def tracker(req:Request,b:dict):
    with db() as c:
        u=checked(c,req,{"driver"},True);secret=secrets.token_hex(24) if b.get("enable",True) else None
        c.execute("UPDATE users SET tracker_hash=%s WHERE id=%s",(digest(secret) if secret else None,u["id"]));audit(c,u["id"],"TRACKER_ROTATED" if secret else "TRACKER_REVOKED")
        return {"identifier":secret,"server_url":PUBLIC_URL+"/gps" if PUBLIC_URL else None}
def save_position(c,uid,lat,lon,accuracy,fix,source):
    a,b=coords(lat,lon)
    acc=float(accuracy) if accuracy not in (None,"") else None
    if acc is not None and (not math.isfinite(acc) or not 0<=acc<=10000):fail(400,"Μη έγκυρη ακρίβεια GPS.")
    if not fresh(fix):return False
    s=one(c,"SELECT id,started_at FROM shifts WHERE driver_id=%s AND ended_at IS NULL FOR UPDATE",(uid,))
    if not s or fix<s["started_at"]-timedelta(seconds=30):return False
    p=one(c,"SELECT * FROM last_positions WHERE driver_id=%s FOR UPDATE",(uid,))
    if p and p["fix_at"]>=fix:return False
    # Retain only the most recent fix, not a path; aggregate plausible distance.
    if p and p["shift_id"]==s["id"]:
        elapsed=(fix-p["fix_at"]).total_seconds();meters=distance(p["lat"],p["lon"],a,b)
        if 2<=elapsed<=180 and 8<=meters<=elapsed*40 and (acc is None or acc<75) and (p["accuracy"] is None or p["accuracy"]<75):
            c.execute("UPDATE shifts SET distance_m=distance_m+%s WHERE id=%s",(meters,s["id"]))
    c.execute("""INSERT INTO last_positions(driver_id,shift_id,lat,lon,accuracy,source,fix_at) VALUES(%s,%s,%s,%s,%s,%s,%s)
    ON CONFLICT(driver_id) DO UPDATE SET shift_id=excluded.shift_id,lat=excluded.lat,lon=excluded.lon,accuracy=excluded.accuracy,source=excluded.source,fix_at=excluded.fix_at,received_at=now()""",(uid,s["id"],a,b,acc,source,fix))
    return True
@app.post("/api/gps")
def browser_gps(req:Request,b:dict):
    with db() as c:
        u=checked(c,req,{"driver"},True);throttle("gps:"+str(u["id"]),90,60)
        return {"stored":save_position(c,u["id"],b.get("lat"),b.get("lon"),b.get("accuracy"),parse_time(b.get("timestamp")),"BROWSER")}
@app.post("/api/driver/background")
def driver_background(req:Request,b:dict):
    """Authenticated Android foreground service; no tracker secret or schema change.

    Bind to the exact active shift. Poll without coordinates for new assignments.
    Only the existing authenticated-web GPS source code is used for compatibility.
    """
    with db() as c:
        u=checked(c,req,{"driver"},True);throttle("driver-bg:"+str(u["id"]),90,60)
        shift_id=b.get("shift_id")
        if type(shift_id) is not int or shift_id<=0:fail(400,"Μη έγκυρη βάρδια.")
        shift=one(c,"SELECT id FROM shifts WHERE driver_id=%s AND ended_at IS NULL FOR UPDATE",(u["id"],))
        if not shift or shift["id"]!=shift_id:return {"active":False,"stored":False,"assigned":[]}
        stored=False
        if any(k in b for k in ("lat","lon","accuracy","timestamp")):
            if not all(b.get(k) is not None for k in ("lat","lon","accuracy","timestamp")):fail(400,"Ελλιπές στίγμα GPS.")
            stamp=b["timestamp"]
            if type(stamp) not in (int,float) or not math.isfinite(stamp) or not 1e12<=stamp<=4e12:fail(400,"Μη έγκυρη ώρα GPS.")
            stored=save_position(c,u["id"],b["lat"],b["lon"],b["accuracy"],parse_time(stamp),"BROWSER")
        assigned=allrows(c,"SELECT id FROM orders WHERE driver_id=%s AND status='ASSIGNED' ORDER BY id",(u["id"],))
        return {"active":True,"stored":stored,"assigned":[x["id"] for x in assigned]}
def native_gps(payload):
    loc=payload.get("location")
    data=loc.get("coords",{}) if isinstance(loc,dict) else {}
    if isinstance(loc,dict):payload={**payload,**loc,**data}
    ident=str(payload.get("id") or payload.get("deviceid") or payload.get("deviceId") or payload.get("device_id") or "")
    if not re.fullmatch(r"[a-f0-9]{48}",ident):fail(403,"Invalid tracker")
    throttle("track:"+digest(ident),120,60)
    with db() as c:
        multi=tenant_mode(c)
        u=one(c,"SELECT * FROM public.dispatch_auth_tracker(%s)" if multi else "SELECT id FROM users WHERE tracker_hash=%s AND role='driver' AND enabled",(digest(ident),))
        if not u:fail(403,"Invalid tracker")
        if multi:set_scope(c,u["center_id"])
        if str(payload.get("valid","true")).lower() in ("false","0"):return False
        la=payload.get("lat",payload.get("latitude"));lo=payload.get("lon",payload.get("longitude"))
        if isinstance(loc,str) and "," in loc and la is None:la,lo=loc.split(",",1)
        return save_position(c,u["id"],la,lo,payload.get("accuracy"),parse_time(payload.get("timestamp")),"TRACCAR")
@app.api_route("/gps",methods=["GET","POST"])
async def gps_ingest(req:Request):
    # No URL access logging. Only a random tracker identifier is accepted.
    p=dict(req.query_params)
    if req.method=="POST":
        if int(req.headers.get("content-length","0"))>16000:fail(413,"Request too large")
        ct=req.headers.get("content-type","")
        if "application/json" in ct:
            x=await req.json()
            if isinstance(x,dict):p.update(x)
        else:p.update(dict(await req.form()))
    await run_in_threadpool(native_gps,p)
    # Acknowledge even off-shift fixes so they are not retried; they are discarded.
    return Response(status_code=200)
@app.post("/api/push")
def push_save(req:Request,b:dict):
    with db() as c:
        u=checked(c,req,{"driver"},True)
        if not VAPID_EMAIL:fail(409,"Ο admin πρέπει να ορίσει email VAPID.")
        ep=str(b.get("endpoint",""))
        if len(ep)>1800 or not valid_endpoint(ep):fail(400,"Μη έγκυρο push endpoint.")
        keys=b.get("keys",{})
        if not isinstance(keys,dict) or not all(isinstance(keys.get(k),str) and 8<len(keys[k])<200 for k in ("p256dh","auth")):fail(400,"Μη έγκυρα push keys.")
        c.execute("INSERT INTO push_subscriptions(user_id,endpoint,subscription) VALUES(%s,%s,%s) ON CONFLICT(endpoint) DO UPDATE SET user_id=excluded.user_id,subscription=excluded.subscription",(u["id"],ep,Jsonb({"endpoint":ep,"keys":keys})))
    return {"ok":True}
@app.post("/api/push/remove")
def push_remove(req:Request,b:dict):
    with db() as c:
        u=checked(c,req,{"driver"},True);c.execute("DELETE FROM push_subscriptions WHERE user_id=%s AND endpoint=%s",(u["id"],str(b.get("endpoint",""))))
    return {"ok":True}
def period(start,end):
    a=date.fromisoformat(start);b=date.fromisoformat(end)
    if not a<=b or (b-a).days>366:raise ValueError("Επιλέξτε περίοδο έως 366 ημέρες.")
    return datetime.combine(a,datetime.min.time(),TZ),datetime.combine(b+timedelta(days=1),datetime.min.time(),TZ)
@app.get("/api/order/{oid}/events")
def order_history(req:Request,oid:int):
    with db() as c:
        u=checked(c,req);o=one(c,"SELECT * FROM orders WHERE id=%s",(oid,))
        if not o or (u["role"]=="driver" and o["driver_id"]!=u["id"]) or (u["role"]=="store" and o["store_id"]!=u["store_id"]):fail(404,"Δεν βρέθηκε.")
        return allrows(c,"SELECT e.action,e.at,e.detail,u.name FROM order_events e LEFT JOIN users u ON u.id=e.user_id WHERE e.order_id=%s AND e.action<>'CASH_SETTLED' ORDER BY e.id",(oid,))
@app.post("/api/import")
def bulk_import(req:Request,b:dict):
    with db() as c:
        u=checked(c,req,{"admin"},True);kind=b.get("kind")
        raw=text(b.get("csv"),150000,True);rows=list(csv.DictReader(io.StringIO(raw)))
        if not 1<=len(rows)<=500:fail(400,"Υποστηρίζονται 1–500 γραμμές.")
        results=[]
        if kind=="drivers":
            for r in rows:
                pw="Xd-"+secrets.token_urlsafe(15);un=username(r.get("username"))
                ident=one(c,"INSERT INTO users(username,name,role,phone,password_hash) VALUES(%s,%s,'driver',%s,%s) RETURNING id",(un,text(r.get("name"),100,True),text(r.get("phone"),40),password_hash(pw)))["id"]
                results.append({"username":un,"temporary_password":pw,"id":ident})
        elif kind=="stores":
            for r in rows:
                a,lo=coords(r.get("lat"),r.get("lon"),True)
                ident=one(c,"INSERT INTO stores(name,address,phone,lat,lon) VALUES(%s,%s,%s,%s,%s) RETURNING id",(text(r.get("name"),100,True),text(r.get("address"),250,True),text(r.get("phone"),40),a,lo))["id"]
                results.append({"id":ident})
        else:fail(400,"Άγνωστος τύπος εισαγωγής.")
        audit(c,u["id"],"BULK_IMPORT",f"{kind}:{len(results)}")
        return {"count":len(results),"results":results}
@app.get("/api/report")
def report(req:Request,start:str,end:str):
    a,b=period(start,end)
    with db() as c:
        u=checked(c,req,{"admin","dispatch"});q=allrows(c,f"""SELECT {ORDER_FIELDS},s.name store_name,d.name driver_name FROM orders o JOIN stores s ON s.id=o.store_id LEFT JOIN users d ON d.id=o.driver_id WHERE o.created_at >=%s AND o.created_at <%s ORDER BY o.id DESC""",(a,b))
        shifts=allrows(c,"""SELECT u.name, s.driver_id,sum(extract(epoch from (coalesce(s.ended_at,now())-s.started_at))/3600) hours,sum(s.distance_m)/1000 km FROM shifts s JOIN users u ON u.id=s.driver_id WHERE s.started_at >=%s AND s.started_at <%s GROUP BY u.name,s.driver_id ORDER BY u.name""",(a,b))
        return {"orders":q,"shifts":shifts}
@app.get("/api/report.csv")
def report_csv(req:Request,start:str,end:str):
    r=report(req,start,end)
    out=io.StringIO();w=csv.writer(out)
    w.writerow(["Order","Store","Driver","Status","Created","Delivered"])
    def safe(v):
        s=str(v or "")
        return "'"+s if s[:1] in ("=","+","-","@","\t","\r") else s
    for o in r["orders"]:w.writerow([o["id"],safe(o["store_name"]),safe(o["driver_name"]),o["status"],o["created_at"],o["delivered_at"] or ""])
    return Response(out.getvalue().encode("utf-8-sig"),media_type="text/csv",headers={"Content-Disposition":"attachment; filename=dispatch-report.csv"})
def platform_centers(c):
    centers=allrows(c,"SELECT * FROM centers WHERE id>0 ORDER BY name,id")
    for center in centers:
        set_scope(c,center["id"])
        center.update(one(c,"""SELECT
          (SELECT count(*) FROM users WHERE role='driver' AND enabled) drivers,
          (SELECT count(*) FROM stores WHERE active) stores,
          (SELECT count(*) FROM orders WHERE created_at >= (date_trunc('day',now() AT TIME ZONE 'Europe/Athens') AT TIME ZONE 'Europe/Athens')) orders_today,
          (SELECT count(*) FROM shifts WHERE ended_at IS NULL) on_shift"""))
    set_scope(c,0)
    return centers

def center_fields(b):
    slug=str(b.get("slug","")).strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,47}",slug):fail(400,"Το slug χρειάζεται 2–48 λατινικούς χαρακτήρες, αριθμούς ή παύλες.")
    lat,lon=coords(b.get("map_lat"),b.get("map_lon"))
    try:load=int(b.get("max_active_orders",2));zoom=int(b.get("map_zoom",6))
    except (ValueError,TypeError):fail(400,"Μη έγκυρες ρυθμίσεις χάρτη ή φόρτου.")
    if not 1<=load<=20 or not 2<=zoom<=19:fail(400,"Φόρτος 1–20, zoom 2–19.")
    return (slug,text(b.get("name"),100,True),load,lat,lon,zoom)

@app.post("/api/platform/center")
def platform_save(req:Request,b:dict):
    with db() as c:
        u=checked(c,req,{"superadmin"},True);fields=center_fields(b)
        if b.get("id"):
            cid=int(b["id"])
            if cid<=0:fail(400,"Μη έγκυρο κέντρο.")
            active=b.get("active",True) is True
            r=one(c,"UPDATE centers SET slug=%s,name=%s,max_active_orders=%s,map_lat=%s,map_lon=%s,map_zoom=%s,active=%s WHERE id=%s RETURNING id",(*fields,active,cid))
            if not r:fail(404,"Δεν βρέθηκε κέντρο.")
            if not active:
                set_scope(c,cid)
                c.execute("DELETE FROM sessions")
                c.execute("DELETE FROM push_subscriptions")
                set_scope(c,0)
            audit(c,u["id"],"CENTER_UPDATED",cid)
            return r
        cid=one(c,"INSERT INTO centers(slug,name,max_active_orders,map_lat,map_lon,map_zoom) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id",fields)["id"]
        set_scope(c,cid)
        temp="Fl-"+secrets.token_urlsafe(18)
        un=username(b.get("admin_username"))
        email=email_address(b.get("admin_email"))
        c.execute("INSERT INTO users(username,name,role,email,password_hash,must_change) VALUES(%s,%s,'admin',%s,%s,true)",(un,text(b.get("admin_name"),100,True),email,password_hash(temp)))
        set_scope(c,0)
        audit(c,u["id"],"CENTER_CREATED",cid)
        return {"id":cid,"username":un,**credential_result(email,un,temp)}

@app.post("/api/platform/admin-reset")
def platform_admin_reset(req:Request,b:dict):
    with db() as c:
        u=checked(c,req,{"superadmin"},True);cid=int(b["center_id"])
        if cid<=0 or not one(c,"SELECT id FROM centers WHERE id=%s",(cid,)):fail(404,"Δεν βρέθηκε κέντρο.")
        set_scope(c,cid)
        un=username(b.get("username"));temp="Fl-"+secrets.token_urlsafe(18)
        r=one(c,"UPDATE users SET password_hash=%s,must_change=true,session_version=session_version+1,enabled=true WHERE role='admin' AND username=%s RETURNING id,email",(password_hash(temp),un))
        if not r:fail(404,"Δεν βρέθηκε διαχειριστής του κέντρου.")
        c.execute("DELETE FROM sessions WHERE user_id=%s",(r["id"],))
        set_scope(c,0)
        audit(c,u["id"],"CENTER_ADMIN_RESET",cid)
        return {"username":un,**credential_result(r["email"],un,temp,reset=True)}

app.mount("/static",StaticFiles(directory=BASE/"static"),name="static")
