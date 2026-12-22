"""对象存储抽象：本地卷（开发）与 S3/MinIO（部署）。

所有写入按内容寻址：同 sha256 只存一份，API 层负责复用已有 blob 行。
"""

import asyncio
import logging
from pathlib import Path
from typing import Protocol

import boto3
from botocore.client import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.config import get_settings

logger = logging.getLogger(__name__)


class StorageProvider(Protocol):
    async def put(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> None: ...

    async def get(self, key: str) -> bytes: ...

    async def delete(self, key: str) -> None: ...

    async def ready(self) -> bool: ...

    def presigned_url(self, key: str, expires_seconds: int) -> str | None: ...


def _safe_local_path(root: Path, key: str) -> Path:
    candidate = (root / key).resolve()
    root_resolved = root.resolve()
    if root_resolved != candidate and root_resolved not in candidate.parents:
        raise ValueError(f"非法的存储键: {key}")
    return candidate


class LocalStorage:
    """单机开发/小规模部署用；对象落在 NOBADY_STORAGE_LOCAL_ROOT 下。"""

    def __init__(self, root: Path) -> None:
        self._root = root
        root.mkdir(parents=True, exist_ok=True)

    async def put(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> None:
        path = _safe_local_path(self._root, key)
        await asyncio.to_thread(self._write, path, data)

    async def get(self, key: str) -> bytes:
        path = _safe_local_path(self._root, key)
        return await asyncio.to_thread(path.read_bytes)

    async def delete(self, key: str) -> None:
        path = _safe_local_path(self._root, key)
        await asyncio.to_thread(path.unlink, True)

    async def ready(self) -> bool:
        try:
            await asyncio.to_thread(self._root.mkdir, parents=True, exist_ok=True)
            probe = self._root / ".ready"
            await asyncio.to_thread(probe.write_text, "ok", "utf-8")
            await asyncio.to_thread(probe.unlink, True)
            return True
        except OSError:
            return False

    def presigned_url(self, key: str, expires_seconds: int) -> str | None:
        return None

    @staticmethod
    def _write(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)


class S3Storage:
    def __init__(
        self,
        endpoint_url: str,
        bucket: str,
        access_key: str,
        secret_key: str,
        region: str,
        public_endpoint_url: str = "",
    ) -> None:
        self._bucket = bucket
        config = Config(signature_version="s3v4", s3={"addressing_style": "path"})
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name=region,
            config=config,
        )
        # 预签名地址由浏览器直接访问：只有配置了公网端点才生成，否则回退到后端流式转发
        self._presign_client = (
            boto3.client(
                "s3",
                endpoint_url=public_endpoint_url,
                aws_access_key_id=access_key,
                aws_secret_access_key=secret_key,
                region_name=region,
                config=config,
            )
            if public_endpoint_url
            else None
        )

    async def put(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> None:
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=self._bucket,
            Key=key,
            Body=data,
            ContentType=content_type,
        )

    async def get(self, key: str) -> bytes:
        def _read() -> bytes:
            obj = self._client.get_object(Bucket=self._bucket, Key=key)
            body: bytes = obj["Body"].read()
            return body

        return await asyncio.to_thread(_read)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._client.delete_object, Bucket=self._bucket, Key=key)

    async def ready(self) -> bool:
        try:
            await asyncio.to_thread(self._client.head_bucket, Bucket=self._bucket)
            return True
        except (BotoCoreError, ClientError) as exc:
            logger.warning("对象存储不可用: %s", exc)
            return False

    def presigned_url(self, key: str, expires_seconds: int) -> str | None:
        if self._presign_client is None:
            return None
        try:
            url: str = self._presign_client.generate_presigned_url(
                "get_object",
                Params={"Bucket": self._bucket, "Key": key},
                ExpiresIn=expires_seconds,
            )
            return url
        except (BotoCoreError, ClientError) as exc:
            logger.warning("生成签名 URL 失败: %s", exc)
            return None


_storage: StorageProvider | None = None


def get_storage() -> StorageProvider:
    global _storage
    if _storage is None:
        settings = get_settings()
        if settings.storage_backend == "s3":
            _storage = S3Storage(
                endpoint_url=settings.s3_endpoint_url,
                bucket=settings.s3_bucket,
                access_key=settings.s3_access_key,
                secret_key=settings.s3_secret_key,
                region=settings.s3_region,
                public_endpoint_url=settings.s3_public_endpoint_url,
            )
        else:
            _storage = LocalStorage(settings.storage_local_root)
    return _storage


def reset_storage() -> None:
    global _storage
    _storage = None
