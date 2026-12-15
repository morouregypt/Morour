import os, secrets, hashlib, sqlite3, time, html
from pathlib import Path
from contextlib import contextmanager
from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from passlib.context import CryptContext
from psycopg import connect
from psycopg.rows import dict_row
from psycopg.errors import UniqueViolation
import qrcode
from io import BytesIO
import base64

BASE = Path(__file__).parent
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
DB = Path(os.getenv("DATABASE_PATH", str(BASE / "morour.db")))
if not DATABASE_URL:
    DB.parent.mkdir(parents=True, exist_ok=True)
SECRET = os.getenv("MOROUR_SECRET", "CHANGE_THIS_SECRET_BEFORE_DEPLOYMENT")
if SECRET == "CHANGE_THIS_SECRET_BEFORE_DEPLOYMENT" and os.getenv("ENVIRONMENT") == "production":
    raise RuntimeError("Set a unique MOROUR_SECRET in production.")
pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
app = FastAPI(title="MOROUR QR")
app.add_middleware(SessionMiddleware, secret_key=SECRET, https_only=os.getenv("ENVIRONMENT", "development") == "production", same_site="lax")
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")

class PgAdapter:
    def __init__(self, conn):
        self.conn = conn
    def execute(self, sql, params=()):
        return self.conn.execute(sql.replace("?", "%s"), params)
    def executescript(self, script):
        for statement in script.split(";"):
            if statement.strip():
                self.conn.execute(statement)

@contextmanager
def db():
    if DATABASE_URL:
        # Render may provide postgres://; psycopg accepts postgresql://.
        url = DATABASE_URL.replace("postgres://", "postgresql://", 1)
        with connect(url, row_factory=dict_row, connect_timeout=10) as conn:
            yield PgAdapter(conn)
    else:
        conn = sqlite3.connect(DB)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = "default-src 'self' data:; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; base-uri 'self'; frame-ancestors 'none'"
    return response

def esc(value):
    return html.escape(str(value or ""), quote=True)

def init():
    with db() as c:
        if DATABASE_URL:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS users(
              id BIGSERIAL PRIMARY KEY, phone TEXT UNIQUE NOT NULL,
              password_hash TEXT NOT NULL, created_at BIGINT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS vehicles(
              id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id),
              plate TEXT NOT NULL, nickname TEXT DEFAULT '',
              qr_token_hash TEXT UNIQUE NOT NULL, active SMALLINT DEFAULT 1,
              created_at BIGINT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit(
              id BIGSERIAL PRIMARY KEY, vehicle_id BIGINT REFERENCES vehicles(id),
              event TEXT NOT NULL, created_at BIGINT NOT NULL
            );
            """)
        else:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS users(
              id INTEGER PRIMARY KEY, phone TEXT UNIQUE NOT NULL,
              password_hash TEXT NOT NULL, created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS vehicles(
              id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL,
              plate TEXT NOT NULL, nickname TEXT DEFAULT '',
              qr_token_hash TEXT UNIQUE NOT NULL, active INTEGER DEFAULT 1,
              created_at INTEGER NOT NULL,
              FOREIGN KEY(user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS audit(
              id INTEGER PRIMARY KEY, vehicle_id INTEGER, event TEXT NOT NULL,
              created_at INTEGER NOT NULL,
              FOREIGN KEY(vehicle_id) REFERENCES vehicles(id)
            );
            """)
init()

def current_user(request):
    uid = request.session.get("uid")
    if not uid:
        return None
    with db() as c:
        return c.execute("SELECT id, phone FROM users WHERE id=?", (uid,)).fetchone()

def page(body, title="MOROUR QR"):
    return HTMLResponse(f"""<!doctype html><html lang="ar" dir="rtl"><head>
    <meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
    <meta name="theme-color" content="#101827"><title>{esc(title)}</title>
    <link rel="manifest" href="/static/manifest.webmanifest">
    <link rel="stylesheet" href="/static/style.css"></head><body>
    <header><div class="brand">MOROUR <span>QR</span></div><small>خدمات سيارتك في مكان واحد</small></header>
    <main>{body}</main><footer>منصة مستقلة غير حكومية · لا تعرض بيانات رسمية إلا من مصدر موثوق ومصرح به</footer>
    <script src="/static/app.js"></script></body></html>""")

@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    u = current_user(request)
    if not u:
        return page("""
        <section class="hero"><div class="eyebrow">إدارة سياراتك بسهولة</div><h1>كل سيارة لها<br><span>QR خاص بيها</span></h1>
        <p>سجل حسابك، أضف سياراتك، واطبع ملصق QR مستقل لكل سيارة.</p></section>
        <section class="panel"><h2>تسجيل الدخول</h2>
        <form method="post" action="/login"><label>رقم الموبايل</label><input name="phone" inputmode="tel" required placeholder="01xxxxxxxxx">
        <label>كلمة المرور</label><input name="password" type="password" required>
        <button>دخول</button></form><div class="line"></div><h2>حساب جديد</h2>
        <form method="post" action="/register"><label>رقم الموبايل</label><input name="phone" inputmode="tel" required placeholder="01xxxxxxxxx">
        <label>كلمة المرور (8 أحرف على الأقل)</label><input name="password" type="password" minlength="8" required>
        <button class="secondary">إنشاء حساب</button></form></section>""")
    with db() as c:
        cars = c.execute("SELECT id,plate,nickname,active FROM vehicles WHERE user_id=? ORDER BY id DESC", (u["id"],)).fetchall()
    cards = "".join(f"""<article class="car"><div><b>{esc(x['plate'])}</b><small>{esc(x['nickname'] or 'سيارة')}</small></div>
    <a class="link" href="/vehicle/{x['id']}">إدارة QR ←</a></article>""" for x in cars)
    return page(f"""<section class="hero"><div class="eyebrow">حسابك الشخصي</div><h1>أهلاً بيك</h1><p>{esc(u['phone'])}</p></section>
    <section class="panel"><h2>سياراتي</h2>{cards or '<p class="muted">لم تضف أي سيارة بعد.</p>'}
    <h2 class="mt">إضافة سيارة</h2><form method="post" action="/vehicles">
    <label>رقم اللوحة</label><input name="plate" required maxlength="30" placeholder="مثال: س ص ع 1234">
    <label>اسم مختصر (اختياري)</label><input name="nickname" placeholder="سيارتي">
    <button>إضافة السيارة وإصدار QR</button></form>
    <form method="post" action="/logout"><button class="ghost">تسجيل الخروج</button></form></section>""")

@app.post("/login")
def login(request: Request, phone: str=Form(...), password: str=Form(...)):
    with db() as c:
        u = c.execute("SELECT * FROM users WHERE phone=?", (phone.strip(),)).fetchone()
    if not u or not pwd.verify(password, u["password_hash"]):
        raise HTTPException(401, "رقم الموبايل أو كلمة المرور غير صحيحة")
    request.session.clear()
    request.session["uid"] = u["id"]
    return RedirectResponse("/", 303)

@app.post("/register")
def register(request: Request, phone: str=Form(...), password: str=Form(...)):
    phone = phone.strip()
    if len(phone) < 8 or len(password) < 8:
        raise HTTPException(400, "بيانات التسجيل غير صحيحة")
    try:
        with db() as c:
            cur = c.execute("INSERT INTO users(phone,password_hash,created_at) VALUES(?,?,?) RETURNING id",
                            (phone, pwd.hash(password), int(time.time())))
            uid = cur.fetchone()["id"]
    except (sqlite3.IntegrityError, UniqueViolation):
        raise HTTPException(409, "رقم الموبايل مسجل بالفعل")
    request.session.clear()
    request.session["uid"] = uid
    return RedirectResponse("/", 303)

@app.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", 303)

@app.post("/vehicles")
def add_vehicle(request: Request, plate: str=Form(...), nickname: str=Form("")):
    u = current_user(request)
    if not u:
        return RedirectResponse("/", 303)
    plate = plate.strip()
    if not plate or len(plate) > 30:
        raise HTTPException(400, "رقم اللوحة غير صحيح")
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    with db() as c:
        cur = c.execute("INSERT INTO vehicles(user_id,plate,nickname,qr_token_hash,created_at) VALUES(?,?,?,?,?) RETURNING id",
                        (u["id"], plate, nickname.strip()[:60], digest, int(time.time())))
        vid = cur.fetchone()["id"]
    request.session["new_token"] = token
    return RedirectResponse(f"/vehicle/{vid}", 303)

@app.get("/vehicle/{vid}", response_class=HTMLResponse)
def vehicle(request: Request, vid: int):
    u = current_user(request)
    if not u:
        return RedirectResponse("/", 303)
    with db() as c:
        v = c.execute("SELECT * FROM vehicles WHERE id=? AND user_id=?", (vid, u["id"])).fetchone()
    if not v:
        raise HTTPException(404, "السيارة غير موجودة")
    token = request.session.pop("new_token", None)
    qr_html = ""
    if token:
        url = f"{str(request.base_url).rstrip('/')}/q/{token}"
        img = qrcode.make(url)
        b = BytesIO()
        img.save(b, format="PNG")
        encoded = base64.b64encode(b.getvalue()).decode()
        qr_html = f'<img class="qr" src="data:image/png;base64,{encoded}" alt="QR"><p class="muted">احتفظ بالملصق داخل السيارة. لا يحتوي QR على بياناتك الشخصية.</p><button onclick="window.print()">طباعة الملصق</button>'
    return page(f"""<a class="back" href="/">← رجوع</a><section class="panel"><div class="eyebrow">ملف السيارة</div><h1>{esc(v['plate'])}</h1>
    <p>{esc(v['nickname'] or 'سيارتك')}</p>{qr_html}
    <form method="post" action="/vehicle/{vid}/renew"><button class="secondary">إصدار / إعادة إصدار ملصق QR</button></form>
    <h2>الاستعلامات</h2><p class="muted">يمكنك متابعة الإجراءات. الاستعلام الفعلي عن المخالفات يحتاج مصدراً رسمياً متاحاً ومصرحاً به.</p>
    <a class="button secondary block" href="/lookup">فتح مساعد الاستعلام</a></section>""")

@app.post("/vehicle/{vid}/renew")
def renew_qr(request: Request, vid: int):
    u = current_user(request)
    if not u:
        return RedirectResponse("/", 303)
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    with db() as c:
        v = c.execute("SELECT id FROM vehicles WHERE id=? AND user_id=?", (vid, u["id"])).fetchone()
        if not v:
            raise HTTPException(404, "السيارة غير موجودة")
        c.execute("UPDATE vehicles SET qr_token_hash=? WHERE id=?", (digest, vid))
        c.execute("INSERT INTO audit(vehicle_id,event,created_at) VALUES(?,?,?)", (vid, "qr_rotated", int(time.time())))
    request.session["new_token"] = token
    return RedirectResponse(f"/vehicle/{vid}", 303)

@app.get("/q/{token}", response_class=HTMLResponse)
def public_qr(token: str):
    digest = hashlib.sha256(token.encode()).hexdigest()
    with db() as c:
        v = c.execute("SELECT id FROM vehicles WHERE qr_token_hash=? AND active=1", (digest,)).fetchone()
        if v:
            c.execute("INSERT INTO audit(vehicle_id,event,created_at) VALUES(?,?,?)", (v["id"], "qr_scan", int(time.time())))
    if not v:
        raise HTTPException(404, "رمز QR غير صالح أو تم إيقافه")
    return page("""<section class="panel center"><div class="eyebrow">تم التعرف على رمز السيارة</div><h1>أهلاً بك</h1>
    <p>لأمان صاحب السيارة، لا تظهر بياناته أو مستنداته بمجرد مسح QR.</p>
    <p class="muted">يمكن لصاحب الحساب تسجيل الدخول لمراجعة بياناته.</p><a class="button" href="/">متابعة إلى الحساب</a></section>""")

@app.get("/lookup", response_class=HTMLResponse)
def lookup(request: Request):
    if not current_user(request):
        return RedirectResponse("/", 303)
    return page("""<a class="back" href="/">← رجوع</a><section class="panel"><h1>مساعد الاستعلام</h1>
    <p>اختر نوع الاستعلام. سيجهز MOROUR QR بياناتك ويساعدك على الانتقال للخدمة الرسمية المتاحة.</p>
    <div class="notice">لا يوجد اتصال حكومي مباشر مفعّل في هذه النسخة. لا تدخل كلمة مرور حكومية أو OTP داخل MOROUR QR.</div>
    <a class="button block" target="_blank" rel="noopener" href="https://ppo.gov.eg/">بوابة النيابة العامة الرسمية</a>
    <p class="muted">أكمل التحقق بنفسك على الموقع الرسمي. لا نتجاوز CAPTCHA أو OTP ولا نسجل بيانات الدخول الحكومية.</p></section>""")

@app.get("/health")
def health():
    with db() as c:
        c.execute("SELECT 1").fetchone()
    return {"status": "ok", "database": "postgresql" if DATABASE_URL else "sqlite", "government_integration": False}
