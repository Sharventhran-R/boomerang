import logging
import uuid
from typing import Any

import aioboto3
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException, UploadFile, status

from app.core.config import settings
from app.core.metrics import metrics
from app.services.image_security import (
    read_bounded_file_bytes,
    validate_and_sanitize_image,
)

logger = logging.getLogger(__name__)
session = aioboto3.Session()


def _log_storage_error(operation: str, exc: Exception) -> None:
    """Log sanitized storage failure diagnostics without secrets or URLs."""
    exc_type = type(exc).__name__
    if isinstance(exc, ClientError):
        error_info = exc.response.get("Error", {})
        meta_info = exc.response.get("ResponseMetadata", {})
        error_code = str(error_info.get("Code") or "unknown")
        http_status = meta_info.get("HTTPStatusCode")
        logger.warning(
            "S3 storage %s failed: error_type=%s error_code=%s status=%s bucket=%s",
            operation,
            exc_type,
            error_code,
            http_status,
            settings.S3_BUCKET_NAME,
        )
        return

    logger.warning(
        "S3 storage %s failed: error_type=%s bucket=%s",
        operation,
        exc_type,
        settings.S3_BUCKET_NAME,
    )


def get_s3_client() -> Any:
    return session.client(
        "s3",
        endpoint_url=settings.S3_ENDPOINT_URL,
        aws_access_key_id=settings.S3_ACCESS_KEY,
        aws_secret_access_key=settings.S3_SECRET_KEY,
        region_name=settings.S3_REGION_NAME,
    )


async def init_bucket() -> None:
    async with get_s3_client() as s3:
        try:
            await s3.head_bucket(Bucket=settings.S3_BUCKET_NAME)
        except ClientError as exc:
            error_code = str(exc.response.get("Error", {}).get("Code") or "")
            if error_code not in ("404", "NoSuchBucket", "NotFound"):
                _log_storage_error("head_bucket", exc)
            try:
                await s3.create_bucket(Bucket=settings.S3_BUCKET_NAME)
            except ClientError as create_exc:
                create_code = str(
                    create_exc.response.get("Error", {}).get("Code") or ""
                )
                if create_code not in (
                    "BucketAlreadyOwnedByYou",
                    "BucketAlreadyExists",
                ):
                    _log_storage_error("create_bucket", create_exc)
            except BotoCoreError as create_exc:
                _log_storage_error("create_bucket", create_exc)
        except BotoCoreError as exc:
            _log_storage_error("head_bucket", exc)


async def upload_image_to_s3(
    report_id: uuid.UUID, file: UploadFile
) -> tuple[str, int, str]:
    """Validates, sanitizes, and persists an image to S3.

    Enforces file signature verification, dimension bounding, decompression
    bomb defenses, and complete EXIF/GPS metadata stripping.

    Returns:
        tuple of (object_key, file_size, content_type)
    """
    # 1. Read in bounded chunks to prevent RAM exhaustion
    raw_bytes = await read_bounded_file_bytes(
        file=file, max_size_bytes=settings.IMAGE_MAX_FILE_SIZE_BYTES
    )

    # 2. Validate signatures and re-encode to clean, metadata-free buffer
    sanitized_bytes, content_type, extension, file_size = validate_and_sanitize_image(
        raw_bytes
    )

    # 3. Server-authoritative object key (path traversal immune)
    object_key = f"reports/{report_id}/{uuid.uuid4()}.{extension}"

    # 4. Upload sanitized buffer to private S3 bucket
    try:
        async with get_s3_client() as s3:
            await s3.put_object(
                Bucket=settings.S3_BUCKET_NAME,
                Key=object_key,
                Body=sanitized_bytes,
                ContentType=content_type,
            )
    except (ClientError, BotoCoreError) as exc:
        _log_storage_error("upload", exc)
        metrics.inc_counter(
            "boomerang_storage_errors_total",
            labels={"operation": "upload"},
            help_text="Total S3/R2 storage operation failures",
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Storage service temporarily unavailable while uploading image.",
        ) from exc

    return object_key, file_size, content_type


async def get_image_from_s3(object_key: str) -> tuple[bytes, str]:
    """Retrieves an image object from S3.

    Enforces path validation to defend against path traversal.
    """
    if not object_key.startswith("reports/") or ".." in object_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid image object key.",
        )

    try:
        async with get_s3_client() as s3:
            response = await s3.get_object(
                Bucket=settings.S3_BUCKET_NAME,
                Key=object_key,
            )
            content_type = response.get("ContentType", "application/octet-stream")
            body_bytes = await response["Body"].read()
            return body_bytes, content_type
    except ClientError as exc:
        error_code = exc.response.get("Error", {}).get("Code", "")
        if error_code in ("NoSuchKey", "404"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Image not found in storage.",
            ) from exc
        _log_storage_error("get", exc)
        metrics.inc_counter(
            "boomerang_storage_errors_total",
            labels={"operation": "get"},
            help_text="Total S3/R2 storage operation failures",
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Storage service error while retrieving image.",
        ) from exc
    except BotoCoreError as exc:
        _log_storage_error("get", exc)
        metrics.inc_counter(
            "boomerang_storage_errors_total",
            labels={"operation": "get"},
            help_text="Total S3/R2 storage operation failures",
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Storage service unavailable while retrieving image.",
        ) from exc


async def delete_image_from_s3(object_key: str) -> None:
    """Deletes an image object from S3 idempotently.

    Enforces path validation to prevent arbitrary bucket deletions.
    Missing keys (NoSuchKey / 404) are treated as already deleted so duplicate
    and retried cleanup events succeed idempotently. Transient errors propagate.
    """
    if not object_key.startswith("reports/") or ".." in object_key:
        return

    async with get_s3_client() as s3:
        try:
            await s3.delete_object(Bucket=settings.S3_BUCKET_NAME, Key=object_key)
        except ClientError as exc:
            error_code = exc.response.get("Error", {}).get("Code", "")
            if error_code in ("NoSuchKey", "404"):
                return
            _log_storage_error("delete", exc)
            metrics.inc_counter(
                "boomerang_storage_errors_total",
                labels={"operation": "delete"},
                help_text="Total S3/R2 storage operation failures",
            )
            raise
        except BotoCoreError as exc:
            _log_storage_error("delete", exc)
            metrics.inc_counter(
                "boomerang_storage_errors_total",
                labels={"operation": "delete"},
                help_text="Total S3/R2 storage operation failures",
            )
            raise
