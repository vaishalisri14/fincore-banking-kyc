# FinCore | Customer onboarding and KYC review

FinCore is a Python portfolio project that takes a banking customer from registration through identity checks to a human KYC decision. It combines a **FastAPI** backend, a **Streamlit** portal and **local passport OCR**. No paid AI service or API key is required.

![FinCore dashboard with synthetic customer applications](screenshots/stage4-dashboard.png)

## What the project demonstrates

- **Workflow design** — Registration creates a customer and draft application in one transaction. A reviewer can approve, reject or request more information. A replacement document keeps its predecessor in history.
- **Document processing** — RapidOCR runs on ONNX Runtime. Python checks machine-readable passport lines, compares identity fields and flags missing or expired data. Reviewers can inspect the original reading alongside manually entered values.
- **Data integrity** — SQLAlchemy relationships constrain document ownership. The portal includes the document ID with review decisions so the API can reject a decision made against an outdated document.
- **Testing** — Pytest exercises the API against in-memory SQLite, including duplicate registrations, invalid transitions, document replacement and manual data entry.

## Run locally

Tested on Windows with Python 3.13. Use synthetic data only. This educational prototype has no authentication, encrypted database or regulatory certification. OCR checks cannot establish document authenticity.

In PowerShell, clone the repository and start the API.

```powershell
git clone https://github.com/vaishalisri14/fincore-banking-kyc.git
Set-Location fincore-banking-kyc
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

In a second terminal opened at the repository root, start the portal.

```powershell
.\.venv\Scripts\python.exe -m streamlit run frontend/streamlit_app.py --server.port 8501
```

## Try a case in three minutes

1. Open [FinCore](http://127.0.0.1:8501) and select **Local database**. A fresh installation starts empty. Register Arjun Kumar using the sample details below.
2. Open **AI documents → Submit to KYC**. Select Arjun and upload [the mismatch example](sample_documents/02-mismatch.pdf). Choose **Extract locally**. The birth year differs from the registration by one year.
3. Submit for review. In **KYC review**, request additional information and record a comment.
4. Upload [the matching example](sample_documents/01-matching.pdf) for the same application. Check the values, submit, record a human decision and refresh the dashboard. The [expired example](sample_documents/03-expired.pdf) provides a separate date-validation scenario.

These fictional PDFs use a labeled text parser. JPEG and WebP passport photos use the OCR path. Personal images are excluded from this repository.

## Architecture

```mermaid
flowchart LR
    UI[Streamlit portal] -->|REST| API[FastAPI and Pydantic]
    API --> Workflow[KYC rules]
    API --> OCR[RapidOCR and ONNX Runtime]
    API --> PDF[PyMuPDF]
    Workflow --> ORM[SQLAlchemy]
    ORM --> DB[(SQLite)]
```

Open [Swagger UI](http://127.0.0.1:8001/docs). Expand GET /health, select **Try it out**, then **Execute**. Expect HTTP 200 and `{"status":"ok"}`. Stop the foreground server with Ctrl+C.

## Database

FastAPI startup creates missing tables in `fincore.db` at the project root. Git ignores this local SQLite file. Existing tables need a migration if their schema changes.

- `app/database.py` configures the engine, SQLite foreign keys and session lifecycle.
- `app/models.py` maps customers, documents and KYC applications. Timestamps use UTC.
- `app/main.py` registers the models and runs table creation on startup.

Each customer can have many documents and at most one application. A Draft can have no document. A linked document must belong to the same customer. Only the application stores KYC status.

To inspect the table names from PowerShell, run the following from the project root.

```powershell
.\.venv\Scripts\python.exe -c "from sqlalchemy import inspect; from app.database import engine; print(inspect(engine).get_table_names())"
```

## API

Run `.\.venv\Scripts\python.exe -m pytest -q` from the project root to test against in-memory SQLite.

| Method and path | Behaviour |
| --- | --- |
| POST /customers | Create a customer and Draft in one transaction |
| GET /customers | Filter by optional search (name) and status |
| GET, PUT, DELETE /customers/{customer_id} | Read, replace all input fields or permanently remove a customer and related records |
| GET /customers/{customer_id}/documents | List documents |
| POST /documents/preview | Extract identity fields locally without saving a case |
| POST /customers/{customer_id}/documents | Process multipart field `file` locally and submit for human review. |
| GET /kyc/applications | List applications with optional status filter |
| GET /kyc/applications/{application_id} | Read the customer, linked document and review details |
| POST /kyc/applications/{application_id}/submit | Submit a Draft or resubmit with a newer document after a request for information |
| PATCH /kyc/applications/{application_id}/review | Record decision and optional reviewer_comments for Pending Review |
| GET /dashboard/summary | Return total customers, five status counts and five latest registrations |

In Swagger, try POST /customers with this synthetic request.

```json
{
  "full_name": "Arjun Kumar",
  "email": "arjun@example.com",
  "phone": "+971500000000",
  "date_of_birth": "1998-05-15",
  "nationality": "Indian",
  "country_of_residence": "UAE",
  "account_type": "Savings"
}
```

Expect 201 with an application ID and Draft status. Repeating the email returns 409. The customer update endpoint restricts identity changes to Draft or Additional Information Required. A pending replacement can also update the identity fields in the same transaction as the new document. Resubmission clears the previous review fields.

## Streamlit portal

Use **Local database** on port 8001 for this walkthrough. **Temporary demo** requires a separate in-memory API on port 8012 that is outside this repository. See the [mobile dashboard](screenshots/stage4-mobile.png) for an example with synthetic records.

- **Dashboard** displays the current API summary. Use Refresh after changes in another browser.
- **Customer registration** creates a customer and Draft together.
- **Customer management** supports search, status filters, editing and confirmed deletion.
- **AI documents** reads passport images and synthetic PDFs and compares extracted fields with registered details.
- **KYC review** shows pending cases. Select a decision and optionally add comments before saving.

The Streamlit app in `frontend/streamlit_app.py` calls FastAPI through Requests. The theme and loopback server settings are in `.streamlit/config.toml`.

## Local document processing

Use **Local database → AI documents → Preview only** to inspect an upright passport photo without saving it. Select a customer if you want a comparison. Choose **Extract locally** to view the original above a seven-field table of current and extracted data. Use the viewer's full-screen control for small print and the page selector for multipage PDFs.

**Go back** keeps the file selected. **Retry OCR** reads it again. **Remove file** clears the upload and results so you can choose a replacement. In **Submit to KYC**, select a customer and choose **Extract locally** to enable **Submit to KYC review**. Review the comparison before submitting. For a pending case, submitting replaces the active document on the same application and retains the previous extracted record in history. Closed cases stay locked. The viewer is temporary, so upload the original again to inspect it.

**Extracted data** is read-only. Type directly into the seven **Existing data** inputs. Use YYYY-MM-DD for dates and press Tab or Enter to refresh the check. **Reset existing data** restores the starting values. Preview edits are temporary. Submitting to KYC saves changes to the customer's name, birth date and nationality. The comparison retains the manually entered document details separately from the original OCR fields.

The app runs RapidOCR and ONNX Runtime on this computer. No cloud account or API key is needed. After installing requirements on a new computer, initialize the free OCR weights before going offline.

```powershell
.\.venv\Scripts\python.exe -c "from rapidocr import RapidOCR; RapidOCR()"
```

POST /documents/preview accepts a multipart file up to 5 MB. For JPG, JPEG or WebP photos (up to 20 MP), `app/passport_ocr.py` reads two TD3 machine-readable lines, checks digits and compares dates with printed DD/MM/YYYY fields. OCR can misread names and dates. Verify each value against the original. Check digits do not establish authenticity. The issue date is inferred from printed dates when available. Labeled text PDFs use the offline parser in `app/ai_service.py`.

**Submit to KYC** saves extracted fields and local rules-based review notes to unencrypted SQLite and requires a manual decision. Use synthetic records for saved cases. This prototype has no login. Never commit personal images, extracted data or screenshots. For a synthetic walkthrough register Arjun Kumar as above and submit 03-expired.pdf, 02-mismatch.pdf and 01-matching.pdf in that order, requesting additional information after the first two.

## Further work

Role-based access, an append-only review history, encryption at rest and deployment hardening would be needed before evaluating this design with sensitive data.
