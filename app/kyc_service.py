from datetime import date
from unicodedata import normalize

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload

from . import ai_service
from .models import Customer, Document, KYCApplication, KYCStatus, utc_now
from .schemas import ReviewInput


def get_application(db: Session, application_id: int) -> KYCApplication:
    application = db.get(KYCApplication, application_id)
    if application is None:
        raise HTTPException(404, "KYC application not found.")
    return application


def list_applications(db: Session, status: KYCStatus | None):
    query = select(KYCApplication).options(
        joinedload(KYCApplication.customer), joinedload(KYCApplication.document)
    )
    if status:
        query = query.where(KYCApplication.status == status)
    return db.scalars(query.order_by(KYCApplication.id.desc())).all()


def transition(db: Session, application: KYCApplication, **changes):
    # Check the original status again at write time to guard against two reviewers.
    statement = update(KYCApplication).where(
        KYCApplication.id == application.id, KYCApplication.status == application.status,
        KYCApplication.document_id == application.document_id,
    ).values(**changes)
    if db.execute(statement).rowcount != 1:
        db.rollback()
        raise HTTPException(409, "Application changed. Refresh and try again.")
    db.commit()
    return application


def submit(db: Session, application_id: int):
    application = get_application(db, application_id)
    if application.status not in (KYCStatus.DRAFT, KYCStatus.MORE_INFO):
        raise HTTPException(409, "Only Draft or Additional Information Required can be submitted.")

    query = select(Document).where(Document.customer_id == application.customer_id)
    if application.status == KYCStatus.MORE_INFO:
        query = query.where(Document.uploaded_at > application.reviewed_at)
    document = db.scalar(query.order_by(Document.uploaded_at.desc(), Document.id.desc()).limit(1))
    if document is None:
        raise HTTPException(409, "Upload a new identity document before submitting.")

    return transition(
        db, application, status=KYCStatus.PENDING, document_id=document.id,
        reviewer_comments=None, reviewed_at=None, validation_results=None, ai_review_summary=None,
    )


def normalized(text):
    return " ".join(normalize("NFKC", text).casefold().split())


def validate_identity(customer, identity):
    fields = identity.model_dump()
    missing = [key.replace("_", " ") for key, value in fields.items() if value is None]
    differences, issues = [], []
    for field in ("full_name", "nationality"):
        if fields[field] and normalized(fields[field]) != normalized(getattr(customer, field)):
            differences.append(field.replace("_", " ").capitalize() + " does not match")
    birth, issued, expiry = identity.date_of_birth, identity.issue_date, identity.expiry_date
    today = date.today()
    if birth and birth != customer.date_of_birth:
        differences.append("Date of birth does not match")
    if birth and birth >= today:
        issues.append("Birth date must be in the past")
    if issued and issued > today:
        issues.append("Issue date is in the future")
    if issued and birth and issued < birth:
        issues.append("Document issued before birth")
    if issued and expiry and expiry <= issued:
        issues.append("Expiry must follow issue date")
    return {"missing_fields": missing, "discrepancies": differences, "inconsistencies": issues,
            "expired": expiry < today if expiry else None}


def process_document(db, customer_id, filename, identity, mode, replace_document_id=None,
                     existing=None):
    customer = db.get(Customer, customer_id)
    if not customer:
        raise HTTPException(404, "Customer not found.")
    application = customer.application
    if replace_document_id is not None:
        if application.status != KYCStatus.PENDING or application.document_id != replace_document_id:
            raise HTTPException(409, "The pending document changed. Refresh and check the case.")
    elif application.status not in (KYCStatus.DRAFT, KYCStatus.MORE_INFO):
        raise HTTPException(409, "Only a pending document can be explicitly replaced. Closed cases cannot be changed.")
    extracted_data = {**identity.model_dump(mode="json"), "processing_mode": mode}
    if existing:
        # Save the customer edits and the document together or roll both back.
        statement = update(Customer).where(
            Customer.id == customer_id, Customer.updated_at == existing.updated_at
        ).values(full_name=existing.full_name, date_of_birth=existing.date_of_birth,
                 nationality=existing.nationality)
        if db.execute(statement).rowcount != 1:
            db.rollback()
            raise HTTPException(409, "Customer details changed. Refresh before submitting.")
        db.refresh(customer)
        extracted_data["existing_data"] = existing.model_dump(mode="json", exclude={"updated_at"})
    checks = validate_identity(customer, identity)
    if existing:
        for field in ("document_type", "document_number", "issue_date", "expiry_date"):
            expected, actual = getattr(existing, field), getattr(identity, field)
            if expected and actual and normalized(str(expected)) != normalized(str(actual)):
                checks["discrepancies"].append(field.replace("_", " ").capitalize() + " does not match")
    checks["local_summary"] = ai_service.summarize(identity, checks)
    document = Document(
        customer_id=customer_id, file_name=filename, document_type=identity.document_type,
        document_number=identity.document_number, extracted_full_name=identity.full_name,
        extracted_nationality=identity.nationality, extracted_date_of_birth=identity.date_of_birth,
        issue_date=identity.issue_date, expiry_date=identity.expiry_date,
        extracted_data=extracted_data,
    )
    db.add(document)
    db.flush()
    return transition(db, application, status=KYCStatus.PENDING, document_id=document.id,
                      validation_results=checks, ai_review_summary=None,
                      reviewed_at=None, reviewer_comments=None)


def review(db: Session, application_id: int, data: ReviewInput):
    application = get_application(db, application_id)
    if data.expected_document_id is not None and application.document_id != data.expected_document_id:
        raise HTTPException(409, "The document was replaced. Review the latest document first.")
    if application.status != KYCStatus.PENDING or application.document_id is None:
        raise HTTPException(409, "Review requires a Pending Review application with a document.")
    return transition(
        db, application, status=data.decision, reviewer_comments=data.reviewer_comments,
        reviewed_at=utc_now(),
    )
