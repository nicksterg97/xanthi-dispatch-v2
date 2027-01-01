import math, secrets, hashlib, hmac, re, base64
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
PRODUCT_NAME="Deliuno"

def public_identity(user):
    """Map only legacy system labels; preserve real user/tenant data and IDs."""
    if user.get("role") != "superadmin" or user.get("center_id") != 0:
        return user
    result=dict(user)
    if result.get("name") in {"Διαχειριστής Fleetora", "Διαχειριστής Trexantiri"}:
        result["name"] = f"Διαχειριστής {PRODUCT_NAME}"
    if result.get("center_name") in {"Fleetora Platform", "Trexantiri Platform"}:
        result["center_name"] = f"{PRODUCT_NAME} Platform"
    return result

TERMINAL={"DELIVERED","CANCELLED"}
ACTIVE={"ASSIGNED","ACCEPTED","AT_STORE","PICKED_UP"}
NEXT={"ASSIGNED":"ACCEPTED","ACCEPTED":"AT_STORE","AT_STORE":"PICKED_UP","PICKED_UP":"DELIVERED"}
ROLES={"admin","dispatch","driver","store"}
def utc():return datetime.now(timezone.utc)
def token():return secrets.token_urlsafe(32)
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def password_hash(password):
    salt=secrets.token_bytes(16)
    return "scrypt$"+salt.hex()+"$"+hashlib.scrypt(password.encode(),salt=salt,n=2**14,r=8,p=1).hex()
def password_ok(password,hashed):
    if not isinstance(password,str) or len(password)>256:return False
    try:
        _,salt,target=hashed.split("$")
        return hmac.compare_digest(hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=2**14,r=8,p=1).hex(),target)
    except (ValueError,TypeError):return False
def validate_password(pw):
    if not isinstance(pw,str) or not 12<=len(pw)<=128:raise ValueError("Ο κωδικός χρειάζεται 12–128 χαρακτήρες.")
    return pw
def username(v):
    v=str(v).lower().strip()
    if not re.fullmatch(r"[a-z0-9._-]{3,48}",v):raise ValueError("Username: 3–48 λατινικοί χαρακτήρες, αριθμοί, . _ -")
    return v
def text(v,limit,required=False):
    v=str(v or "").strip()
    if len(v)>limit or (required and not v):raise ValueError("Συμπληρώστε τα υποχρεωτικά πεδία (εντός ορίων).")
    return v
def amount(v):
    try:
        d=Decimal(str(v if v not in (None,"") else "0"))
        if not d.is_finite() or not 0<=d<=100000:raise ValueError
        return d.quantize(Decimal("0.01"))
    except (InvalidOperation,ValueError,TypeError):raise ValueError("Μη έγκυρο ποσό.")
def coords(lat,lon,optional=False):
    if optional and lat in (None,"") and lon in (None,""):return None,None
    try:a,b=float(lat),float(lon)
    except (TypeError,ValueError):raise ValueError("Μη έγκυρες συντεταγμένες.")
    if not (math.isfinite(a) and math.isfinite(b) and -90<=a<=90 and -180<=b<=180):raise ValueError("Μη έγκυρες συντεταγμένες.")
    return a,b
def distance(a,b,c,d):
    a,b,c,d=map(math.radians,(a,b,c,d))
    x=math.sin((c-a)/2)**2+math.cos(a)*math.cos(c)*math.sin((d-b)/2)**2
    return 6371000*2*math.asin(math.sqrt(max(0,min(1,x))))
def parse_time(v):
    if not v:return utc()
    if isinstance(v,(int,float)) or re.fullmatch(r"\d+(\.\d+)?",str(v)):
        n=float(v); return datetime.fromtimestamp(n/1000 if n>1e11 else n,timezone.utc)
    d=datetime.fromisoformat(str(v).replace("Z","+00:00"))
    if d.tzinfo is None:raise ValueError("Η ώρα πρέπει να έχει ζώνη ώρας.")
    return d.astimezone(timezone.utc)
def fresh(fix,now=None):
    if fix is None: return False
    return timedelta(seconds=-30)<=(now or utc())-fix<=timedelta(minutes=3)
def ranking(drivers,store,max_load=2):
    out=[]
    for d in drivers:
        if not d.get("shift_id") or not d.get("enabled") or d["load"]>=max_load:continue
        pos=d.get("lat") is not None and d.get("lon") is not None and fresh(d.get("fix_at"))
        km=distance(d["lat"],d["lon"],store["lat"],store["lon"])/1000 if pos and store.get("lat") is not None else None
        # Never pass off straight-line distance as actual road-time.
        score=(km if km is not None else 1000)+d["load"]*2
        out.append({**d,"km":round(km,2) if km is not None else None,"score":score,"gps_fresh":bool(pos)})
    return sorted(out,key=lambda a:(a["score"],a["shift_id"],a["id"]))
