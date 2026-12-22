"""运维小工具：

python -m app.cli create-user --username admin --password 'xxx'
python -m app.cli sync-tools
"""

import argparse
import asyncio

from sqlalchemy import select

from app.bootstrap import sync_tools
from app.config import get_settings
from app.db import dispose_engine, get_session_factory
from app.log import configure_logging
from app.models import User
from app.security import hash_password


async def create_user(username: str, password: str) -> None:
    async with get_session_factory()() as session:
        user = (
            await session.execute(select(User).where(User.username == username))
        ).scalar_one_or_none()
        if user is None:
            session.add(User(username=username, password_hash=hash_password(password)))
            print(f"已创建用户 {username}")
        else:
            user.password_hash = hash_password(password)
            user.is_active = True
            print(f"已重置用户 {username} 的密码")
        await session.commit()


async def run_sync_tools() -> None:
    async with get_session_factory()() as session:
        names = await sync_tools(session, get_settings())
        await session.commit()
    print(f"已同步 {len(names)} 个工具: {', '.join(names) or '无'}")


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(prog="nobady-cli")
    sub = parser.add_subparsers(dest="command", required=True)

    p_user = sub.add_parser("create-user", help="创建或重置单用户密码")
    p_user.add_argument("--username", required=True)
    p_user.add_argument("--password", required=True)

    sub.add_parser("sync-tools", help="重新扫描 ext/ 并同步工具注册表")

    args = parser.parse_args()

    async def _run() -> None:
        try:
            if args.command == "create-user":
                await create_user(args.username, args.password)
            elif args.command == "sync-tools":
                await run_sync_tools()
        finally:
            await dispose_engine()

    asyncio.run(_run())


if __name__ == "__main__":
    main()
