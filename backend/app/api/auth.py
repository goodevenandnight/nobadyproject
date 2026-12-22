"""认证接口：单用户登录 / 登出 / 当前用户。"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.deps import Principal, get_current_principal
from app.errors import AppError, UnauthorizedError
from app.models import User, UserSession
from app.schemas import LoginRequest, UserOut
from app.security import new_session_token, token_digest, verify_password
from app.services import audit
from app.services.throttle import get_login_throttle

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        settings.session_cookie,
        token,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


@router.post("/login", response_model=UserOut)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> User:
    settings = get_settings()
    ip = _client_ip(request)
    throttle = get_login_throttle()
    if not throttle.allow(ip):
        raise AppError(429, "too_many_attempts", "登录失败次数过多，请稍后再试")

    user = (
        await session.execute(select(User).where(User.username == payload.username))
    ).scalar_one_or_none()
    if (
        user is None
        or not user.is_active
        or not verify_password(user.password_hash, payload.password)
    ):
        throttle.register_failure(ip)
        audit.record(
            session,
            actor=payload.username,
            action="auth.login_failed",
            target_type="user",
            ip=ip,
        )
        await session.commit()
        raise UnauthorizedError("用户名或密码错误")

    throttle.reset(ip)
    token = new_session_token()
    session.add(
        UserSession(
            user_id=user.id,
            token_hash=token_digest(token),
            expires_at=datetime.now(UTC) + timedelta(seconds=settings.session_ttl_seconds),
            ip=ip,
            user_agent=request.headers.get("user-agent", "")[:255] or None,
        )
    )
    audit.record(
        session,
        actor=user.username,
        action="auth.login",
        target_type="user",
        target_id=str(user.id),
        ip=ip,
    )
    await session.commit()
    _set_session_cookie(response, token)
    return user


@router.post("/logout", status_code=204)
async def logout(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    settings = get_settings()
    token = request.cookies.get(settings.session_cookie)
    if token:
        row = (
            await session.execute(
                select(UserSession).where(UserSession.token_hash == token_digest(token))
            )
        ).scalar_one_or_none()
        if row is not None:
            await session.delete(row)
            await session.commit()
    response.delete_cookie(settings.session_cookie, path="/")
    return Response(status_code=204)


@router.get("/me", response_model=UserOut)
async def me(
    principal: Annotated[Principal, Depends(get_current_principal)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> User:
    user = await session.get(User, principal.id)
    if user is None:
        raise UnauthorizedError()
    return user
