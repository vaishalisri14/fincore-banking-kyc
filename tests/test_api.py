from pathlib import Path


import pytest
import pymupdf
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, enable_foreign_keys, get_db
from app.main import app
from app import ai_service
from app.models import Document, KYCApplication

CUSTOMER = {
    "full_name": "Arjun Kumar",
    "email": "Arjun@example.com",
    "phone": "+971500000000",
    "date_of_birth": "1998-05-15",
    "nationality": "Indian",
    "country_of_residence": "UAE",
    "account_type": "Savings",
}


@pytest.fixture
def api():
    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    event.listen(engine, "connect", enable_foreign_keys)
    Base.metadata.create_all(engine)

    def test_db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = test_db
    try:
        # Skip the normal startup hook so tests never open fincore.db.
        yield TestClient(app), engine
    finally:
        app.dependency_overrides.pop(get_db)
        engine.dispose()


def test_customer_crud(api):
    client, _ = api
    response = client.post("/customers", json=CUSTOMER)
    assert response.status_code == 201
    assert response.json()["kyc_status"] == "Draft"
    assert client.post("/customers", json={**CUSTOMER, "email": "arjun@example.com"}).status_code == 409
    assert len(client.get("/kyc/applications").json()) == 1
    assert client.get("/customers/999").status_code == 404
    assert client.get("/kyc/applications/999").status_code == 404
    assert client.get("/customers/1").json()["email"] == "arjun@example.com"
    updated = {**CUSTOMER, "full_name": "Demo Kumar"}
    assert client.put("/customers/1", json=updated).status_code == 200
    assert len(client.get("/customers?search=DEMO&status=Draft").json()) == 1
    assert client.get("/customers?search=arjun").json() == []
    assert client.get("/customers?status=Approved").json() == []
    assert client.get("/dashboard/summary").json()["recent_customers"][0]["full_name"] == "Demo Kumar"


@pytest.mark.parametrize("changes", [
    {"full_name": " "}, {"email": "bad"}, {"date_of_birth": "2100-01-01"},
    {"account_type": "Invalid"}, {"status": "Approved"}, {"phone": None},
])
def test_validation(api, changes):
    client, _ = api
    assert client.post("/customers", json={**CUSTOMER, **changes}).status_code == 422
    assert client.post("/customers", json={}).status_code == 422
    assert client.get("/dashboard/summary").json()["total_customers"] == 0


@pytest.mark.parametrize("decision", ["Approved", "Rejected"])
def test_workflow(api, decision):
    client, engine = api
    client.post("/customers", json=CUSTOMER)
    path = "/kyc/applications/1"
    review = {"decision": decision, "reviewer_comments": "Manual check"}
    assert client.patch(path + "/review", json=review).status_code == 409
    assert client.post(path + "/submit").status_code == 409

    for index in (1, 2):
        with Session(engine) as db:
            db.add(Document(customer_id=1, file_name=f"demo{index}.pdf"))
            db.commit()
        assert client.post(path + "/submit").json()["status"] == "Pending Review"
        assert client.post(path + "/submit").status_code == 409
        assert client.get(path).json()["document_id"] == index
        if index == 1:
            more = {"decision": "Additional Information Required"}
            assert client.patch(path + "/review", json=more).status_code == 200
            assert client.post(path + "/submit").status_code == 409

    assert client.patch(path + "/review", json={"decision": "Draft"}).status_code == 422
    assert client.patch(path + "/review", json=review).status_code == 200
    result = client.get(path).json()
    assert result["reviewed_at"] and result["reviewer_comments"] == "Manual check"
    assert client.put("/customers/1", json={**CUSTOMER, "full_name": "Other"}).status_code == 409
    assert client.put("/customers/1", json={**CUSTOMER, "phone": "1234567"}).status_code == 200
    assert client.patch(path + "/review", json=review).status_code == 409
    assert client.post(path + "/submit").status_code == 409
    assert len(client.get("/customers/1/documents").json()) == 2
    summary = client.get("/dashboard/summary").json()
    assert summary["status_counts"][decision] == 1
    assert len(summary["status_counts"]) == 5
    assert client.delete("/customers/1").status_code == 204
    assert client.get("/customers/1").status_code == 404
    with Session(engine) as db:
        assert db.scalar(select(Document)) is None
        assert db.scalar(select(KYCApplication)) is None


SAMPLES = Path(__file__).resolve().parents[1] / "sample_documents"


def upload(client, content, mode="demo", mime="application/pdf"):
    return client.post("/customers/1/documents", params={"mode": mode},
                       files={"file": ("sample.pdf", content, mime)})


@pytest.mark.parametrize("sample,mismatch,expired", [
    ("01-matching", False, False), ("02-mismatch", True, False), ("03-expired", False, True)
])
def test_pdf_workflow(api, sample, mismatch, expired):
    client, _ = api
    client.post("/customers", json=CUSTOMER)
    data = (SAMPLES / (sample + ".pdf")).read_bytes()
    result = upload(client, data)
    assert result.status_code == 201
    case = result.json()
    checks = case["validation_results"]
    assert case["status"] == "Pending Review" and case["reviewed_at"] is None
    assert case["ai_review_summary"] is None and checks["local_summary"]
    assert bool(checks["discrepancies"]) == mismatch and checks["expired"] == expired
    assert not checks["missing_fields"] and not checks["inconsistencies"]
    assert upload(client, data).status_code == 409
    path = "/kyc/applications/1/review"
    assert client.patch(path, json={"decision": "Additional Information Required"}).status_code == 200
    replacement = upload(client, (SAMPLES / "01-matching.pdf").read_bytes()).json()
    assert replacement["document_id"] != case["document_id"]
    assert replacement["validation_results"]["expired"] is False
    assert client.patch(path, json={"decision": "Approved"}).status_code == 200


def test_missing_and_invalid_pdfs(api):
    client, _ = api
    client.post("/customers", json=CUSTOMER)
    assert upload(client, b"bad", mime="text/plain").status_code == 415
    assert upload(client, b"").status_code == 422
    assert upload(client, b"%PDF-corrupt").status_code == 422
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        assert upload(client, pdf.tobytes()).status_code == 422
        page.insert_text((40, 40), "Unrelated content")
        assert upload(client, pdf.tobytes()).status_code == 422
        page.insert_text((40, 70), "Document type: Emirates ID\nFull name: ARJUN    Kumar\n"
                         "Issue date: 2022-01-01\nExpiry date: 2021-01-01")
        case = upload(client, pdf.tobytes()).json()
    assert case["document"]["document_number"] is None
    checks = case["validation_results"]
    assert not checks["discrepancies"] and "nationality" in checks["missing_fields"]
    assert checks["inconsistencies"]


def test_local_preview_and_submit(api, monkeypatch):
    from app import passport_ocr
    client, _ = api
    identity = ai_service.extract(ai_service.pdf_text((SAMPLES / "01-matching.pdf").read_bytes()))
    monkeypatch.setattr(passport_ocr, "extract_passport", lambda image: identity)
    files = {"file": ("private-name.jpg", b"mock", "image/jpeg")}
    assert client.post("/documents/preview", files=files).json()["document_type"] == "Passport"
    assert client.get("/customers").json() == []
    client.post("/customers", json=CUSTOMER)
    url = "/customers/1/documents"
    assert client.post(url + "?mode=cloud", files=files).status_code == 422
    case = client.post(url, files=files).json()
    assert case["document"]["file_name"] == "passport-image"
    assert case["status"] == "Pending Review"
    assert case["ai_review_summary"] is None


def test_passport_checks(api):
    from app.passport_ocr import checked_line
    # ICAO specimen, never a user file.
    row = "L898902C36UTO7408122F1204159ZE184226B<<<<<10"
    assert checked_line(row)
    assert not checked_line("X" + row[1:])
    client, _ = api
    assert client.post("/documents/preview", files={"file": ("bad.jpg", b"bad", "image/jpeg")}).status_code == 422


def test_explicit_pending_replacement(api):
    client, _ = api
    client.post("/customers", json=CUSTOMER)
    first = upload(client, (SAMPLES / "02-mismatch.pdf").read_bytes()).json()
    path = "/customers/1/documents"
    file = {"file": ("new.pdf", (SAMPLES / "01-matching.pdf").read_bytes(), "application/pdf")}
    params = {"replace_document_id": first["document_id"]}
    second = client.post(path, files=file, params=params).json()
    assert second["id"] == first["id"] and second["status"] == "Pending Review"
    assert second["document_id"] != first["document_id"]
    assert not second["validation_results"]["discrepancies"]
    assert client.post(path, files=file, params=params).status_code == 409
    review = "/kyc/applications/1/review"
    decision = {"decision": "Approved", "expected_document_id": first["document_id"]}
    assert client.patch(review, json=decision).status_code == 409
    decision["expected_document_id"] = second["document_id"]
    assert client.patch(review, json=decision).status_code == 200
    params["replace_document_id"] = second["document_id"]
    assert client.post(path, files=file, params=params).status_code == 409
    assert len(client.get(path).json()) == 2


def test_existing_data_edits_leave_ocr_read_only(api):
    import json
    client, _ = api
    customer = client.post("/customers", json=CUSTOMER).json()
    files = {"file": ("sample.pdf", (SAMPLES / "02-mismatch.pdf").read_bytes(), "application/pdf")}
    fields = client.post("/documents/preview", files=files).json()
    url = "/customers/1/documents"
    fields["date_of_birth"] = "1998-05-15"
    assert client.post(url, files=files, data={"reviewed_fields": json.dumps(fields)}).status_code == 422
    fields["updated_at"] = customer["updated_at"]
    fields["date_of_birth"] = "1998-02-31"
    assert client.post(url, files=files, data={"existing_data": json.dumps(fields)}).status_code == 422
    assert client.get(url).json() == []
    fields["date_of_birth"] = "1997-05-15"
    fields["document_number"] = "DEMO-99"
    response = client.post(url, files=files, data={"existing_data": json.dumps(fields)})
    assert response.status_code == 201
    case = client.get("/kyc/applications/1").json()
    doc = case["document"]
    assert client.get("/customers/1").json()["date_of_birth"] == "1997-05-15"
    assert doc["document_number"] == "DEMO-002"
    assert doc["extracted_data"]["existing_data"]["document_number"] == "DEMO-99"
    assert case["validation_results"]["discrepancies"] == ["Document number does not match"]
    assert case["status"] == "Pending Review"
