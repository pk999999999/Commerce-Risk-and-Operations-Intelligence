"""Platform grants must be provisioned by an operator with database access."""
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from app.store import connect

router = APIRouter()


def workspace_admin(authorization: str | None = Header(default=None)):
    from app.api import principal
    user = principal(authorization=authorization, x_api_key=None)
    if user["role"] != "admin" or not user["user_id"]:
        raise HTTPException(403, "workspace administrator required")
    return user


def platform_admin(user=Depends(workspace_admin)):
    with connect() as db:
        if not db.execute("SELECT 1 FROM platform_admins WHERE user_id=%s", (user["user_id"],)).fetchone():
            raise HTTPException(403, "platform administrator required")
    return user


class Application(BaseModel):
    business_name: str = Field(min_length=2, max_length=150)


class Decision(BaseModel):
    status: Literal["approved", "rejected", "suspended"]


@router.post("/api/seller/application", status_code=201)
def apply(body: Application, user=Depends(workspace_admin)):
    with connect() as db:
        row = db.execute("""INSERT INTO seller_applications (tenant_id,business_name)
            VALUES (%s,%s) ON CONFLICT DO NOTHING RETURNING status""",
            (user["tenant_id"], body.business_name)).fetchone()
        if not row:
            raise HTTPException(409, "application already submitted")
        return row


@router.get("/api/seller/application")
def application(user=Depends(workspace_admin)):
    with connect() as db:
        return db.execute("SELECT business_name,status FROM seller_applications WHERE tenant_id=%s",
                          (user["tenant_id"],)).fetchone() or {"status": "unregistered"}


@router.get("/api/platform/sellers")
def applications(user=Depends(platform_admin)):
    with connect() as db:
        return db.execute("SELECT tenant_id,business_name,status FROM seller_applications ORDER BY updated_at DESC").fetchall()


@router.patch("/api/platform/sellers/{tenant}")
def decide(tenant: str, body: Decision, user=Depends(platform_admin)):
    with connect() as db:
        result = db.execute("UPDATE seller_applications SET status=%s,updated_at=now() WHERE tenant_id=%s RETURNING status",
                            (body.status, tenant)).fetchone()
        if not result:
            raise HTTPException(404, "application not found")
        db.execute("INSERT INTO audit_logs(tenant_id,actor,action,subject) VALUES (%s,%s,%s,%s)",
                   (tenant, user["actor"], "seller."+body.status, tenant))
        return result


@router.get("/api/platform/access")
def access(user=Depends(workspace_admin)):
    with connect() as db:
        return {"platform_admin": bool(db.execute("SELECT 1 FROM platform_admins WHERE user_id=%s",
                                                   (user["user_id"],)).fetchone())}


@router.get("/api/platform/overview")
def overview(user=Depends(platform_admin)):
    with connect() as db:
        return db.execute("""SELECT (SELECT count(*) FROM shop_customers) AS customers,
            (SELECT count(*) FROM seller_applications WHERE status='pending') AS pending_sellers,
            (SELECT count(*) FROM shop_products WHERE active) AS published_listings,
            (SELECT count(*) FROM shop_orders) AS orders""").fetchone()
