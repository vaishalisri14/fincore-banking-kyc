from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from .models import Customer, Document, KYCApplication, KYCStatus
from .schemas import CustomerDetails, CustomerInput, CustomerResponse, DashboardResponse


def get_customer(db: Session, customer_id: int) -> Customer:
    customer = db.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(404, "Customer not found.")
    return customer


def customer_response(customer: Customer) -> CustomerResponse:
    fields = CustomerDetails.model_validate(customer).model_dump()
    return CustomerResponse(
        **fields, application_id=customer.application.id, kyc_status=customer.application.status
    )


def list_customers(db: Session, search: str | None, status: KYCStatus | None):
    query = select(Customer).options(joinedload(Customer.application))
    if search:
        query = query.where(Customer.full_name.icontains(search.strip(), autoescape=True))
    if status:
        query = query.where(Customer.application.has(status=status))
    return [customer_response(c) for c in db.scalars(query.order_by(Customer.id.desc()))]


def save_customer(db: Session, data: CustomerInput, customer: Customer | None = None):
    if customer is None:
        customer = Customer(**data.model_dump(), application=KYCApplication())
        db.add(customer)
    else:
        identity_fields = ("full_name", "date_of_birth", "nationality")
        identity_changed = any(
            getattr(customer, key) != getattr(data, key) for key in identity_fields
        )
        if identity_changed and customer.application.status not in (
            KYCStatus.DRAFT, KYCStatus.MORE_INFO
        ):
            raise HTTPException(409, "Identity edits require Draft or Additional Information Required.")
        for field, value in data.model_dump().items():
            setattr(customer, field, value)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if db.scalar(select(Customer.id).where(Customer.email == data.email)) is not None:
            raise HTTPException(409, "This email is already registered.") from None
        raise
    return customer_response(customer)


def delete_customer(db: Session, customer_id: int):
    get_customer(db, customer_id)
    # Remove references before deleting the rows they point to.
    db.execute(delete(KYCApplication).where(KYCApplication.customer_id == customer_id))
    db.execute(delete(Document).where(Document.customer_id == customer_id))
    db.execute(delete(Customer).where(Customer.id == customer_id))
    db.commit()


def dashboard(db: Session) -> DashboardResponse:
    counts = dict.fromkeys(KYCStatus, 0)
    query = select(KYCApplication.status, func.count()).group_by(KYCApplication.status)
    for status, count in db.execute(query):
        counts[status] = count
    recent = select(Customer).options(joinedload(Customer.application)).order_by(
        Customer.created_at.desc(), Customer.id.desc()
    ).limit(5)
    return DashboardResponse(
        total_customers=db.scalar(select(func.count()).select_from(Customer)),
        status_counts=counts,
        recent_customers=[customer_response(c) for c in db.scalars(recent)],
    )
