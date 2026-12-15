"""Shared customer storefront and tenant-scoped seller operations."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import os
from pathlib import Path
import re
import secrets
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from app.auth import make_token, password_hash, read_token, verify_password
from app.registration import EMAIL_RE, verification_delivery_ready, send_verification, verify_google_credential
from app.store import connect


router = APIRouter()
MEDIA_DIR = Path(os.getenv("SHOP_MEDIA_DIR", "/app/media"))
_DUMMY_HASH = password_hash("unusable-customer-password", salt=b"unknown-customer")


def init_marketplace() -> None:
    with connect() as db:
        db.execute(Path("sql/marketplace.sql").read_text(encoding="utf-8"))


def seller_user(authorization: str | None = Header(default=None)) -> dict:
    # Import here to keep the shared role/session policy in one place.
    from app.api import principal
    user = principal(authorization=authorization, x_api_key=None)
    if user["role"] != "admin" or user["user_id"] is None:
        raise HTTPException(403, "seller administrator required")
    with connect() as db:
        if not db.execute("SELECT 1 FROM seller_applications WHERE tenant_id=%s AND status='approved'", (user["tenant_id"],)).fetchone():
            raise HTTPException(403, "platform seller approval required")
    return user


def customer(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "customer sign-in required")
    try:
        claims = read_token(authorization[7:])
    except ValueError:
        raise HTTPException(401, "invalid session") from None
    if claims["tenant"] != "marketplace" or claims["role"] != "customer":
        raise HTTPException(401, "customer sign-in required")
    with connect() as db:
        row = db.execute("""SELECT c.id,c.email,c.name FROM shop_customers c
            JOIN shop_sessions s ON s.customer_id=c.id
            WHERE c.id=%s AND s.id_hash=%s AND s.expires_at>now() AND s.revoked_at IS NULL
              AND c.verified_at IS NOT NULL""", (claims["sub"], hashlib.sha256(claims["sid"].encode()).hexdigest())).fetchone()
    if not row:
        raise HTTPException(401, "session expired or revoked")
    return row


def _session(row: dict) -> dict:
    token = make_token(row["id"], "marketplace", "customer")
    claims = read_token(token)
    with connect() as db:
        db.execute("INSERT INTO shop_sessions (id_hash,customer_id,expires_at) VALUES (%s,%s,to_timestamp(%s))",
                   (hashlib.sha256(claims["sid"].encode()).hexdigest(), row["id"], claims["exp"]))
    return {"access_token": token, "token_type": "bearer"}


class CustomerSignup(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=1024)


class CustomerLogin(BaseModel):
    email: str
    password: str


class GoogleCredential(BaseModel):
    credential: str = Field(min_length=100, max_length=8192)


@router.post("/api/shop/auth/google")
def customer_google(body: GoogleCredential):
    claims = verify_google_credential(body.credential)
    email = claims["email"].lower()
    with connect() as db:
        row = db.execute("SELECT id FROM shop_customers WHERE google_sub=%s", (claims["sub"],)).fetchone()
        if not row:
            try:
                row = db.execute("""INSERT INTO shop_customers
                    (google_sub,email,name,password_hash,verified_at) VALUES (%s,%s,%s,%s,now())
                    ON CONFLICT (google_sub) DO UPDATE SET google_sub=EXCLUDED.google_sub RETURNING id""",
                    (claims["sub"], email, (claims.get("name") or email)[:100], "!")).fetchone()
            except UniqueViolation:
                raise HTTPException(409, "Sign in with your password first, then link Google in Account.") from None
    return _session(row)


@router.post("/api/shop/auth/google/link")
def customer_link_google(body: GoogleCredential, who: dict = Depends(customer)):
    claims = verify_google_credential(body.credential)
    if claims["email"].lower() != who["email"].lower():
        raise HTTPException(400, "Choose the Google account matching your shopper email")
    with connect() as db:
        try:
            row = db.execute("""UPDATE shop_customers SET google_sub=%s
                WHERE id=%s AND (google_sub IS NULL OR google_sub=%s) RETURNING id""",
                (claims["sub"], who["id"], claims["sub"])).fetchone()
        except UniqueViolation:
            raise HTTPException(409, "Google account already linked") from None
        if not row:
            raise HTTPException(409, "Another Google account is linked")
    return {"linked": True}


class ProductInput(BaseModel):
    title: str = Field(min_length=3, max_length=180)
    description: str = Field(default="", max_length=5000)
    category: str = Field(min_length=2, max_length=80)
    price: Decimal = Field(gt=0, le=1_000_000)
    stock: int = Field(ge=0, le=1_000_000)
    active: bool = False


class AddressInput(BaseModel):
    recipient: str = Field(min_length=2, max_length=100)
    phone: str = Field(pattern=r"^[+0-9 -]{8,20}$")
    line1: str = Field(min_length=5, max_length=200)
    city: str = Field(min_length=2, max_length=100)
    region: str = Field(min_length=2, max_length=100)
    postal_code: str = Field(pattern=r"^[A-Za-z0-9 -]{4,12}$")


class CartLine(BaseModel):
    expected_price: Decimal | None = Field(default=None, gt=0)
    product_id: UUID
    quantity: int = Field(ge=1, le=20)


class CheckoutInput(BaseModel):
    address_id: int = Field(gt=0)
    lines: list[CartLine] = Field(min_length=1, max_length=30)
    idempotency_key: UUID
    payment_method: str = Field(pattern="^cod$")


class ReviewInput(BaseModel):
    rating: int = Field(ge=1, le=5)
    body: str = Field(default="", max_length=2000)


class ItemStatus(BaseModel):
    status: str = Field(pattern="^(processing|shipped|delivered|returned)$")


def _product_query() -> str:
    return """SELECT p.id,p.tenant_id,t.name AS seller,p.title,p.description,p.category,
        p.price,p.stock,p.active,p.image_key,p.created_at,p.updated_at,
        COALESCE(round(avg(r.rating)::numeric,1),0) AS rating,count(r.rating) AS review_count
        FROM shop_products p JOIN tenants t ON t.id=p.tenant_id
        LEFT JOIN shop_reviews r ON r.product_id=p.id"""


@router.post("/api/shop/auth/signup", status_code=201)
def customer_signup(body: CustomerSignup):
    email = body.email.strip().lower()
    if not EMAIL_RE.fullmatch(email):
        raise HTTPException(400, "invalid email")
    if not verification_delivery_ready():
        raise HTTPException(503, "email verification is not configured")
    identity = hashlib.sha256(("customer-signup:" + email).encode()).hexdigest()
    with connect() as db:
        attempt = db.execute("""INSERT INTO login_rate_windows (identity_hash,window_start,attempt_count)
            VALUES (%s,date_trunc('hour',now()),1)
            ON CONFLICT (identity_hash,window_start) DO UPDATE SET attempt_count=login_rate_windows.attempt_count+1
            WHERE login_rate_windows.attempt_count<5 RETURNING attempt_count""", (identity,)).fetchone()
    if not attempt:
        raise HTTPException(429, "too many registrations; try later")
    token = secrets.token_urlsafe(32)
    try:
        with connect() as db:
            with db.cursor() as cur:
                cur.execute("INSERT INTO shop_customers (email,name,password_hash) VALUES (%s,%s,%s) RETURNING id",
                            (email, body.name.strip(), password_hash(body.password)))
                customer_id = cur.fetchone()["id"]
                cur.execute("INSERT INTO shop_verifications (token_hash,customer_id,expires_at) VALUES (%s,%s,now()+interval '24 hours')",
                            (hashlib.sha256(token.encode()).hexdigest(), customer_id))
                url = send_verification(email, token, path="/shop")
    except UniqueViolation:
        raise HTTPException(409, "email already registered") from None
    return {"message": "Verify your email before signing in", "verification_url": url.replace("/#verify=", "/shop#verify=") if url else None}


@router.post("/api/shop/auth/verify")
def customer_verify(body: dict):
    token = body.get("token")
    if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{40,100}", token):
        raise HTTPException(400, "invalid verification token")
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("UPDATE shop_verifications SET used_at=now() WHERE token_hash=%s AND used_at IS NULL AND expires_at>now() RETURNING customer_id",
                        (hashlib.sha256(token.encode()).hexdigest(),))
            row = cur.fetchone()
            if not row:
                raise HTTPException(400, "verification link expired or already used")
            cur.execute("UPDATE shop_customers SET verified_at=now() WHERE id=%s", (row["customer_id"],))
    return {"verified": True}


@router.post("/api/shop/auth/login")
def customer_login(body: CustomerLogin):
    email = body.email.strip().lower()
    identity = hashlib.sha256(("customer-login:" + email).encode()).hexdigest()
    with connect() as db:
        attempt = db.execute("""INSERT INTO login_rate_windows (identity_hash,window_start,attempt_count)
            VALUES (%s,date_trunc('minute',now()),1)
            ON CONFLICT (identity_hash,window_start) DO UPDATE SET attempt_count=login_rate_windows.attempt_count+1
            WHERE login_rate_windows.attempt_count<10 RETURNING attempt_count""", (identity,)).fetchone()
    if not attempt:
        raise HTTPException(429, "too many sign-in attempts; try again next minute")
    with connect() as db:
        row = db.execute("SELECT id,email,name,password_hash,verified_at FROM shop_customers WHERE lower(email)=%s", (email,)).fetchone()
    if not verify_password(body.password, row["password_hash"] if row else _DUMMY_HASH) or not row:
        raise HTTPException(401, "invalid credentials")
    if not row["verified_at"]:
        raise HTTPException(403, "verify your email before signing in")
    return _session(row)


@router.get("/api/shop/me")
def customer_me(who: dict = Depends(customer)):
    return who


@router.post("/api/shop/auth/logout")
def customer_logout(authorization: str | None = Header(default=None), who: dict = Depends(customer)):
    claims = read_token(authorization[7:])
    with connect() as db:
        db.execute("UPDATE shop_sessions SET revoked_at=now() WHERE id_hash=%s AND customer_id=%s",
                   (hashlib.sha256(claims["sid"].encode()).hexdigest(), who["id"]))
    return {"revoked": True}


@router.get("/api/shop/products")
def products(q: str = "", category: str = "", sort: str = "newest", limit: int = 48, offset: int = 0):
    if len(q) > 100 or len(category) > 80 or sort not in {"newest", "price_asc", "price_desc", "rating"}:
        raise HTTPException(400, "invalid catalog filter")
    order = {"newest": "p.created_at DESC", "price_asc": "p.price ASC,p.id", "price_desc": "p.price DESC,p.id", "rating": "rating DESC,p.created_at DESC"}[sort]
    limit, offset = max(1, min(limit, 60)), max(0, min(offset, 10000))
    with connect() as db:
        return db.execute(_product_query() + """ WHERE p.active=true AND p.tenant_id IN (SELECT tenant_id FROM seller_applications WHERE status='approved')
            AND (%s='' OR p.title ILIKE '%%'||%s||'%%' OR p.description ILIKE '%%'||%s||'%%')
            AND (%s='' OR p.category=%s)
            GROUP BY p.id,t.name ORDER BY """ + order + " LIMIT %s OFFSET %s",
            (q,q,q,category,category,limit,offset)).fetchall()


@router.get("/api/shop/categories")
def categories():
    with connect() as db:
        return db.execute("SELECT category,count(*) AS products FROM shop_products WHERE active=true GROUP BY category ORDER BY category").fetchall()


@router.get("/api/shop/products/{product_id}")
def product_detail(product_id: UUID):
    with connect() as db:
        row = db.execute(_product_query() + " WHERE p.id=%s AND p.active=true AND p.tenant_id IN (SELECT tenant_id FROM seller_applications WHERE status='approved') GROUP BY p.id,t.name", (product_id,)).fetchone()
    if not row:
        raise HTTPException(404, "product not found")
    return row


@router.get("/api/shop/products/{product_id}/image")
def product_image(product_id: UUID):
    with connect() as db:
        row = db.execute("SELECT image_key FROM shop_products WHERE id=%s AND active=true", (product_id,)).fetchone()
    if not row or not row["image_key"]:
        raise HTTPException(404, "image not found")
    with connect() as db:
        blob = db.execute("SELECT content_type,content FROM shop_image_blobs WHERE image_key=%s",
                          (row["image_key"],)).fetchone()
    if blob:
        return Response(bytes(blob["content"]), media_type=blob["content_type"],
                        headers={"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"})
    matches = list(MEDIA_DIR.glob(str(row["image_key"]) + ".*"))
    if not matches:
        raise HTTPException(404, "image not found")
    suffix = matches[0].suffix.lower()
    return FileResponse(matches[0], media_type={".png":"image/png",".jpg":"image/jpeg",".webp":"image/webp"}[suffix], headers={"Cache-Control":"public, max-age=3600", "X-Content-Type-Options":"nosniff"})


@router.get("/api/seller/products")
def seller_products(user: dict = Depends(seller_user)):
    with connect() as db:
        return db.execute(_product_query() + " WHERE p.tenant_id=%s GROUP BY p.id,t.name ORDER BY p.created_at DESC", (user["tenant_id"],)).fetchall()


@router.post("/api/seller/products", status_code=201)
def create_product(body: ProductInput, user: dict = Depends(seller_user)):
    product_id = uuid4()
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("SELECT 1 FROM markets WHERE tenant_id=%s AND code='IN'", (user["tenant_id"],))
            if not cur.fetchone():
                raise HTTPException(400, "seller must register India as a market for the INR storefront")
            cur.execute("""INSERT INTO shop_products (id,tenant_id,title,description,category,price,stock,active)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                (product_id,user["tenant_id"],body.title.strip(),body.description.strip(),body.category.strip(),body.price,body.stock,body.active))
    return {"id": product_id}


@router.put("/api/seller/products/{product_id}")
def update_product(product_id: UUID, body: ProductInput, user: dict = Depends(seller_user)):
    with connect() as db:
        row = db.execute("""UPDATE shop_products SET title=%s,description=%s,category=%s,price=%s,stock=%s,active=%s,updated_at=now()
            WHERE id=%s AND tenant_id=%s RETURNING id""",
            (body.title.strip(),body.description.strip(),body.category.strip(),body.price,body.stock,body.active,product_id,user["tenant_id"])).fetchone()
    if not row:
        raise HTTPException(404, "product not found")
    return row


@router.post("/api/seller/products/{product_id}/image")
async def upload_product_image(product_id: UUID, image: UploadFile = File(...), user: dict = Depends(seller_user)):
    mime = {"image/png":".png","image/jpeg":".jpg","image/webp":".webp"}.get(image.content_type)
    if not mime:
        raise HTTPException(400, "upload a PNG, JPEG, or WebP image")
    content = await image.read(3 * 1024 * 1024 + 1)
    if len(content) > 3 * 1024 * 1024 or not content:
        raise HTTPException(400, "image must be smaller than 3 MB")
    valid = (mime == ".png" and content.startswith(b"\x89PNG\r\n\x1a\n")) or (mime == ".jpg" and content.startswith(b"\xff\xd8\xff")) or (mime == ".webp" and content.startswith(b"RIFF") and content[8:12] == b"WEBP")
    if not valid:
        raise HTTPException(400, "image content does not match its type")
    with connect() as db:
        row = db.execute("SELECT image_key FROM shop_products WHERE id=%s AND tenant_id=%s", (product_id,user["tenant_id"])).fetchone()
    if not row:
        raise HTTPException(404, "product not found")
    key = uuid4()
    if os.getenv("VERCEL"):
        # Function filesystems are ephemeral. Keep uploaded images in PostgreSQL.
        with connect() as db:
            current = db.execute("SELECT image_key FROM shop_products WHERE id=%s AND tenant_id=%s FOR UPDATE",
                                 (product_id, user["tenant_id"])).fetchone()
            if not current:
                raise HTTPException(404, "product not found")
            db.execute("INSERT INTO shop_image_blobs(image_key,content_type,content) VALUES (%s,%s,%s)",
                       (key, image.content_type, content))
            db.execute("UPDATE shop_products SET image_key=%s,updated_at=now() WHERE id=%s AND tenant_id=%s",
                       (key, product_id, user["tenant_id"]))
            if current["image_key"]:
                db.execute("DELETE FROM shop_image_blobs WHERE image_key=%s", (current["image_key"],))
        return {"uploaded": True, "image_url": f"/api/shop/products/{product_id}/image"}
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    path = MEDIA_DIR / (str(key) + mime)
    path.write_bytes(content)
    try:
        with connect() as db:
            db.execute("UPDATE shop_products SET image_key=%s,updated_at=now() WHERE id=%s AND tenant_id=%s", (key,product_id,user["tenant_id"]))
    except Exception:
        path.unlink(missing_ok=True)
        raise
    if row["image_key"]:
        for old in MEDIA_DIR.glob(str(row["image_key"]) + ".*"):
            old.unlink(missing_ok=True)
    return {"uploaded": True, "image_url": f"/api/shop/products/{product_id}/image"}


@router.get("/api/shop/addresses")
def addresses(who: dict = Depends(customer)):
    with connect() as db:
        return db.execute("SELECT id,recipient,phone,line1,city,region,postal_code FROM shop_addresses WHERE customer_id=%s ORDER BY id DESC", (who["id"],)).fetchall()


@router.post("/api/shop/addresses", status_code=201)
def add_address(body: AddressInput, who: dict = Depends(customer)):
    with connect() as db:
        return db.execute("""INSERT INTO shop_addresses (customer_id,recipient,phone,line1,city,region,postal_code)
            VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (who["id"],body.recipient.strip(),body.phone.strip(),body.line1.strip(),body.city.strip(),body.region.strip(),body.postal_code.strip())).fetchone()


@router.delete("/api/shop/addresses/{address_id}")
def delete_address(address_id: int, who: dict = Depends(customer)):
    with connect() as db:
        row = db.execute("DELETE FROM shop_addresses WHERE id=%s AND customer_id=%s RETURNING id", (address_id,who["id"])).fetchone()
    if not row:
        raise HTTPException(404, "address not found")
    return {"deleted": True}


@router.get("/api/shop/wishlist")
def wishlist(who: dict = Depends(customer)):
    with connect() as db:
        return db.execute(_product_query() + """ JOIN shop_wishlist w ON w.product_id=p.id
            WHERE w.customer_id=%s AND p.active=true GROUP BY p.id,t.name ORDER BY p.created_at DESC""", (who["id"],)).fetchall()


@router.put("/api/shop/wishlist/{product_id}")
def add_wishlist(product_id: UUID, who: dict = Depends(customer)):
    with connect() as db:
        row = db.execute("SELECT 1 FROM shop_products WHERE id=%s AND active=true", (product_id,)).fetchone()
        if not row:
            raise HTTPException(404, "product not found")
        db.execute("INSERT INTO shop_wishlist (customer_id,product_id) VALUES (%s,%s) ON CONFLICT DO NOTHING", (who["id"],product_id))
    return {"saved": True}


@router.delete("/api/shop/wishlist/{product_id}")
def remove_wishlist(product_id: UUID, who: dict = Depends(customer)):
    with connect() as db:
        db.execute("DELETE FROM shop_wishlist WHERE customer_id=%s AND product_id=%s", (who["id"],product_id))
    return {"saved": False}


@router.get("/api/shop/products/{product_id}/reviews")
def product_reviews(product_id: UUID):
    with connect() as db:
        return db.execute("""SELECT r.rating,r.body,r.created_at,c.name FROM shop_reviews r
            JOIN shop_customers c ON c.id=r.customer_id JOIN shop_products p ON p.id=r.product_id
            WHERE r.product_id=%s AND p.active=true ORDER BY r.created_at DESC LIMIT 100""", (product_id,)).fetchall()


@router.put("/api/shop/products/{product_id}/review")
def review_product(product_id: UUID, body: ReviewInput, who: dict = Depends(customer)):
    with connect() as db:
        purchased = db.execute("""SELECT 1 FROM shop_order_items i JOIN shop_orders o ON o.id=i.order_id
            WHERE i.product_id=%s AND o.customer_id=%s AND i.status='delivered' LIMIT 1""", (product_id,who["id"])).fetchone()
        if not purchased:
            raise HTTPException(403, "review a product after delivery")
        db.execute("""INSERT INTO shop_reviews (customer_id,product_id,rating,body) VALUES (%s,%s,%s,%s)
            ON CONFLICT (customer_id,product_id) DO UPDATE SET rating=EXCLUDED.rating,body=EXCLUDED.body,created_at=now()""",
            (who["id"],product_id,body.rating,body.body.strip()))
    return {"saved": True}


def _order(db, order_id: UUID, customer_id: int) -> dict:
    row = db.execute("""SELECT id,total,payment_method,status,address_snapshot,created_at
        FROM shop_orders WHERE id=%s AND customer_id=%s""", (order_id,customer_id)).fetchone()
    if not row:
        raise HTTPException(404, "order not found")
    row["items"] = db.execute("""SELECT i.id,i.product_id,i.tenant_id,t.name AS seller,i.title_snapshot AS title,
        i.unit_price,i.quantity,i.status FROM shop_order_items i JOIN tenants t ON t.id=i.tenant_id
        WHERE i.order_id=%s ORDER BY i.id""", (order_id,)).fetchall()
    row["active_item_total"] = sum(
        (item["unit_price"] * item["quantity"] for item in row["items"]
         if item["status"] not in {"cancelled", "returned"}), Decimal("0")
    )
    return row


@router.post("/api/shop/checkout", status_code=201)
def checkout(body: CheckoutInput, who: dict = Depends(customer)):
    product_ids = [line.product_id for line in body.lines]
    if len(set(product_ids)) != len(product_ids):
        raise HTTPException(400, "combine duplicate cart lines")
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("SELECT id FROM shop_customers WHERE id=%s FOR UPDATE", (who["id"],))
            cur.execute("SELECT id FROM shop_orders WHERE customer_id=%s AND idempotency_key=%s", (who["id"],body.idempotency_key))
            existing = cur.fetchone()
            if existing:
                previous = _order(db, existing["id"], who["id"])
                quantities = {item["product_id"]: item["quantity"] for item in previous["items"]}
                if previous["address_snapshot"]["id"] != body.address_id or quantities != {line.product_id: line.quantity for line in body.lines}:
                    raise HTTPException(409, "checkout reference already used for another purchase")
                return previous
            cur.execute("SELECT id,recipient,phone,line1,city,region,postal_code FROM shop_addresses WHERE id=%s AND customer_id=%s", (body.address_id,who["id"]))
            address = cur.fetchone()
            if not address:
                raise HTTPException(400, "select a valid delivery address")
            # Stable lock order avoids deadlocks when two carts share products.
            cur.execute("SELECT id,tenant_id,title,price,stock,active FROM shop_products WHERE id=ANY(%s) AND tenant_id IN (SELECT tenant_id FROM seller_applications WHERE status='approved') ORDER BY id FOR UPDATE", (product_ids,))
            rows = {row["id"]:row for row in cur.fetchall()}
            if len(rows) != len(product_ids):
                raise HTTPException(400, "a product is no longer available")
            totals: dict[str, Decimal] = {}
            total = Decimal("0")
            for line in body.lines:
                product = rows[line.product_id]
                if not product["active"] or product["stock"] < line.quantity:
                    raise HTTPException(409, f"{product['title']} is out of stock")
                if line.expected_price is not None and line.expected_price != product["price"]:
                    raise HTTPException(409, "Price changed. Reopen checkout to review the updated total.")
                subtotal = product["price"] * line.quantity
                total += subtotal
                totals[product["tenant_id"]] = totals.get(product["tenant_id"], Decimal("0")) + subtotal
            order_id = uuid4()
            cur.execute("""INSERT INTO shop_orders (id,customer_id,address_snapshot,total,payment_method,idempotency_key)
                VALUES (%s,%s,%s,%s,'cod',%s)""", (order_id,who["id"],Jsonb(address),total,body.idempotency_key))
            for line in body.lines:
                product = rows[line.product_id]
                cur.execute("UPDATE shop_products SET stock=stock-%s,updated_at=now() WHERE id=%s", (line.quantity,line.product_id))
                cur.execute("""INSERT INTO shop_order_items (order_id,product_id,tenant_id,title_snapshot,unit_price,quantity)
                    VALUES (%s,%s,%s,%s,%s,%s)""", (order_id,line.product_id,product["tenant_id"],product["title"],product["price"],line.quantity))
            for tenant_id, subtotal in totals.items():
                cur.execute("""INSERT INTO orders (tenant_id,order_id,market,amount,currency,email,order_at,payment_status,shipment_status)
                    VALUES (%s,%s,'IN',%s,'INR',%s,now(),'pending','pending')""", (tenant_id,str(order_id),subtotal,who["email"]))
    with connect() as db:
        return _order(db, order_id, who["id"])


@router.get("/api/shop/orders")
def customer_orders(who: dict = Depends(customer)):
    with connect() as db:
        return db.execute("""SELECT id,total,payment_method,status,created_at FROM shop_orders
            WHERE customer_id=%s ORDER BY created_at DESC LIMIT 100""", (who["id"],)).fetchall()


@router.get("/api/shop/orders/{order_id}")
def customer_order(order_id: UUID, who: dict = Depends(customer)):
    with connect() as db:
        return _order(db, order_id, who["id"])


@router.post("/api/shop/orders/{order_id}/cancel")
def cancel_order(order_id: UUID, who: dict = Depends(customer)):
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("SELECT id,status FROM shop_orders WHERE id=%s AND customer_id=%s FOR UPDATE", (order_id,who["id"]))
            order = cur.fetchone()
            if not order:
                raise HTTPException(404, "order not found")
            cur.execute("SELECT product_id,quantity,status FROM shop_order_items WHERE order_id=%s FOR UPDATE", (order_id,))
            items = cur.fetchall()
            if order["status"] != "placed" or any(item["status"] != "placed" for item in items):
                raise HTTPException(409, "order can no longer be cancelled online")
            for item in items:
                cur.execute("UPDATE shop_products SET stock=stock+%s WHERE id=%s", (item["quantity"],item["product_id"]))
            cur.execute("UPDATE shop_order_items SET status='cancelled' WHERE order_id=%s", (order_id,))
            cur.execute("UPDATE shop_orders SET status='cancelled' WHERE id=%s", (order_id,))
            cur.execute("UPDATE orders SET shipment_status='cancelled' WHERE order_id=%s", (str(order_id),))
    return {"cancelled": True}


def summarize_items(statuses):
    active = statuses - {"cancelled", "returned"}
    if not active:
        return "returned" if "returned" in statuses else "cancelled"
    if len(active) == 1:
        return next(iter(active))
    return "partially_fulfilled"


def update_order_summary(db, order_id):
    items = db.execute("SELECT tenant_id,status FROM shop_order_items WHERE order_id=%s", (order_id,)).fetchall()
    db.execute("UPDATE shop_orders SET status=%s WHERE id=%s",
               (summarize_items({item["status"] for item in items}), order_id))
    for tenant in {item["tenant_id"] for item in items}:
        status = summarize_items({item["status"] for item in items if item["tenant_id"] == tenant})
        db.execute("UPDATE orders SET shipment_status=%s WHERE tenant_id=%s AND order_id=%s",
                   (status, tenant, str(order_id)))


@router.post("/api/shop/orders/{order_id}/items/{item_id}/cancel")
def cancel_item(order_id: UUID, item_id: int, who: dict = Depends(customer)):
    with connect() as db:
        if not db.execute("SELECT id FROM shop_orders WHERE id=%s AND customer_id=%s FOR UPDATE",
                          (order_id, who["id"])).fetchone():
            raise HTTPException(404, "order not found")
        item = db.execute("""UPDATE shop_order_items SET status='cancelled'
            WHERE order_id=%s AND id=%s AND status='placed' RETURNING product_id,quantity""",
            (order_id, item_id)).fetchone()
        if not item:
            raise HTTPException(409, "item can no longer be cancelled")
        db.execute("UPDATE shop_products SET stock=stock+%s WHERE id=%s", (item["quantity"],item["product_id"]))
        update_order_summary(db, order_id)
    return {"cancelled": True}


@router.post("/api/shop/orders/{order_id}/items/{item_id}/return")
def request_return(order_id: UUID, item_id: int, who: dict = Depends(customer)):
    with connect() as db:
        db.execute("SELECT id FROM shop_orders WHERE id=%s AND customer_id=%s FOR UPDATE", (order_id, who["id"]))
        row = db.execute("""UPDATE shop_order_items i SET status='return_requested'
            FROM shop_orders o WHERE i.id=%s AND i.order_id=%s AND o.id=i.order_id
            AND o.customer_id=%s AND i.status='delivered' RETURNING i.id""", (item_id,order_id,who["id"])).fetchone()
        if not row:
            raise HTTPException(409, "only delivered items can be returned")
        update_order_summary(db, order_id)
    return {"requested": True}


@router.get("/api/seller/orders")
def seller_orders(user: dict = Depends(seller_user)):
    with connect() as db:
        return db.execute("""SELECT i.id AS item_id,i.order_id,i.product_id,i.title_snapshot AS title,
            i.unit_price,i.quantity,i.status,o.created_at,o.address_snapshot,c.name AS customer_name
            FROM shop_order_items i JOIN shop_orders o ON o.id=i.order_id
            JOIN shop_customers c ON c.id=o.customer_id
            WHERE i.tenant_id=%s ORDER BY o.created_at DESC,i.id LIMIT 100""", (user["tenant_id"],)).fetchall()


@router.patch("/api/seller/orders/{order_id}/items/{item_id}")
def seller_update_item(order_id: UUID, item_id: int, body: ItemStatus, user: dict = Depends(seller_user)):
    transitions = {"placed":"processing", "processing":"shipped", "shipped":"delivered", "return_requested":"returned"}
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("SELECT id FROM shop_orders WHERE id=%s FOR UPDATE", (order_id,))
            cur.execute("SELECT status,product_id,quantity FROM shop_order_items WHERE id=%s AND order_id=%s AND tenant_id=%s FOR UPDATE", (item_id,order_id,user["tenant_id"]))
            item = cur.fetchone()
            if not item:
                raise HTTPException(404, "order item not found")
            if transitions.get(item["status"]) != body.status:
                raise HTTPException(409, "invalid fulfillment transition")
            cur.execute("UPDATE shop_order_items SET status=%s WHERE id=%s", (body.status,item_id))
            if body.status == "returned":
                cur.execute("UPDATE shop_products SET stock=stock+%s WHERE id=%s", (item["quantity"],item["product_id"]))
            update_order_summary(db, order_id)
    return {"status": body.status}
