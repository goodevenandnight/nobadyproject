"""API 路由汇总。"""

from fastapi import APIRouter

from app.api import artifacts, auth, health, jobs, tools

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(tools.router)
api_router.include_router(jobs.router)
api_router.include_router(artifacts.router)
