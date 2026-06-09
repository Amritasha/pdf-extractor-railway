import io
import os
from abc import ABC, abstractmethod
from datetime import datetime
from pathlib import Path


class StorageBackend(ABC):
    @abstractmethod
    def save(self, filename: str, data: bytes, content_type: str) -> str:
        """Save file and return a download URL/path."""

    @abstractmethod
    def list(self) -> list[dict]:
        """Return list of {name, size, created_at, url}."""

    @abstractmethod
    def get(self, filename: str) -> tuple[bytes, str]:
        """Return (data, content_type)."""


class LocalStorage(StorageBackend):
    def __init__(self):
        self.root = Path(os.getenv("LOCAL_STORAGE_PATH", "/data/extractions"))
        self.root.mkdir(parents=True, exist_ok=True)

    def save(self, filename: str, data: bytes, content_type: str) -> str:
        dest = self.root / filename
        dest.write_bytes(data)
        return f"/files/{filename}"

    def list(self) -> list[dict]:
        files = []
        for f in sorted(self.root.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
            if f.is_file():
                stat = f.stat()
                files.append({
                    "name": f.name,
                    "size": stat.st_size,
                    "created_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                    "url": f"/files/{f.name}",
                })
        return files

    def get(self, filename: str) -> tuple[bytes, str]:
        path = self.root / filename
        if not path.exists() or not path.is_relative_to(self.root):
            raise FileNotFoundError(filename)
        ext = path.suffix.lower()
        ct = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" if ext == ".xlsx" else "text/csv"
        return path.read_bytes(), ct


class S3Storage(StorageBackend):
    def __init__(self):
        import boto3
        self.bucket = os.environ["S3_BUCKET"]
        self.client = boto3.client(
            "s3",
            endpoint_url=os.getenv("S3_ENDPOINT_URL"),       # set for R2/MinIO
            aws_access_key_id=os.environ["S3_ACCESS_KEY"],
            aws_secret_access_key=os.environ["S3_SECRET_KEY"],
            region_name=os.getenv("S3_REGION", "auto"),
        )
        self.public_url_base = os.getenv("S3_PUBLIC_URL", "").rstrip("/")

    def save(self, filename: str, data: bytes, content_type: str) -> str:
        self.client.put_object(
            Bucket=self.bucket,
            Key=filename,
            Body=data,
            ContentType=content_type,
        )
        if self.public_url_base:
            return f"{self.public_url_base}/{filename}"
        return f"/files/{filename}"  # proxy through app

    def list(self) -> list[dict]:
        resp = self.client.list_objects_v2(Bucket=self.bucket)
        files = []
        for obj in sorted(resp.get("Contents", []), key=lambda x: x["LastModified"], reverse=True):
            files.append({
                "name": obj["Key"],
                "size": obj["Size"],
                "created_at": obj["LastModified"].strftime("%Y-%m-%d %H:%M"),
                "url": f"{self.public_url_base}/{obj['Key']}" if self.public_url_base else f"/files/{obj['Key']}",
            })
        return files

    def get(self, filename: str) -> tuple[bytes, str]:
        resp = self.client.get_object(Bucket=self.bucket, Key=filename)
        return resp["Body"].read(), resp["ContentType"]


def get_storage() -> StorageBackend:
    backend = os.getenv("STORAGE_BACKEND", "local").lower()
    if backend == "s3":
        return S3Storage()
    return LocalStorage()
