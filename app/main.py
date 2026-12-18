from contextlib import asynccontextmanager

from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Form, Request, HTTPException, UploadFile
from pydantic import ValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from . import ai_service, crud, kyc_service, passport_ocr, schemas
from .database import Base, engine, get_db
from .models import Document, KYCStatus

DB = Annotated[Session, Depends(get_db)]


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    yield
    engine.dispose()

app = FastAPI(
    title="FinCore — AI Banking & Compliance Portal", version="0.6.3", lifespan=lifespan
)


@app.get("/")
def application_info() -> dict[str, str]:
    return {"name": app.title, "version": app.version}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.exception_handler(SQLAlchemyError)
async def database_error(request: Request, exc: SQLAlchemyError):
    return JSONResponse(status_code=500, content={"detail": "Database operation failed."})


@app.post("/customers", status_code=201, tags=["Customers"])
def register_customer(data: schemas.CustomerInput, db: DB) -> schemas.CustomerResponse:
    return crud.save_customer(db, data)


@app.get("/customers", tags=["Customers"])
def customers(
    db: DB, search: str | None = None, status: KYCStatus | None = None
) -> list[schemas.CustomerResponse]:
    return crud.list_customers(db, search, status)


@app.get("/customers/{customer_id}", tags=["Customers"])
def customer_details(customer_id: int, db: DB) -> schemas.CustomerResponse:
    return crud.customer_response(crud.get_customer(db, customer_id))


@app.put("/customers/{customer_id}", tags=["Customers"])
def update_customer(
    customer_id: int, data: schemas.CustomerInput, db: DB
) -> schemas.CustomerResponse:
    return crud.save_customer(db, data, crud.get_customer(db, customer_id))


@app.delete("/customers/{customer_id}", status_code=204, tags=["Customers"])
def remove_customer(customer_id: int, db: DB):
    crud.delete_customer(db, customer_id)


def read_upload(file: UploadFile):
    content = file.file.read(5 * 1024 * 1024 + 1)
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(413, "Upload a file no larger than 5 MB.")
    filename = (file.filename or "").lower()
    if filename.endswith(".pdf") and file.content_type == "application/pdf":
        return ai_service.extract(ai_service.pdf_text(content)), "template", "identity.pdf"
    if filename.endswith((".jpg", ".jpeg", ".webp")) and file.content_type in (
        "image/jpeg", "image/webp", "image/jpg", "application/octet-stream"
    ):
        return passport_ocr.extract_passport(content), "local_ocr", "passport-image"
    raise HTTPException(415, "Use a JPEG or WebP passport photo or a labeled PDF.")


@app.post("/documents/preview", tags=["Documents"])
def preview_document(file: UploadFile) -> ai_service.Identity:
    identity, _, _ = read_upload(file)
    return identity


@app.post("/customers/{customer_id}/documents", tags=["Documents"], status_code=201)
def upload_document(customer_id: int, file: UploadFile, db: DB,
                    mode: Literal["local", "demo"] = "local",
                    replace_document_id: int | None = None,
                    existing_data: Annotated[str | None, Form(max_length=8192)] = None,
                    reviewed_fields: Annotated[str | None, Form()] = None
                    ) -> schemas.ApplicationResponse:
    if reviewed_fields is not None:
        raise HTTPException(422, "Extracted data is read-only. Refresh the portal to edit existing data.")
    existing = None
    if existing_data is not None:
        try:
            existing = schemas.ExistingIdentity.model_validate_json(existing_data, strict=True)
        except ValidationError:
            raise HTTPException(422, "Check the existing name, nationality and dates.") from None
    identity, method, label = read_upload(file)
    return kyc_service.process_document(db, customer_id, label, identity, method, replace_document_id,
                                        existing=existing)


@app.get("/customers/{customer_id}/documents", tags=["Documents"])
def documents(customer_id: int, db: DB) -> list[schemas.DocumentResponse]:
    crud.get_customer(db, customer_id)
    query = select(Document).where(Document.customer_id == customer_id)
    return db.scalars(query.order_by(Document.id.desc())).all()


@app.get("/kyc/applications", tags=["KYC"])
def applications(db: DB, status: KYCStatus | None = None) -> list[schemas.ApplicationResponse]:
    return kyc_service.list_applications(db, status)


@app.get("/kyc/applications/{application_id}", tags=["KYC"])
def application_details(application_id: int, db: DB) -> schemas.ApplicationResponse:
    return kyc_service.get_application(db, application_id)


@app.post("/kyc/applications/{application_id}/submit", tags=["KYC"])
def submit(application_id: int, db: DB) -> schemas.ApplicationResponse:
    return kyc_service.submit(db, application_id)


@app.patch("/kyc/applications/{application_id}/review", tags=["KYC"])
def review(
    application_id: int, data: schemas.ReviewInput, db: DB
) -> schemas.ApplicationResponse:
    return kyc_service.review(db, application_id, data)


@app.get("/dashboard/summary", tags=["Dashboard"])
def dashboard(db: DB) -> schemas.DashboardResponse:
    return crud.dashboard(db)
