"""Local identity schemas, labeled PDF parser and deterministic reviewer notes."""
from datetime import date
from typing import Literal

import pymupdf
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

class Identity(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    document_type: Literal["Passport", "Emirates ID", "Other identity document", "Unsupported document"]
    full_name: str | None = Field(max_length=200)
    document_number: str | None = Field(max_length=100)
    nationality: str | None = Field(max_length=100)
    date_of_birth: date | None
    issue_date: date | None
    expiry_date: date | None

    @field_validator("full_name", "document_number", "nationality", mode="before")
    @classmethod
    def clean(cls, value):
        if isinstance(value, str) and not value.strip():
            return None
        return value


def pdf_text(content: bytes) -> str:
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(413, "Use a PDF up to 5 MB.")
    if not content.startswith(b"%PDF-"):
        raise HTTPException(422, "Empty or invalid PDF.")
    try:
        with pymupdf.open(stream=content, filetype="pdf") as pdf:
            if pdf.needs_pass or not 1 <= len(pdf) <= 5:
                raise HTTPException(422, "Use an unlocked PDF of 1–5 pages.")
            text = "\n".join(page.get_text() for page in pdf).strip()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(422, "Cannot read this PDF.") from None
    if not text:
        raise HTTPException(422, "No selectable text found. Scanned images need OCR.")
    if len(text) > 16000:
        raise HTTPException(413, "Document exceeds 16,000 characters.")
    return text


def extract(text: str) -> Identity:
    # Only the labeled synthetic template is supported offline.
    fields = {}
    for line in text.splitlines():
        label, _, value = line.partition(":")
        field = label.strip().lower().replace(" ", "_")
        if field in Identity.model_fields:
            fields[field] = value.strip() or None
    if fields.get("document_type") not in ("Passport", "Emirates ID", "Other identity document"):
        raise HTTPException(422, "Use a labeled identity PDF or upload a passport photo.")
    try:
        identity = Identity.model_validate({k: fields.get(k) for k in Identity.model_fields})
    except ValidationError:
        raise HTTPException(422, "Invalid sample fields. Use YYYY-MM-DD dates.") from None
    return identity


def summarize(identity, checks):
    issues = checks["discrepancies"] + checks["inconsistencies"]
    if checks["missing_fields"]:
        issues.append("Missing " + ", ".join(checks["missing_fields"]))
    if checks["expired"]:
        issues.append("Document expired. Request a current replacement")
    detail = ". ".join(issues) + ". Verify the findings." if issues else "No rule violations found. Verify the original."
    return f"{identity.document_type}. {detail} Human review required."
