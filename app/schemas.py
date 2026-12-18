from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, PastDate, field_validator

from .models import KYCStatus


class CustomerInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr = Field(max_length=254)
    phone: str = Field(min_length=1, max_length=32)
    date_of_birth: PastDate
    nationality: str = Field(min_length=1, max_length=100)
    country_of_residence: str = Field(min_length=1, max_length=100)
    account_type: Literal["Savings", "Current"]

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()


class CustomerDetails(CustomerInput):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime
    updated_at: datetime


class CustomerResponse(CustomerDetails):
    application_id: int
    kyc_status: KYCStatus


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    customer_id: int
    file_name: str
    document_type: str | None
    document_number: str | None
    extracted_full_name: str | None
    extracted_nationality: str | None
    extracted_date_of_birth: date | None
    issue_date: date | None
    expiry_date: date | None
    extracted_data: dict | None
    uploaded_at: datetime


class ApplicationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    customer_id: int
    customer: CustomerDetails
    document_id: int | None
    document: DocumentResponse | None
    status: KYCStatus
    validation_results: dict | None
    ai_review_summary: str | None
    reviewer_comments: str | None
    created_at: datetime
    reviewed_at: datetime | None


class ExistingIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    full_name: str = Field(min_length=1, max_length=200)
    date_of_birth: PastDate
    nationality: str = Field(min_length=1, max_length=100)
    document_type: str | None = Field(default=None, max_length=64)
    document_number: str | None = Field(default=None, max_length=100)
    issue_date: date | None = None
    expiry_date: date | None = None
    updated_at: datetime


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_document_id: int | None = None
    decision: Literal[KYCStatus.APPROVED, KYCStatus.REJECTED, KYCStatus.MORE_INFO]
    reviewer_comments: str | None = Field(default=None, max_length=2000)


class DashboardResponse(BaseModel):
    total_customers: int
    status_counts: dict[KYCStatus, int]
    recent_customers: list[CustomerResponse]
