"""请求依赖：会话 Cookie 校验。"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Request
from sqlalchemy import select

from app.config import get_settings
from app.db import get_session_factory
from app.errors import UnauthorizedError
from app.models import User, UserSession
from app.security import token_digest


@dataclass(frozen=True)
class Principal:
    id: uuid.UUID
    username: str


async def get_current_principal(request: Request) -> Principal:
    settings = get_settings()
    token = request.cookies.get(settings.session_cookie)
    if not token:
        raise UnauthorizedError()

    digest = token_digest(token)
    async with get_session_factory()() as session:
        row = (
            await session.execute(
                select(User.id, User.username, UserSession.expires_at)
                .join(UserSession, UserSession.user_id == User.id)
                .where(UserSession.token_hash == digest, User.is_active.is_(True))
            )
        ).first()

    if row is None:
        raise UnauthorizedError()

    expires_at = row.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= datetime.now(UTC):
        raise UnauthorizedError()

    return Principal(id=row.id, username=row.username)
