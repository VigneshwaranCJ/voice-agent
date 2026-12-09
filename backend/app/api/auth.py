import time
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import DB, Principal, audit, get_principal
from app.models import Tenant, User
from app.schemas.api import ChangePasswordIn, LoginIn, TokenOut
from app.security.crypto import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])

# Failed sign-ins per email and per client address, in-process. The general rate limit alone would still allow
# about 170,000 password guesses a day from one address.
MAX_FAILURES = 10
FAILURE_WINDOW = 15 * 60  # seconds
_failures: dict[str, list[float]] = {}


def _recent(key: str, now: float) -> list[float]:
    times = [t for t in _failures.get(key, []) if now - t < FAILURE_WINDOW]
    if times:
        _failures[key] = times
    else:
        _failures.pop(key, None)
    return times


def _login_keys(email: str, request: Request) -> list[str]:
    return [f"email:{email}", f"ip:{request.client.host if request.client else 'anon'}"]


def _user_dict(u: User, tenant: Tenant | None) -> dict:
    return {"id": u.id, "email": u.email, "full_name": u.full_name, "role": u.role, "tenant_id": u.tenant_id,
            "tenant_name": tenant.name if tenant else None}


@router.post("/login", response_model=TokenOut)
async def login(body: LoginIn, request: Request, db: AsyncSession = DB):
    email = body.email.strip().lower()
    keys, now = _login_keys(email, request), time.monotonic()
    if any(len(_recent(k, now)) >= MAX_FAILURES for k in keys):
        raise HTTPException(429, "Too many failed sign-ins. Try again in 15 minutes.", headers={"Retry-After": "900"})
    u = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if not u or not u.is_active or not verify_password(body.password, u.password_hash):
        for k in keys:
            _failures.setdefault(k, []).append(now)
        if len(_failures) > 10_000:  # bound memory under a spray of random emails
            for k in list(_failures)[:5_000]:
                _failures.pop(k, None)
        raise HTTPException(401, "Invalid email or password")
    _failures.pop(keys[0], None)  # a correct password clears that account's count
    tenant = await db.get(Tenant, u.tenant_id) if u.tenant_id else None
    if tenant and not tenant.is_active:
        raise HTTPException(403, "Tenant is disabled")
    u.last_login_at = datetime.now(UTC)
    p = Principal(u.id, u.role, u.tenant_id, u.tenant_id)
    await audit(db, request, p, "login", "user", u.id)
    await db.commit()
    return TokenOut(access_token=create_access_token(user_id=u.id, tenant_id=u.tenant_id, role=u.role),
                    user=_user_dict(u, tenant))


@router.get("/me")
async def me(p: Principal = Depends(get_principal), db: AsyncSession = DB):
    u = await db.get(User, p.user_id)
    if not u:
        raise HTTPException(404, "User not found")
    tenant = await db.get(Tenant, u.tenant_id) if u.tenant_id else None
    return _user_dict(u, tenant)


@router.post("/change-password", status_code=204)
async def change_password(body: ChangePasswordIn, request: Request, p: Principal = Depends(get_principal),
                          db: AsyncSession = DB):
    """Change the signed-in user's own password. The user comes from the token, never from the body.

    Sessions signed in elsewhere stay valid until their token expires (JWT_EXPIRE_MINUTES).
    """
    u = await db.get(User, p.user_id)
    if not u or not u.is_active:
        raise HTTPException(404, "User not found")
    # 400, not 401: a wrong current password must not sign the user out of the dashboard.
    if not verify_password(body.current_password, u.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    if body.new_password == body.current_password:
        raise HTTPException(400, "New password must be different from the current one")
    u.password_hash = hash_password(body.new_password)
    await audit(db, request, p, "change_password", "user", u.id)
    await db.commit()
