import hmac
import json
import re
from collections.abc import Mapping as MappingABC
from datetime import timedelta
from typing import Any, Mapping, Tuple
from uuid import uuid4

from app.upload_utils import get_upload_mime_type, has_pdf_header

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_UPLOAD_ITEMS = 10
ALLOWED_CONTENT_TYPES = {
    "application/pdf",
    "image/jpeg",
    "image/png",
    "image/webp",
}
CONTENT_TYPES_BY_EXTENSION = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


class GCSConfigurationError(RuntimeError):
    pass


def get_upload_pin(secrets: Mapping[str, Any]) -> str:
    try:
        pin = str(secrets["GCS_UPLOAD_PIN"])
    except (KeyError, FileNotFoundError) as exc:
        raise GCSConfigurationError(
            "Set GCS_UPLOAD_PIN in Streamlit Secrets to protect direct uploads."
        ) from exc

    if len(pin) < 32:
        raise GCSConfigurationError(
            "GCS_UPLOAD_PIN must be a randomly generated secret with at least 32 characters."
        )
    return pin


def verify_upload_pin(candidate: str, expected: str) -> bool:
    return isinstance(candidate, str) and hmac.compare_digest(candidate, expected)


def parse_service_account_info(secret_value: Any) -> dict[str, Any]:
    if isinstance(secret_value, MappingABC):
        service_account_info = dict(secret_value)
    elif isinstance(secret_value, str):
        try:
            service_account_info = json.loads(secret_value)
        except json.JSONDecodeError as exc:
            raise GCSConfigurationError(
                "GCS_SERVICE_ACCOUNT_JSON must be a TOML table or valid JSON string."
            ) from exc
    else:
        raise GCSConfigurationError(
            "GCS_SERVICE_ACCOUNT_JSON must be a TOML table or valid JSON string."
        )

    if not isinstance(service_account_info, dict):
        raise GCSConfigurationError(
            "GCS_SERVICE_ACCOUNT_JSON must contain a service-account JSON object."
        )
    return service_account_info


def get_gcs_bucket(secrets: Mapping[str, Any]) -> Any:
    try:
        bucket_name = str(secrets["GCS_BUCKET_NAME"]).strip()
        service_account_secret = secrets["GCS_SERVICE_ACCOUNT_JSON"]
    except (KeyError, FileNotFoundError) as exc:
        raise GCSConfigurationError(
            "Set GCS_BUCKET_NAME and GCS_SERVICE_ACCOUNT_JSON in Streamlit Secrets."
        ) from exc

    if not bucket_name:
        raise GCSConfigurationError(
            "Set GCS_BUCKET_NAME and GCS_SERVICE_ACCOUNT_JSON in Streamlit Secrets."
        )

    service_account_info = parse_service_account_info(service_account_secret)

    from google.cloud import storage
    from google.oauth2 import service_account

    try:
        credentials = service_account.Credentials.from_service_account_info(
            service_account_info
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise GCSConfigurationError(
            "GCS_SERVICE_ACCOUNT_JSON is not a valid service-account credential."
        ) from exc
    client = storage.Client(
        project=credentials.project_id,
        credentials=credentials,
    )
    return client.bucket(bucket_name)


def normalize_upload_content_type(name: str, declared_type: str) -> str:
    normalized_type = (declared_type or "").split(";", 1)[0].strip().lower()
    extension = name.lower().rsplit(".", 1)
    extension_type = (
        CONTENT_TYPES_BY_EXTENSION.get(f".{extension[-1]}")
        if len(extension) > 1
        else None
    )

    if normalized_type in {"application/pdf", "application/x-pdf"}:
        return "application/pdf"
    if extension_type == "application/pdf":
        return "application/pdf"
    if normalized_type in ALLOWED_CONTENT_TYPES:
        return normalized_type
    if extension_type:
        return extension_type
    raise ValueError("Choose a PDF, PNG, JPG, JPEG, or WEBP file.")


def parse_server_fallback_payload(
    payload: bytes,
) -> Tuple[str, str, dict[str, Any], bytes]:
    header, separator, file_bytes = payload.partition(b"\n")
    if not separator or not file_bytes or len(header) > 2048:
        raise ValueError("Could not read the fallback upload payload.")
    try:
        metadata = json.loads(header.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Could not verify the fallback upload request.") from exc
    if not isinstance(metadata, dict):
        raise ValueError("Could not verify the fallback upload request.")
    request_id = metadata.get("request_id")
    upload_id = metadata.get("upload_id")
    if (
        not isinstance(request_id, str)
        or not isinstance(upload_id, str)
        or not request_id
        or not upload_id
        or len(request_id) > 100
        or len(upload_id) > 100
    ):
        raise ValueError("Could not verify the fallback upload request.")
    return request_id, upload_id, metadata, file_bytes


def create_upload_ticket(
    bucket: Any,
    request_id: str,
    name: str,
    declared_type: str,
    size: int,
) -> dict[str, Any]:
    if not isinstance(request_id, str) or not request_id or len(request_id) > 100:
        raise ValueError("Could not start the upload. Please select the file again.")
    if not isinstance(name, str) or not isinstance(declared_type, str):
        raise ValueError("Could not read this file. Please select it again.")
    if (
        isinstance(size, bool)
        or not isinstance(size, int)
        or size < 1
        or size > MAX_UPLOAD_BYTES
    ):
        raise ValueError("Each file must be between 1 byte and 20 MB.")

    content_type = normalize_upload_content_type(name, declared_type)
    basename = name.replace("\\", "/").rsplit("/", 1)[-1]
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", basename).strip("._") or "upload"
    object_name = f"temporary/{uuid4().hex}/{safe_name}"
    policy = bucket.client.generate_signed_post_policy_v4(
        bucket.name,
        object_name,
        expiration=timedelta(minutes=10),
        conditions=[["content-length-range", 1, MAX_UPLOAD_BYTES]],
        fields={
            "Content-Type": content_type,
        },
    )
    return {
        "request_id": request_id,
        "upload_id": uuid4().hex,
        "object_name": object_name,
        "content_type": content_type,
        "name": safe_name,
        "url": policy["url"],
        "fields": policy["fields"],
    }


def upload_server_fallback(
    bucket: Any,
    ticket: Mapping[str, Any],
    data: bytes,
) -> dict[str, Any]:
    from google.api_core.exceptions import GoogleAPIError

    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("The fallback file must be between 1 byte and 20 MB.")

    mime_type = get_upload_mime_type(
        ticket["name"],
        ticket["content_type"],
        data,
    )
    if mime_type == "application/pdf" and not has_pdf_header(data):
        raise ValueError("The selected file does not contain a valid PDF header.")
    if mime_type not in ALLOWED_CONTENT_TYPES:
        raise ValueError("The uploaded file type is not supported.")

    object_name = (
        f"temporary/{uuid4().hex}/server-fallback/{ticket['name']}"
    )
    blob = bucket.blob(object_name)
    try:
        blob.upload_from_string(
            data,
            content_type=mime_type,
            if_generation_match=0,
        )
    except GoogleAPIError as exc:
        raise GCSOperationError(
            "The server could not forward the file to Cloud Storage."
        ) from exc

    fallback_ticket = dict(ticket)
    fallback_ticket["object_name"] = object_name
    fallback_ticket["content_type"] = mime_type
    return fallback_ticket


def download_and_delete_upload(
    bucket: Any,
    ticket: Mapping[str, Any],
) -> Tuple[bytes, str]:
    from google.api_core.exceptions import GoogleAPIError

    blob = bucket.blob(ticket["object_name"])
    try:
        blob.reload()
    except GoogleAPIError as exc:
        raise GCSOperationError("Could not verify the uploaded file in Cloud Storage.") from exc
    if blob.size is None or blob.size < 1 or blob.size > MAX_UPLOAD_BYTES:
        try:
            blob.delete()
        except GoogleAPIError as exc:
            raise GCSOperationError(
                "The uploaded file exceeded 20 MB and could not be removed."
            ) from exc
        raise ValueError("The uploaded file must be between 1 byte and 20 MB.")

    try:
        data = blob.download_as_bytes()
    except GoogleAPIError as exc:
        raise GCSOperationError("Could not read the uploaded file from Cloud Storage.") from exc
    mime_type = get_upload_mime_type(
        ticket["name"],
        blob.content_type or ticket["content_type"],
        data,
    )
    if mime_type == "application/pdf" and not has_pdf_header(data):
        try:
            blob.delete()
        except GoogleAPIError as exc:
            raise GCSOperationError(
                "The invalid PDF could not be removed from Cloud Storage."
            ) from exc
        raise ValueError("The selected file does not contain a valid PDF header.")
    if mime_type not in ALLOWED_CONTENT_TYPES:
        try:
            blob.delete()
        except GoogleAPIError as exc:
            raise GCSOperationError(
                "The unsupported file could not be removed from Cloud Storage."
            ) from exc
        raise ValueError("The uploaded file type is not supported.")

    try:
        blob.delete()
    except GoogleAPIError as exc:
        raise GCSOperationError(
            "Could not remove the temporary file from Cloud Storage."
        ) from exc
    return data, mime_type


class GCSOperationError(RuntimeError):
    pass
