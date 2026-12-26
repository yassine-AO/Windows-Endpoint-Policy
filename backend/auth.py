"""Resolve trusted tenant context and close each transaction before responding."""
import hashlib
import hmac
from dataclasses import dataclass
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPBearer
from sqlalchemy import Connection, select

from backend import schema_v1 as db
from backend.database import company_transaction
from backend.schema import devices

dashboard = HTTPBearer(scheme_name="DashboardJWT", bearerFormat="JWT")
collector = HTTPBearer(scheme_name="DeviceToken", bearerFormat="company.device.secret")


@dataclass
class Context:
    conn: Connection
    company: UUID
    subject: UUID
    role: str


def require_company(conn, company):
    if not conn.scalar(select(db.companies.c.is_active).where(db.companies.c.id == company)):
        raise HTTPException(401, "Inactive company")


def user_context(request: Request, token=Depends(dashboard)):
    config = request.app.state
    try:
        claims = jwt.decode(token.credentials, config.key, algorithms=["RS256"],
                            issuer=config.issuer, audience=config.audience,
                            options={"require": ["exp", "iat", "sub", "company_id"]})
        company, user = UUID(str(claims["company_id"])), UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError):
        raise HTTPException(401, "Invalid dashboard token") from None
    with company_transaction(config.engine, company) as conn:
        require_company(conn, company)
        users = db.users.c
        role = conn.scalar(select(users.role).where(
            users.company_id == company, users.id == user, users.is_active))
        if not role:
            raise HTTPException(401, "Inactive user")
        yield Context(conn, company, user, role)


def admin(ctx=Depends(user_context, scope="function")):
    if ctx.role != "admin":
        raise HTTPException(403, "Administrator required")
    return ctx


def device_context(request: Request, token=Depends(collector)):
    try:
        tenant, node, secret = token.credentials.split(".")
        company, device = UUID(tenant), UUID(node)
    except ValueError:
        raise HTTPException(401, "Invalid device token") from None
    with company_transaction(request.app.state.engine, company) as conn:
        require_company(conn, company)
        d = devices.c
        digest = conn.scalar(select(d.credential_digest).where(
            d.company_id == company, d.id == device, d.is_active))
        if not digest or not hmac.compare_digest(digest, hashlib.sha256(secret.encode()).hexdigest()):
            raise HTTPException(401, "Invalid device token")
        yield Context(conn, company, device, "device")
