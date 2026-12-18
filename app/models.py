from __future__ import annotations

from datetime import UTC, date, datetime
from enum import StrEnum

from sqlalchemy import JSON, Enum, ForeignKey, ForeignKeyConstraint, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utc_now() -> datetime:
    """Store all timestamps as UTC without an offset in SQLite."""
    return datetime.now(UTC).replace(tzinfo=None)


class KYCStatus(StrEnum):
    DRAFT = "Draft"
    PENDING = "Pending Review"
    APPROVED = "Approved"
    REJECTED = "Rejected"
    MORE_INFO = "Additional Information Required"


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    phone: Mapped[str] = mapped_column(String(32))
    date_of_birth: Mapped[date]
    nationality: Mapped[str] = mapped_column(String(100))
    country_of_residence: Mapped[str] = mapped_column(String(100))
    account_type: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)

    documents: Mapped[list[Document]] = relationship(back_populates="customer")
    application: Mapped[KYCApplication | None] = relationship(back_populates="customer")


class Document(Base):
    __tablename__ = "documents"
    # SQLite needs a unique pair for the two-column foreign key below.
    __table_args__ = (UniqueConstraint("customer_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    file_name: Mapped[str] = mapped_column(String(255))
    document_type: Mapped[str | None] = mapped_column(String(64))
    document_number: Mapped[str | None] = mapped_column(String(100))
    extracted_full_name: Mapped[str | None] = mapped_column(String(200))
    extracted_nationality: Mapped[str | None] = mapped_column(String(100))
    extracted_date_of_birth: Mapped[date | None]
    issue_date: Mapped[date | None]
    expiry_date: Mapped[date | None]
    extracted_data: Mapped[dict | None] = mapped_column(JSON)
    uploaded_at: Mapped[datetime] = mapped_column(default=utc_now)

    customer: Mapped[Customer] = relationship(back_populates="documents")


class KYCApplication(Base):
    __tablename__ = "kyc_applications"
    __table_args__ = (
        ForeignKeyConstraint(
            ["customer_id", "document_id"], ["documents.customer_id", "documents.id"]
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), unique=True)
    document_id: Mapped[int | None] = mapped_column()
    status: Mapped[KYCStatus] = mapped_column(
        Enum(
            KYCStatus,
            values_callable=lambda statuses: [item.value for item in statuses],
            native_enum=False,
            create_constraint=True,
        ),
        default=KYCStatus.DRAFT,
    )
    validation_results: Mapped[dict | None] = mapped_column(JSON)
    ai_review_summary: Mapped[str | None] = mapped_column(Text)
    reviewer_comments: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    reviewed_at: Mapped[datetime | None]

    customer: Mapped[Customer] = relationship(back_populates="application")
    document: Mapped[Document | None] = relationship(foreign_keys=[document_id])
