"""Tenant-scoped API and browser UI for the local commerce platform."""
from __future__ import annotations

from contextlib import asynccontextmanager
from decimal import Decimal
import hashlib
import logging
import os
from pathlib import Path
import secrets
import re
import smtplib

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from psycopg.types.json import Jsonb
from psycopg.errors import UniqueViolation

from app.auth import make_token, password_hash, read_token, verify_password
from app.export import stream_orders_csv
from app.registration import EMAIL_RE, send_verification, validate_signup, verification_delivery_ready, verify_google_credential
from app.store import DatabaseNotConfigured, connect, seed_demo

LOG = logging.getLogger("commerce.auth")
WEB_DIR = Path(__file__).resolve().parents[1] / "web"
_DUMMY_PASSWORD_HASH = password_hash("unusable-login-password", salt=b"unknown-account!!")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Run app.init_db once before deploying to serverless environments.
    if not (os.getenv("VERCEL") or os.getenv("VERCEL_ENV") or os.getenv("AWS_LAMBDA_FUNCTION_NAME")):
        seed_demo()
        from app.marketplace import init_marketplace
        init_marketplace()
    yield


app = FastAPI(title="Commerce Risk and Operations Intelligence", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.exception_handler(DatabaseNotConfigured)
async def database_not_configured(_request: Request, _exc: DatabaseNotConfigured):
    return JSONResponse(status_code=503, content={"detail": "PostgreSQL is not configured for this deployment"})


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self' https://accounts.google.com/gsi/client; style-src 'self' https://accounts.google.com/gsi/style 'sha256-88QphsXJQwxKP9xXR175ZSMzpaq6Swzj9u3QQ+G2Wig='; frame-src https://accounts.google.com; connect-src 'self' https://accounts.google.com; img-src 'self' data: https://*.googleusercontent.com; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    if request.url.path.startswith(("/api/", "/auth/")):
        response.headers["Cache-Control"] = "no-store"
    return response


class Login(BaseModel):
    tenant_id: str = Field(min_length=3, max_length=63)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class Signup(BaseModel):
    tenant_id: str = Field(min_length=3, max_length=63)
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=320)
    market: str = Field(min_length=2, max_length=2)
    password: str = Field(min_length=12, max_length=1024)


class GoogleLogin(BaseModel):
    tenant_id: str = Field(min_length=3, max_length=63)
    credential: str = Field(min_length=100, max_length=8192)


class GoogleSignup(BaseModel):
    tenant_id: str = Field(min_length=3, max_length=63)
    name: str = Field(min_length=1, max_length=100)
    market: str = Field(min_length=2, max_length=2)
    credential: str = Field(min_length=100, max_length=8192)


class GoogleLink(BaseModel):
    credential: str = Field(min_length=100, max_length=8192)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=12, max_length=1024)


class AlertStatus(BaseModel):
    status: str = Field(pattern="^(open|investigating|closed)$")


class NewUser(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=1024)
    role: str = Field(pattern="^(admin|investigator|viewer)$")


class ChangeUser(BaseModel):
    role: str | None = Field(default=None, pattern="^(admin|investigator|viewer)$")
    active: bool | None = None


class NewConfig(BaseModel):
    fraud_amount: Decimal = Field(gt=0, le=1_000_000_000)
    daily_event_quota: int = Field(gt=0, le=100_000_000)


class NewKey(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    role: str = Field(pattern="^(admin|investigator|viewer)$")


class NewMarketRule(BaseModel):
    fraud_amount: Decimal = Field(gt=0, le=1_000_000_000)


def principal(authorization: str | None = Header(default=None), x_api_key: str | None = Header(default=None)) -> dict:
    with connect() as db:
        with db.cursor() as cur:
            user_id = None
            if x_api_key:
                key_hash = hashlib.sha256(x_api_key.encode()).hexdigest()
                cur.execute("SELECT tenant_id,role,label FROM api_keys WHERE key_hash=%s AND revoked_at IS NULL", (key_hash,))
                row = cur.fetchone()
                if not row:
                    raise HTTPException(401, "invalid API key")
                actor = f"key:{row['label']}"
                principal_id = "key:" + key_hash
            elif authorization and authorization.startswith("Bearer "):
                try:
                    token = read_token(authorization[7:])
                except ValueError:
                    raise HTTPException(401, "invalid bearer token") from None
                cur.execute("SELECT tenant_id,role,email FROM users WHERE id=%s AND tenant_id=%s AND active=true", (token["sub"], token["tenant"]))
                row = cur.fetchone()
                if not row:
                    raise HTTPException(401, "user disabled")
                session_hash = hashlib.sha256(token["sid"].encode()).hexdigest()
                cur.execute("SELECT 1 FROM auth_sessions WHERE id_hash=%s AND tenant_id=%s AND user_id=%s AND revoked_at IS NULL AND expires_at>now()", (session_hash, token["tenant"], token["sub"]))
                if not cur.fetchone():
                    raise HTTPException(401, "session expired or revoked")
                actor = row["email"]
                user_id = token["sub"]
                principal_id = "user:" + str(token["sub"])
            else:
                raise HTTPException(401, "authentication required")
            tenant = row["tenant_id"]
            cur.execute("SELECT minute_limit FROM tenant_rate_policies WHERE tenant_id=%s", (tenant,))
            policy = cur.fetchone()
            tenant_limit = policy["minute_limit"] if policy else 120
            cur.execute("INSERT INTO api_rate_windows (tenant_id,window_start,request_count) VALUES (%s,date_trunc('minute',now()),1) ON CONFLICT (tenant_id,window_start) DO UPDATE SET request_count=api_rate_windows.request_count+1 RETURNING request_count", (tenant,))
            if cur.fetchone()["request_count"] > tenant_limit:
                raise HTTPException(429, "tenant rate limit exceeded", headers={"Retry-After": "60"})
            principal_hash = hashlib.sha256(principal_id.encode()).hexdigest()
            cur.execute("INSERT INTO principal_rate_windows (tenant_id,principal_hash,window_start,request_count) VALUES (%s,%s,date_trunc('minute',now()),1) ON CONFLICT (tenant_id,principal_hash,window_start) DO UPDATE SET request_count=principal_rate_windows.request_count+1 RETURNING request_count", (tenant, principal_hash))
            if cur.fetchone()["request_count"] > 120:
                raise HTTPException(429, "principal rate limit exceeded", headers={"Retry-After": "60"})
            cur.execute("INSERT INTO usage_daily (tenant_id,day,api_count) VALUES (%s,current_date,1) ON CONFLICT (tenant_id,day) DO UPDATE SET api_count=usage_daily.api_count+1 RETURNING api_count", (tenant,))
            used = cur.fetchone()["api_count"]
            cur.execute("SELECT daily_event_quota FROM tenant_config WHERE tenant_id=%s ORDER BY version DESC LIMIT 1", (tenant,))
            config = cur.fetchone()
            if config and used > config["daily_event_quota"] * 10:
                raise HTTPException(429, "daily API quota exceeded", headers={"Retry-After": "86400"})
            return {"tenant_id": tenant, "role": row["role"], "actor": actor, "user_id": user_id}


def require_role(user: dict, allowed: set[str]) -> None:
    if user["role"] not in allowed:
        raise HTTPException(403, "insufficient role")


def audit(cur, user: dict, action: str, subject: str, detail: dict | None = None) -> None:
    cur.execute("INSERT INTO audit_logs (tenant_id,actor,action,subject,detail) VALUES (%s,%s,%s,%s,%s)", (user["tenant_id"], user["actor"], action, subject, Jsonb(detail or {})))


@app.get("/retailer")
def retailer_workspace():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/")
@app.get("/shop")
def storefront():
    return FileResponse(WEB_DIR / "shop.html")


@app.get("/auth/config")
def auth_config():
    return {"google_client_id": os.getenv("GOOGLE_CLIENT_ID", "")}


def _signup_throttle(email: str) -> None:
    identity = hashlib.sha256(("signup:" + email.lower()).encode()).hexdigest()
    with connect() as db:
        row = db.execute("""INSERT INTO login_rate_windows (identity_hash,window_start,attempt_count)
            VALUES (%s,date_trunc('hour',now()),1)
            ON CONFLICT (identity_hash,window_start) DO UPDATE SET attempt_count=login_rate_windows.attempt_count+1
            WHERE login_rate_windows.attempt_count < 5 RETURNING attempt_count""", (identity,)).fetchone()
    if row is None:
        raise HTTPException(429, "too many registrations; try later", headers={"Retry-After": "3600"})


def _new_tenant(cur, tenant_id: str, name: str, market: str, email: str, password: str | None, google_sub: str | None, active: bool) -> int:
    cur.execute("INSERT INTO tenants (id,name) VALUES (%s,%s)", (tenant_id, name.strip()))
    cur.execute("INSERT INTO markets (tenant_id,code) VALUES (%s,%s)", (tenant_id, market))
    cur.execute("INSERT INTO tenant_config (tenant_id,version,fraud_amount,daily_event_quota,actor) VALUES (%s,1,5000,100000,'signup')", (tenant_id,))
    cur.execute("INSERT INTO users (tenant_id,email,password_hash,google_sub,role,active,email_verified_at) VALUES (%s,%s,%s,%s,'admin',%s,CASE WHEN %s THEN now() ELSE NULL END) RETURNING id", (tenant_id, email.lower(), password_hash(password) if password else None, google_sub, active, active))
    user_id = cur.fetchone()["id"]
    cur.execute("INSERT INTO audit_logs (tenant_id,actor,action,subject,detail) VALUES (%s,%s,'tenant.signup',%s,%s)", (tenant_id, email.lower(), tenant_id, Jsonb({"market": market, "method": "google" if google_sub else "password"})))
    return user_id


def _session(row: dict) -> dict:
    token = make_token(row["id"], row["tenant_id"], row["role"])
    claims = read_token(token)
    with connect() as db:
        db.execute("INSERT INTO auth_sessions (id_hash,tenant_id,user_id,expires_at) VALUES (%s,%s,%s,to_timestamp(%s))", (hashlib.sha256(claims["sid"].encode()).hexdigest(), row["tenant_id"], row["id"], claims["exp"]))
    return {"access_token": token, "token_type": "bearer"}


@app.post("/auth/signup", status_code=201)
def signup(body: Signup):
    email = body.email.strip().lower()
    validate_signup(body.tenant_id, body.name, email, body.market)
    if not verification_delivery_ready():
        raise HTTPException(503, "email verification is not configured")
    _signup_throttle(email)
    verification_token = secrets.token_urlsafe(32)
    try:
        with connect() as db:
            with db.cursor() as cur:
                user_id = _new_tenant(cur, body.tenant_id, body.name, body.market, email, body.password, None, False)
                cur.execute("INSERT INTO signup_verifications (token_hash,tenant_id,user_id,expires_at) VALUES (%s,%s,%s,now()+interval '24 hours')", (hashlib.sha256(verification_token.encode()).hexdigest(), body.tenant_id, user_id))
                local_url = send_verification(email, verification_token, path="/retailer")
    except UniqueViolation:
        raise HTTPException(409, "organization ID already exists") from None
    except (OSError, smtplib.SMTPException):
        LOG.exception("verification delivery failed for tenant=%s", body.tenant_id)
        raise HTTPException(503, "verification delivery failed; try again") from None
    return {"message": "Check your email to verify your account", "verification_url": local_url}


@app.post("/auth/verify-email")
def verify_email(body: dict):
    token = body.get("token")
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{40,100}", token):
        raise HTTPException(400, "invalid verification token")
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("UPDATE signup_verifications SET used_at=now() WHERE token_hash=%s AND used_at IS NULL AND expires_at>now() RETURNING tenant_id,user_id", (hashlib.sha256(token.encode()).hexdigest(),))
            row = cur.fetchone()
            if not row:
                raise HTTPException(400, "verification link expired or already used")
            cur.execute("UPDATE users SET active=true,email_verified_at=now() WHERE tenant_id=%s AND id=%s", (row["tenant_id"], row["user_id"]))
            cur.execute("INSERT INTO audit_logs (tenant_id,actor,action,subject) VALUES (%s,'signup','user.email_verified',%s)", (row["tenant_id"], str(row["user_id"])))
    return {"verified": True}


@app.post("/auth/google/signup", status_code=201)
def google_signup(body: GoogleSignup):
    claims = verify_google_credential(body.credential)
    email = claims["email"].lower()
    validate_signup(body.tenant_id, body.name, email, body.market)
    _signup_throttle(email)
    try:
        with connect() as db:
            with db.cursor() as cur:
                user_id = _new_tenant(cur, body.tenant_id, body.name, body.market, email, None, claims["sub"], True)
    except UniqueViolation:
        raise HTTPException(409, "organization ID already exists") from None
    return _session({"id": user_id, "tenant_id": body.tenant_id, "role": "admin"})


@app.post("/auth/google/login")
def google_login(body: GoogleLogin):
    claims = verify_google_credential(body.credential)
    with connect() as db:
        row = db.execute("SELECT id,tenant_id,role FROM users WHERE tenant_id=%s AND google_sub=%s AND active=true", (body.tenant_id, claims["sub"])).fetchone()
    if not row:
        raise HTTPException(401, "Google account is not linked to this organization")
    return _session(row)


@app.post("/auth/google/link")
def google_link(body: GoogleLink, user: dict = Depends(principal)):
    if user["user_id"] is None:
        raise HTTPException(400, "bearer session required")
    claims = verify_google_credential(body.credential)
    if claims["email"].lower() != user["actor"].lower():
        raise HTTPException(400, "Google email must match your account email")
    try:
        with connect() as db:
            with db.cursor() as cur:
                cur.execute("UPDATE users SET google_sub=%s WHERE tenant_id=%s AND id=%s AND (google_sub IS NULL OR google_sub=%s)", (claims["sub"], user["tenant_id"], user["user_id"], claims["sub"]))
                if cur.rowcount != 1:
                    raise HTTPException(409, "another Google account is linked")
                audit(cur, user, "user.google_link", str(user["user_id"]))
    except UniqueViolation:
        raise HTTPException(409, "Google account already linked in this organization") from None
    return {"linked": True}


@app.get("/health")
def health():
    with connect() as db:
        db.execute("SELECT 1")
    return {"status": "ok"}


@app.post("/auth/login")
def login(body: Login):
    email = body.email.strip().lower()
    identity = hashlib.sha256(f"{body.tenant_id.lower()}\0{email}".encode()).hexdigest()
    # Commit the attempt before validation, including rejected attempts. Otherwise
    # an HTTPException would roll back the counter with the request transaction.
    with connect() as db:
        row = db.execute("""
            INSERT INTO login_rate_windows (identity_hash,window_start,attempt_count)
            VALUES (%s,date_trunc('minute',now()),1)
            ON CONFLICT (identity_hash,window_start) DO UPDATE
              SET attempt_count=login_rate_windows.attempt_count+1
            WHERE login_rate_windows.attempt_count < 10
            RETURNING attempt_count
        """, (identity,)).fetchone()
    if row is None:
        LOG.warning("login_throttled identity_hash=%s", identity)
        raise HTTPException(429, "too many sign-in attempts; try again next minute", headers={"Retry-After": "60"})
    with connect() as db:
        row = db.execute("SELECT id,tenant_id,role,password_hash FROM users WHERE tenant_id=%s AND lower(email)=%s AND active=true", (body.tenant_id, email)).fetchone()
    password_ok = verify_password(body.password, row["password_hash"] if row and row["password_hash"] else _DUMMY_PASSWORD_HASH)
    if not row or not password_ok:
        LOG.warning("login_failed identity_hash=%s", identity)
        raise HTTPException(401, "invalid credentials")
    LOG.info("login_succeeded user_id=%s tenant=%s", row["id"], row["tenant_id"])
    return _session(row)


@app.post("/auth/logout")
def logout(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "bearer session required")
    try:
        token = read_token(authorization[7:])
    except ValueError:
        raise HTTPException(401, "invalid bearer token") from None
    session_hash = hashlib.sha256(token["sid"].encode()).hexdigest()
    with connect() as db:
        db.execute("UPDATE auth_sessions SET revoked_at=now() WHERE id_hash=%s AND tenant_id=%s AND user_id=%s AND revoked_at IS NULL", (session_hash, token["tenant"], token["sub"]))
    return {"revoked": True}


@app.post("/auth/change-password")
def change_password(body: PasswordChange, user: dict = Depends(principal)):
    if user["user_id"] is None:
        raise HTTPException(400, "bearer session required")
    if body.current_password == body.new_password:
        raise HTTPException(400, "new password must differ")
    identity = hashlib.sha256(f"password-change:{user['tenant_id']}:{user['user_id']}".encode()).hexdigest()
    with connect() as db:
        attempt = db.execute("""
            INSERT INTO login_rate_windows (identity_hash,window_start,attempt_count)
            VALUES (%s,date_trunc('minute',now()),1)
            ON CONFLICT (identity_hash,window_start) DO UPDATE
              SET attempt_count=login_rate_windows.attempt_count+1
            WHERE login_rate_windows.attempt_count < 10
            RETURNING attempt_count
        """, (identity,)).fetchone()
    if attempt is None:
        raise HTTPException(429, "too many password attempts", headers={"Retry-After": "60"})
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("SELECT password_hash FROM users WHERE tenant_id=%s AND id=%s AND active=true FOR UPDATE", (user["tenant_id"], user["user_id"]))
            row = cur.fetchone()
            if not row or not verify_password(body.current_password, row["password_hash"]):
                raise HTTPException(401, "invalid current password")
            cur.execute("UPDATE users SET password_hash=%s WHERE tenant_id=%s AND id=%s", (password_hash(body.new_password), user["tenant_id"], user["user_id"]))
            cur.execute("UPDATE auth_sessions SET revoked_at=now() WHERE tenant_id=%s AND user_id=%s AND revoked_at IS NULL", (user["tenant_id"], user["user_id"]))
            audit(cur, user, "user.password_change", str(user["user_id"]))
    return {"changed": True, "sessions_revoked": True}


@app.get("/api/me")
def me(user: dict = Depends(principal)):
    with connect() as db:
        tenant = db.execute("SELECT name FROM tenants WHERE id=%s", (user["tenant_id"],)).fetchone()
        methods = None
        if user["user_id"] is not None:
            identity = db.execute("SELECT password_hash IS NOT NULL AS password,google_sub IS NOT NULL AS google FROM users WHERE tenant_id=%s AND id=%s", (user["tenant_id"], user["user_id"])).fetchone()
            methods = identity if identity else None
    return {"tenant_id": user["tenant_id"], "tenant_name": tenant["name"] if tenant else user["tenant_id"], "role": user["role"], "actor": user["actor"], "auth_methods": methods}


@app.get("/api/alerts")
def alerts(limit: int = 50, user: dict = Depends(principal)):
    limit = max(1, min(limit, 100))
    with connect() as db:
        rows = db.execute("SELECT alert_id,order_id,rule,severity,status,evidence,created_at FROM alerts WHERE tenant_id=%s ORDER BY created_at DESC LIMIT %s", (user["tenant_id"], limit)).fetchall()
    return rows


@app.get("/api/alerts/search")
def search_alerts(q: str, user: dict = Depends(principal)):
    if len(q) > 200:
        raise HTTPException(400, "query too long")
    from elasticsearch import Elasticsearch

    es = Elasticsearch(os.getenv("ELASTICSEARCH_URL", "http://elasticsearch:9200"))
    try:
        result = es.search(index="commerce-alerts-v1", query={"bool": {"filter": [{"term": {"tenant_id.keyword": user["tenant_id"]}}], "must": [{"multi_match": {"query": q, "fields": ["order_id", "rule", "evidence.payload.email"]}}]}}, size=50)
    except Exception:
        raise HTTPException(503, "search temporarily unavailable") from None
    return [hit["_source"] for hit in result["hits"]["hits"]]


@app.get("/api/alerts/{alert_id}")
def alert_detail(alert_id: str, user: dict = Depends(principal)):
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("SELECT alert_id,order_id,rule,severity,status,evidence,created_at,updated_at FROM alerts WHERE tenant_id=%s AND alert_id=%s", (user["tenant_id"], alert_id))
            row = cur.fetchone()
            if row:
                audit(cur, user, "alert.view", alert_id)
    if not row:
        raise HTTPException(404, "alert not found")
    return row


@app.patch("/api/alerts/{alert_id}/status")
def update_alert(alert_id: str, body: AlertStatus, user: dict = Depends(principal)):
    require_role(user, {"admin", "investigator"})
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("UPDATE alerts SET status=%s,updated_at=now() WHERE tenant_id=%s AND alert_id=%s RETURNING alert_id,status", (body.status, user["tenant_id"], alert_id))
            row = cur.fetchone()
            if not row:
                raise HTTPException(404, "alert not found")
            audit(cur, user, "alert.status", alert_id, {"status": body.status})
    return row


@app.get("/api/orders")
def orders(limit: int = 50, user: dict = Depends(principal)):
    limit = max(1, min(limit, 100))
    with connect() as db:
        return db.execute("SELECT order_id,market,amount,currency,payment_status,shipment_status,eta_at,order_at FROM orders WHERE tenant_id=%s ORDER BY order_at DESC NULLS LAST LIMIT %s", (user["tenant_id"], limit)).fetchall()


@app.get("/api/analytics")
def analytics(user: dict = Depends(principal)):
    import clickhouse_connect

    ch = clickhouse_connect.get_client(host=os.getenv("CLICKHOUSE_HOST", "clickhouse"), username="commerce", password=os.environ["CLICKHOUSE_PASSWORD"])
    result = ch.query("SELECT market, currency, count() AS orders, sum(amount) AS gross FROM commerce.order_facts FINAL WHERE tenant_id = {tenant:String} GROUP BY market, currency ORDER BY market, currency", parameters={"tenant": user["tenant_id"]})
    return [{"market": row[0], "currency": row[1], "orders": row[2], "gross": str(row[3])} for row in result.result_rows]


@app.get("/api/analytics/daily")
def daily_analytics(user: dict = Depends(principal)):
    import clickhouse_connect

    ch = clickhouse_connect.get_client(host=os.getenv("CLICKHOUSE_HOST", "clickhouse"), username="commerce", password=os.environ["CLICKHOUSE_PASSWORD"])
    result = ch.query("SELECT day, market, currency, order_count, gross_amount FROM commerce.daily_metrics FINAL WHERE tenant_id = {tenant:String} ORDER BY day DESC, market, currency LIMIT 100", parameters={"tenant": user["tenant_id"]})
    return [{"day": str(row[0]), "market": row[1], "currency": row[2], "orders": row[3], "gross": str(row[4])} for row in result.result_rows]


@app.get("/api/export/orders.csv")
def export_orders(user: dict = Depends(principal)):
    with connect() as db:
        with db.cursor() as cur:
            audit(cur, user, "orders.export_requested", "orders.csv")
    return StreamingResponse(stream_orders_csv(user["tenant_id"]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=orders.csv", "Cache-Control": "no-store"})


@app.post("/api/admin/users")
def add_user(body: NewUser, user: dict = Depends(principal)):
    require_role(user, {"admin"})
    email = body.email.strip().lower()
    if not EMAIL_RE.fullmatch(email):
        raise HTTPException(400, "invalid email")
    try:
        with connect() as db:
            with db.cursor() as cur:
                cur.execute("INSERT INTO users (tenant_id,email,password_hash,role,email_verified_at) VALUES (%s,%s,%s,%s,now()) RETURNING id,email,role", (user["tenant_id"], email, password_hash(body.password), body.role))
                row = cur.fetchone()
                audit(cur, user, "user.create", email, {"role": body.role})
    except UniqueViolation:
        raise HTTPException(409, "email already exists in this organization") from None
    return row


@app.get("/api/admin/users")
def list_users(user: dict = Depends(principal)):
    require_role(user, {"admin"})
    with connect() as db:
        return db.execute("SELECT id,email,role,active FROM users WHERE tenant_id=%s ORDER BY id", (user["tenant_id"],)).fetchall()


@app.patch("/api/admin/users/{user_id}")
def change_user(user_id: int, body: ChangeUser, user: dict = Depends(principal)):
    require_role(user, {"admin"})
    if body.role is None and body.active is None:
        raise HTTPException(400, "no changes supplied")
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("SELECT id FROM tenants WHERE id=%s FOR UPDATE", (user["tenant_id"],))
            cur.execute("SELECT email,role,active FROM users WHERE tenant_id=%s AND id=%s FOR UPDATE", (user["tenant_id"], user_id))
            target = cur.fetchone()
            if not target:
                raise HTTPException(404, "user not found")
            if target["email"] == user["actor"]:
                raise HTTPException(400, "cannot change own access")
            if target["role"] == "admin" and target["active"] and (body.active is False or (body.role is not None and body.role != "admin")):
                cur.execute("SELECT count(*) AS active_admins FROM users WHERE tenant_id=%s AND role='admin' AND active=true", (user["tenant_id"],))
                if cur.fetchone()["active_admins"] <= 1:
                    raise HTTPException(400, "cannot remove last active admin")
            cur.execute("UPDATE users SET role=COALESCE(%s,role),active=COALESCE(%s,active) WHERE tenant_id=%s AND id=%s RETURNING id,email,role,active", (body.role, body.active, user["tenant_id"], user_id))
            row = cur.fetchone()
            audit(cur, user, "user.update", str(user_id), body.model_dump(exclude_none=True))
    return row


@app.post("/api/admin/api-keys")
def add_key(body: NewKey, user: dict = Depends(principal)):
    require_role(user, {"admin"})
    secret = "cri_" + secrets.token_urlsafe(32)
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("INSERT INTO api_keys (tenant_id,label,key_hash,role) VALUES (%s,%s,%s,%s) RETURNING id", (user["tenant_id"], body.label, hashlib.sha256(secret.encode()).hexdigest(), body.role))
            row = cur.fetchone()
            audit(cur, user, "api_key.create", str(row["id"]), {"label": body.label, "role": body.role})
    return {"id": row["id"], "api_key": secret}


@app.get("/api/admin/api-keys")
def list_keys(user: dict = Depends(principal)):
    require_role(user, {"admin"})
    with connect() as db:
        return db.execute("SELECT id,label,role,created_at,revoked_at FROM api_keys WHERE tenant_id=%s ORDER BY id DESC LIMIT 100", (user["tenant_id"],)).fetchall()


@app.get("/api/admin/markets")
def list_markets(user: dict = Depends(principal)):
    require_role(user, {"admin"})
    with connect() as db:
        return db.execute("SELECT code FROM markets WHERE tenant_id=%s ORDER BY code", (user["tenant_id"],)).fetchall()


@app.delete("/api/admin/api-keys/{key_id}")
def revoke_key(key_id: int, user: dict = Depends(principal)):
    require_role(user, {"admin"})
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("UPDATE api_keys SET revoked_at=now() WHERE tenant_id=%s AND id=%s AND revoked_at IS NULL RETURNING id", (user["tenant_id"], key_id))
            if not cur.fetchone():
                raise HTTPException(404, "API key not found")
            audit(cur, user, "api_key.revoke", str(key_id))
    return {"revoked": True}


@app.post("/api/admin/config")
def add_config(body: NewConfig, user: dict = Depends(principal)):
    require_role(user, {"admin"})
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("SELECT id FROM tenants WHERE id=%s FOR UPDATE", (user["tenant_id"],))
            cur.execute("SELECT COALESCE(max(version),0)+1 AS next_version FROM tenant_config WHERE tenant_id=%s", (user["tenant_id"],))
            version = cur.fetchone()["next_version"]
            cur.execute("INSERT INTO tenant_config (tenant_id,version,fraud_amount,daily_event_quota,actor) VALUES (%s,%s,%s,%s,%s)", (user["tenant_id"], version, body.fraud_amount, body.daily_event_quota, user["actor"]))
            audit(cur, user, "config.update", str(version), body.model_dump(mode="json"))
    return {"version": version}


@app.get("/api/admin/config")
def config_history(user: dict = Depends(principal)):
    require_role(user, {"admin"})
    with connect() as db:
        return db.execute("SELECT version,fraud_amount,daily_event_quota,actor,created_at FROM tenant_config WHERE tenant_id=%s ORDER BY version DESC", (user["tenant_id"],)).fetchall()


@app.post("/api/admin/market-rules/{market}")
def add_market_rule(market: str, body: NewMarketRule, user: dict = Depends(principal)):
    require_role(user, {"admin"})
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("SELECT code FROM markets WHERE tenant_id=%s AND code=%s FOR UPDATE", (user["tenant_id"], market))
            if not cur.fetchone():
                raise HTTPException(404, "market not found")
            cur.execute("SELECT COALESCE(max(version),0)+1 AS next_version FROM market_rules WHERE tenant_id=%s AND market=%s", (user["tenant_id"], market))
            version = cur.fetchone()["next_version"]
            cur.execute("INSERT INTO market_rules (tenant_id,market,version,fraud_amount,actor) VALUES (%s,%s,%s,%s,%s)", (user["tenant_id"], market, version, body.fraud_amount, user["actor"]))
            audit(cur, user, "market_rule.update", market, {"version": version, "fraud_amount": str(body.fraud_amount)})
    return {"market": market, "version": version}


@app.get("/api/admin/market-rules")
def market_rule_history(user: dict = Depends(principal)):
    require_role(user, {"admin"})
    with connect() as db:
        return db.execute("SELECT market,version,fraud_amount,actor,created_at FROM market_rules WHERE tenant_id=%s ORDER BY market,version DESC", (user["tenant_id"],)).fetchall()


@app.get("/api/admin/audit")
def audit_history(user: dict = Depends(principal)):
    require_role(user, {"admin"})
    with connect() as db:
        return db.execute("SELECT actor,action,subject,detail,created_at FROM audit_logs WHERE tenant_id=%s ORDER BY id DESC LIMIT 100", (user["tenant_id"],)).fetchall()


from app.marketplace import router as marketplace_router  # noqa: E402
app.include_router(marketplace_router)

from app.seller_approval import router as approval_router
app.include_router(approval_router)
