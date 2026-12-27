from typing import Optional


def get_upload_mime_type(
    name: str,
    declared_type: Optional[str],
    data: bytes,
) -> str:
    normalized_type = (declared_type or "").split(";", 1)[0].strip().lower()
    if (
        name.lower().endswith(".pdf")
        or normalized_type == "application/pdf"
        or b"%PDF-" in data[:1024]
    ):
        return "application/pdf"
    return declared_type or "image/jpeg"


def has_pdf_header(data: bytes) -> bool:
    return b"%PDF-" in data[:1024]
