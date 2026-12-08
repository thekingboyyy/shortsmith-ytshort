from functools import lru_cache
from pathlib import Path
import shutil

from .config import settings


@lru_cache
def container():
    from azure.identity import DefaultAzureCredential
    from azure.storage.blob import BlobServiceClient

    config = settings()
    if config.azure_storage_connection_string:
        service = BlobServiceClient.from_connection_string(config.azure_storage_connection_string)
    elif config.azure_storage_account_url:
        service = BlobServiceClient(config.azure_storage_account_url, credential=DefaultAzureCredential())
    else:
        raise ValueError("Set AZURE_STORAGE_ACCOUNT_URL or AZURE_STORAGE_CONNECTION_STRING.")
    # Provision a private container explicitly; do not change its access policy here.
    return service.get_container_client(config.azure_storage_container)


def local_path(key: str) -> Path:
    root = (settings().data_dir / "objects").resolve()
    path = (root / key).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Invalid storage key")
    return path


def put(key: str, source: Path, owner_id=None):
    if owner_id is not None:
        from .accounts import allocate_object
        allocate_object(key, owner_id, source.stat().st_size)
    if settings().storage_backend == "azure":
        from azure.storage.blob import ContentSettings
        mime = {".mp4": "video/mp4", ".webm": "video/webm", ".jpg": "image/jpeg"}.get(Path(key).suffix, "application/octet-stream")
        with source.open("rb") as data:
            container().upload_blob(key, data, overwrite=True, content_settings=ContentSettings(content_type=mime))
    else:
        target = local_path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def fetch(key: str, target: Path):
    if settings().storage_backend == "azure":
        with target.open("wb") as output:
            container().download_blob(key).readinto(output)
    else:
        shutil.copyfile(local_path(key), target)


def delete_job(job_id: str):
    # A job ID is a single path component, never a storage prefix supplied by a client.
    if not job_id or job_id in {".", ".."} or any(c in job_id for c in "/\\"):
        raise ValueError("Invalid job ID")
    if settings().storage_backend == "azure":
        for blob in container().list_blobs(name_starts_with=f"{job_id}/"):
            container().delete_blob(blob.name)
    else:
        path = local_path(job_id)
        if path.exists():
            shutil.rmtree(path)

    from . import db
    from .accounts import schema
    with db.connection() as connection:
        schema(connection)
        connection.execute("DELETE FROM objects WHERE key LIKE ?", (job_id + "/%",))
