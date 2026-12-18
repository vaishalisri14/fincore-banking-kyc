"""FinCore portal. All customer data goes through the FastAPI service."""
import json
from datetime import date, timedelta
from html import escape

from io import BytesIO
from unicodedata import normalize

import pymupdf
from PIL import Image, ImageOps
import requests
import streamlit as st

st.set_page_config(page_title="FinCore — AI Banking & Compliance Portal",
                   page_icon=":material/account_balance:", layout="wide")

SOURCES = {"Local database": 8001, "Temporary demo": 8012}
PAGES = ["Dashboard", "Customer registration", "Customer management", "AI documents", "KYC review"]
MORE = "Additional Information Required"
COLORS = {"Draft": "#3784ef", "Pending Review": "#f6ae18", "Approved": "#0ab46a",
          "Rejected": "#e54752", MORE: "#8154db"}
ACCOUNTS = ["Savings", "Current"]

st.html("""
<style>
.stMainBlockContainer {padding:4.4rem 3% 3rem; max-width:1540px}
header[data-testid=stHeader]{background:transparent}
[data-testid=stSidebar]{min-width:278px}
[data-testid=stSidebarUserContent]{padding:0}
[data-testid=stSidebar] hr{margin:5px 0}
[data-testid=stSidebar] button[kind] > div{justify-content:flex-start;width:100%}
[data-testid=stSidebar] button[kind] [data-testid=stMarkdownContainer]{text-align:left}
[data-testid=stAppDeployButton]{display:none}
[data-testid=stSidebar] button[kind]{justify-content:flex-start;min-height:46px}
[data-testid=stSidebar] button[kind=secondary]{background:transparent;border:none;color:white}
[data-testid=stSidebar] button[kind=secondary]:hover{background:#19375b}
[data-testid=stSidebar] button p{font-size:15px;font-weight:600}
[data-testid=stForm], [data-testid=stVerticalBlockBorderWrapper]{background:white}
h1{letter-spacing:-.035em;padding:0!important}
h3{letter-spacing:-.025em}
.brand{font-size:30px;font-weight:750;letter-spacing:-1px;line-height:1.1}
.sub{color:#516788;font-size:17px;margin:3px 0 14px}
.tiles,.panels{display:grid;gap:14px;grid-template-columns:repeat(5,1fr)}
.panels{grid-template-columns:1fr 1.12fr;margin-top:24px;gap:20px}
.panel,.tile{background:white;border:1px solid #d1dded;border-radius:14px;padding:22px;min-width:0}
.tile{display:flex;align-items:flex-start;gap:12px;padding:20px 14px;font-size:14px;font-weight:600}
.tile strong{display:block;font-size:32px;line-height:1.35}
.symbol,.avatar{display:grid;place-items:center;width:40px;height:40px;flex:none;
border-radius:11px;background:#e3efff;color:#1555a5;font-size:22px}
.avatar{border-radius:50%;font-size:13px;font-weight:700;width:34px;height:34px}
.symbol,.bank{font-family:"Material Symbols Rounded","Material Symbols Outlined";font-weight:400}
.bank{font-size:30px;vertical-align:middle;margin-right:8px}
.panel h3{font-size:22px;margin:0 0 20px;padding:0}
.chart{display:flex;align-items:center;justify-content:space-around;gap:18px;min-height:260px;flex-wrap:wrap}
.ring,.hole{border-radius:50%;display:grid;place-items:center}
.ring{width:clamp(145px,15vw,228px);aspect-ratio:1}
.hole{width:66%;height:66%;background:white;text-align:center;font-size:12px;line-height:1.2}
.hole b{font-size:30px;display:block}
.legend{font-size:14px;line-height:2.4}
.dot{display:inline-block;width:11px;height:11px;margin-right:8px;border-radius:3px}
.record{display:grid;grid-template-columns:1.5fr .85fr 1fr;align-items:center;gap:6px;
padding:17px 10px;border-bottom:1px solid #e1e8f3;font-size:14px;overflow-wrap:anywhere}
.head{font-weight:650;background:#edf3fb;border:0;border-radius:6px;padding:10px}
.person{display:flex;gap:9px;align-items:center;font-weight:600}
.pill{font-size:12px;padding:4px 9px;border-radius:16px;font-weight:650;justify-self:start}
@media(max-width:1200px){.symbol{display:none}.avatar{display:none}.panel{padding:16px}}
@media(max-width:1050px){.panels{grid-template-columns:1fr}.tiles{grid-template-columns:repeat(3,1fr)}}
@media(max-width:600px){.tiles{grid-template-columns:repeat(2,1fr)}.tile{padding:12px}
.record{font-size:12px;padding:12px 3px}.pill{padding:4px}.panel{padding:12px}}
</style>
""")


def navigate(page):
    remove_upload()
    st.session_state.page = page


def success(message, page=None):
    st.session_state.notice = message
    if page:
        navigate(page)
    st.rerun()


def api(path, method="GET", **kwargs):
    """Translate API validation errors into field-level messages."""
    try:
        response = requests.request(method, base_url + path, timeout=100 if "files" in kwargs else 10, **kwargs)
        if response.status_code == 204:
            return None
        body = response.json()
    except requests.RequestException:
        st.error(f"Cannot reach {source} on port {port}. Check the API or switch data source.")
        st.stop()
    if response.status_code >= 400:
        detail = body.get("detail", "Request failed.")
        if isinstance(detail, list):
            for issue in detail:
                field = str(issue["loc"][-1]).replace("_", " ").capitalize()
                st.error(f"{field} — {issue['msg']}")
        else:
            st.error(detail)
        st.stop()
    return body


def heading(title, subtitle):
    st.title(title)
    st.html(f'<div class="sub">{escape(subtitle)}</div>')


def dashboard():
    title, action = st.columns([4, 1], vertical_alignment="center")
    with title:
        heading("Dashboard", "Customer onboarding and KYC activity")
    action.button("New customer", icon=":material/add:", type="primary", width="stretch",
                  on_click=navigate, args=(PAGES[1],))
    summary = api("/dashboard/summary")
    counts = summary["status_counts"]
    total = summary["total_customers"]
    tiles = ""
    for label, value, icon, color in [
        ("Total customers", total, "groups", "#1265df"),
        ("Pending review", counts["Pending Review"], "hourglass_empty", "#b77700"),
        ("Approved", counts["Approved"], "check", "#00874b"),
        ("Rejected", counts["Rejected"], "close", "#ce3040"),
        ("More info", counts[MORE], "info", "#7141c9"),
    ]:
        tiles += f"""<div class="tile"><span class="symbol" style="color:{color};background:{color}16">
        {icon}</span><div>{label}<strong>{value}</strong></div></div>"""

    segments, legend, start = [], "", 0
    for status, color in COLORS.items():
        count = counts[status]
        end = start + 100 * count / max(sum(counts.values()), 1)
        if count:
            segments.append(f"{color} {start}% {end}%")
        start = end
        label = "More info" if status == MORE else status
        legend += f'<div><span class="dot" style="background:{color}"></span>{label} ({count})</div>'
    ring = f"conic-gradient({','.join(segments)})" if segments else "#e6edf7"
    rows = ""
    for customer in summary["recent_customers"]:
        name = customer["full_name"]
        initials = "".join(word[0] for word in name.split()[:2]).upper()
        status = customer["kyc_status"]
        color = COLORS[status]
        ink = {"Pending Review": "#915800", "Approved": "#00673e", "Draft": "#174988",
               "Rejected": "#a91220", MORE: "#59329c"}[status]
        rows += f"""<div class="record"><span class="person"><span class="avatar">{escape(initials)}</span>
        {escape(name)}</span><span>{escape(customer['account_type'])}</span>
        <span class="pill" style="color:{ink};background:{color}22">{'More info' if status == MORE else status}</span></div>"""
    st.html(f"""<div class="tiles">{tiles}</div><div class="panels">
    <section class="panel"><h3>KYC distribution</h3><div class="chart">
    <div class="ring" style="background:{ring}"><div class="hole"><div><b>{total}</b>Total customers</div></div></div>
    <div class="legend">{legend}</div></div></section>
    <section class="panel"><h3>Recent applications</h3>
    <div class="record head"><span>Customer</span><span>Account</span><span>Status</span></div>
    {rows or '<p>No applications yet. Register a customer to get started.</p>'}</section></div>""")


def customer_form(customer=None):
    record = customer or {}
    customer_id = record.get("id")
    locked = customer and record["kyc_status"] not in ("Draft", MORE)
    if locked:
        st.info("Name, birth date and nationality are locked during and after review.")
    with st.form(f"customer-{port}-{customer_id}", enter_to_submit=False):
        st.subheader("Customer details" if customer else "Personal details")
        left, right = st.columns(2)
        name = left.text_input("Full name", record.get("full_name", ""), disabled=bool(locked))
        dob = right.date_input("Date of birth", value=date.fromisoformat(record["date_of_birth"]) if customer else None,
                               min_value=date(1900, 1, 1), max_value=date.today() - timedelta(days=1),
                               format="DD/MM/YYYY", disabled=bool(locked))
        email = left.text_input("Email address", record.get("email", ""))
        phone = right.text_input("Phone number", record.get("phone", ""))
        nationality = left.text_input("Nationality", record.get("nationality", ""), disabled=bool(locked))
        country = right.text_input("Country of residence", record.get("country_of_residence", ""))
        account = left.selectbox("Account type", ACCOUNTS,
                                 index=ACCOUNTS.index(record["account_type"]) if customer else None)
        if st.form_submit_button("Save changes" if customer else "Register customer", type="primary"):
            data = dict(full_name=name, date_of_birth=dob.isoformat() if dob else None,
                        email=email, phone=phone, nationality=nationality,
                        country_of_residence=country, account_type=account)
            if not all(value and value.strip() for value in data.values()):
                st.error("Complete all seven fields before submitting.")
                return
            if customer:
                api(f"/customers/{customer_id}", "PUT", json=data)
                success(f"Customer #{customer_id} updated.")
            else:
                saved = api("/customers", "POST", json=data)
                success(f"Customer #{saved['id']} registered. Application #{saved['application_id']} is in Draft.", PAGES[0])


def registration():
    heading(PAGES[1], "Register a synthetic customer and create a Draft KYC application.")
    customer_form()


def choose_customer(records):
    options = {c["id"]: f"#{c['id']} · {c['full_name']} · {c['kyc_status']}" for c in records}
    return st.selectbox("Select customer", list(options), format_func=options.get,
                        key=f"selection-{port}-{st.session_state.page}", index=None,
                        on_change=remove_upload if st.session_state.page == PAGES[3] else None)


def management():
    heading(PAGES[2], "Find, update or remove a customer.")
    left, right = st.columns(2)
    search = left.text_input("Search by name", placeholder="Enter a name")
    status = right.selectbox("KYC status", ["All statuses", *COLORS])
    records = api("/customers", params={"search": search, "status": None if status == "All statuses" else status})
    if not records:
        st.info("No matching customers." if search or status != "All statuses" else "No customers registered yet.")
        return
    st.dataframe([{"ID": c["id"], "Customer": c["full_name"], "Email": c["email"],
                   "Nationality": c["nationality"], "Account": c["account_type"],
                   "KYC status": c["kyc_status"], "Registered": c["created_at"][:10]}
                  for c in records], hide_index=True, width="stretch")
    customer_id = choose_customer(records)
    if customer_id is None:
        return
    customer = api(f"/customers/{customer_id}")
    customer_form(customer)
    with st.expander("Delete customer"):
        confirm = st.checkbox(f"Permanently delete customer #{customer_id}, all documents and the KYC application",
                              key=f"confirm-{port}-{customer_id}")
        if st.button("Delete permanently", disabled=not confirm):
            api(f"/customers/{customer_id}", "DELETE")
            success(f"Customer #{customer_id} and related records deleted.")


IDENTITY_FIELDS = [
    ("full_name", "Full name"), ("date_of_birth", "Date of birth"),
    ("nationality", "Nationality"), ("document_type", "Document type"),
    ("document_number", "Document number"), ("issue_date", "Issue date"),
    ("expiry_date", "Expiry date"),
]


def evidence(application):
    customer = application["customer"]
    doc = application["document"] or {}
    if doc:
        fields = {key: doc.get("extracted_" + key, doc.get(key)) for key, _ in IDENTITY_FIELDS}
        comparison(fields, (doc.get("extracted_data") or {}).get("existing_data") or customer, editable=False)
        original = (doc.get("extracted_data") or {}).get("original_ocr")
        if original:
            show_corrections(original, fields)
    else:
        st.info("No document linked to this application.")
    st.subheader("Validation results")
    checks = application["validation_results"]
    if checks is not None:
        for key, label in [("missing_fields", "Missing fields"), ("discrepancies", "Discrepancies"),
                           ("inconsistencies", "Date checks")]:
            if checks.get(key):
                st.warning(label + " — " + ", ".join(checks[key]))
        if checks.get("expired"):
            st.error("Document expired. Request a replacement.")
        elif checks.get("expired") is None:
            st.warning("Expiry could not be verified.")
        elif not any(checks.get(k) for k in ("missing_fields", "discrepancies", "inconsistencies")):
            st.success("No discrepancies found by the automated checks. Human review required.")
    else:
        st.caption("No validation results available.")
    if checks and (checks.get("local_summary") or checks.get("demo_summary")):
        st.subheader("Local review notes")
        st.text(checks.get("local_summary") or checks.get("demo_summary"))
    elif application["ai_review_summary"]:
        st.subheader("Previously saved review note")
        st.text(application["ai_review_summary"])
    if application["reviewed_at"]:
        st.caption(f"Reviewed {application['reviewed_at'][:19]} UTC")
        st.text(application["reviewer_comments"] or "No comments recorded.")


def reset_edits():
    st.session_state.editor_revision = st.session_state.get("editor_revision", 0) + 1


def clear_reading():
    reset_edits()
    st.session_state.pop("ocr_result", None)


def remove_upload():
    clear_reading()
    # A fresh uploader key clears the file, even if the replacement has the same name.
    st.session_state.upload_version = st.session_state.get("upload_version", 0) + 1


def document_viewer(upload, version):
    st.subheader("Document viewer")
    try:
        if upload.name.lower().endswith(".pdf"):
            with pymupdf.open(stream=upload.getvalue(), filetype="pdf") as pdf:
                page = 1
                if len(pdf) > 1:
                    page = st.selectbox("Page", range(1, len(pdf) + 1), key=f"pdf-page-{version}")
                sheet = pdf[page - 1]
                scale = 1500 / max(sheet.rect.width, sheet.rect.height)
                picture = sheet.get_pixmap(matrix=pymupdf.Matrix(scale, scale)).tobytes("png")
        else:
            with Image.open(BytesIO(upload.getvalue()), formats=["JPEG", "WEBP"]) as image:
                picture = ImageOps.exif_transpose(image).convert("RGB")
                picture.thumbnail((1600, 1600))
        left, center, right = st.columns([1, 4, 1])
        center.image(picture, width="stretch")
        st.caption("Use the full-screen control on the document to inspect small print.")
    except (ValueError, RuntimeError, OSError, ZeroDivisionError, Image.DecompressionBombError):
        st.error("This file could not be displayed. Remove it and upload a clearer copy.")
        st.stop()


def show_corrections(original, values):
    st.caption("Manual corrections")
    st.dataframe([{"Field": label, "Original OCR": original.get(key) or "Not read",
                   "Corrected value": values.get(key) or "Cleared"}
                  for key, label in IDENTITY_FIELDS if values.get(key) != original.get(key)],
                 hide_index=True, width="stretch")


def compare_value(field, read, current):
    if not read:
        return "Not read"
    if field == "expiry_date" and date.fromisoformat(read) < date.today():
        return "Expired · Mismatch" if current and current != read else "Expired"
    if not current:
        return "—"

    def clean(value):
        return " ".join(normalize("NFKC", value).casefold().split())

    return "Match" if clean(read) == clean(current) else "Mismatch"


def comparison(fields, customer, editable=True):
    st.subheader("Identity comparison")
    customer = customer or {}
    if editable:
        st.caption("Type directly in Existing data. Press Tab or Enter to refresh the check. Extracted data is read-only.")
    widths = [1.3, 1.8, 2, 1.2]
    values = {}
    errors = []
    revision = st.session_state.get("editor_revision", 0)
    with st.container(border=True):
        for col, title in zip(st.columns(widths), ["Field", "Extracted data", "Existing data", "Check"]):
            col.markdown(f"**{title}**")
        for field, label in IDENTITY_FIELDS:
            name, extracted, existing, check = st.columns(widths, vertical_alignment="center")
            name.text(label)
            read = fields.get(field)
            extracted.text(read or "Not read")
            current = customer.get(field) or ""
            if editable:
                current = existing.text_input(
                    f"Existing {label.lower()}", value=current, label_visibility="collapsed",
                    placeholder="YYYY-MM-DD" if field in ("issue_date", "expiry_date", "date_of_birth") else label,
                    key=f"existing-{revision}-{customer.get('id')}-{field}",
                    max_chars={"full_name": 200, "document_type": 64}.get(field, 100),
                ).strip()
                if customer.get("id") and not current and field in ("full_name", "nationality", "date_of_birth"):
                    errors.append(f"{label} is required for a registered customer.")
                if current and field in ("issue_date", "expiry_date", "date_of_birth"):
                    try:
                        day = date.fromisoformat(current)
                        if day.isoformat() != current:
                            raise ValueError
                        if field == "date_of_birth" and day >= date.today():
                            errors.append("Date of birth must be in the past.")
                    except ValueError:
                        errors.append(f"{label} must be a valid date in YYYY-MM-DD format.")
            else:
                existing.text(current or "—")
            values[field] = current or None
            result = compare_value(field, read, current)
            color = "green" if result == "Match" else "gray" if result == "—" else "orange"
            check.markdown(f":{color}[{result}]")
    if editable:
        for error in errors:
            st.error(error)
        st.button("Reset existing data", on_click=reset_edits)
    return values, not errors


def scan_document(customer=None, submit=False, replace_id=None):
    version = st.session_state.get("upload_version", 0)
    result = st.session_state.get("ocr_result")
    # Keep the uploader mounted so Go back can restore the selection.
    if result:
        st.html("<style>.st-key-scan_upload {display:none}</style>")
    with st.container(key="scan_upload"):
        upload = st.file_uploader("Passport photo or labeled PDF · 5 MB maximum",
                                  type=["jpg", "jpeg", "webp", "pdf"], key=f"scan-{version}",
                                  on_change=clear_reading)
    if submit:
        if replace_id is not None:
            st.caption("Submitting replaces the document awaiting review. The previous record stays in history.")
        st.caption("Only submit synthetic data. Saved fields are stored in unencrypted SQLite.")
    if upload is None:
        clear_reading()
        if submit:
            st.button("Submit to KYC review", disabled=True, type="primary")
            st.caption("Choose a file and extract its fields to enable submission.")
        return
    if upload.size > 5 * 1024 * 1024:
        st.error("Choose a file up to 5 MB.")
        st.button("Remove file", on_click=remove_upload)
        return

    def extract():
        clear_reading()
        with st.spinner("Reading the document locally…"):
            fields = api("/documents/preview", "POST",
                         files={"file": (upload.name, upload.getvalue(), upload.type)})
        st.session_state.ocr_result = (fields, replace_id)
        st.rerun()

    if not result:
        with st.container(horizontal=True):
            run = st.button("Extract locally", type="primary", icon=":material/document_scanner:")
            st.button("Remove file", icon=":material/delete:", on_click=remove_upload)
            if submit:
                st.button("Submit to KYC review", disabled=True)
        if run:
            extract()
        return

    fields, original_id = result
    with st.container(horizontal=True):
        st.button("Go back", icon=":material/arrow_back:", on_click=clear_reading)
        retry = st.button("Retry OCR", icon=":material/refresh:")
        st.button("Remove file", icon=":material/delete:", on_click=remove_upload)
        if submit:
            submit_slot = st.empty()
    if retry:
        extract()
    document_viewer(upload, version)
    existing, valid = comparison(fields, customer)
    if submit:
        if any(existing[k] != customer[k] for k in ("full_name", "date_of_birth", "nationality")):
            st.warning("Submitting will also update this customer's name, birth date or nationality. Check your edits first.")
        if original_id != replace_id:
            st.warning("The pending document changed. Check the latest case and retry OCR.")
            return
        if submit_slot.button("Submit to KYC review", type="primary", disabled=not valid):
            with st.spinner("Checking the file and submitting…"):
                api(f"/customers/{customer['id']}/documents", "POST",
                    params={"replace_document_id": original_id} if original_id is not None else {},
                    data={"existing_data": json.dumps({**existing, "updated_at": customer["updated_at"]}, ensure_ascii=False)},
                    files={"file": (upload.name, upload.getvalue(), upload.type)})
            remove_upload()
            success("Application submitted for human review.")


def documents():
    heading(PAGES[3], "Read a passport photo locally or process a labeled PDF.")
    if port == 8001:
        st.info("Free local OCR · No cloud API. Use an upright photo showing the entire data page and both bottom lines.")
        action = st.radio("Action", ["Preview only", "Submit to KYC"], horizontal=True, on_change=remove_upload)
        if action == "Preview only":
            st.caption("Optional customer comparison · No fields are saved in preview.")
            records = api("/customers")
            options = {c["id"]: c for c in records}
            selected = st.selectbox("Compare with customer (optional)", list(options), index=None,
                                    format_func=lambda i: f"#{i} · {options[i]['full_name']}",
                                    key="compare_customer") if records else None
            scan_document(options.get(selected))
            return
    else:
        st.info("Switch to Local database for offline extraction. Temporary demo shows existing records only.")
    records = api("/customers")
    if not records:
        st.caption("Register a customer first.")
        return
    customer_id = choose_customer(records)
    if customer_id is None:
        return
    customer = api(f"/customers/{customer_id}")
    path = f"/kyc/applications/{customer['application_id']}"
    application = api(path)
    files = api(f"/customers/{customer_id}/documents")
    if port == 8001 and application["status"] in ("Draft", MORE, "Pending Review"):
        pending = application["status"] == "Pending Review"
        if pending:
            st.info("Already pending review. Upload the original again or choose another file to run OCR. Saved cases retain fields only.")
        previous = ((application["document"] or {}).get("extracted_data") or {}).get("existing_data", {})
        scan_document({**previous, **customer}, submit=True, replace_id=application["document_id"] if pending else None)
        if application["document"]:
            with st.expander("Previously submitted details"):
                evidence(application)
                st.dataframe([{"ID": f["id"], "File": f["file_name"], "Type": f["document_type"],
                               "Uploaded (UTC)": f["uploaded_at"][:19]} for f in files], hide_index=True)
        return
    elif port == 8001:
        st.info(f"This application is {application['status']}. Use Preview only to check another file without changing the decision.")
        st.button("Submit to KYC review", disabled=True)
    evidence(application)
    if port == 8012 and application["status"] in ("Draft", MORE) and files:
        if st.button("Submit latest document for review", type="primary"):
            api(path + "/submit", "POST")
            success("Application submitted for review.")


def review():
    heading(PAGES[4], "Review pending applications and record a manual decision.")
    pending = api("/kyc/applications", params={"status": "Pending Review"})
    if not pending:
        st.info("There are no applications awaiting review.")
        return
    options = {a["id"]: f"#{a['id']} · {a['customer']['full_name']}" for a in pending}
    selected = st.selectbox("Pending application", list(options), format_func=options.get, key=f"case-{port}")
    application = next(a for a in pending if a["id"] == selected)
    customer = application["customer"]
    st.text(f"{customer['email']}  ·  {customer['phone']}  ·  {customer['country_of_residence']}  ·  {customer['account_type']}")
    evidence(application)
    with st.form(f"review-{port}-{selected}-{application['document_id']}", enter_to_submit=False):
        decision = st.radio("Decision", ["Approved", "Rejected", MORE], horizontal=True, index=None)
        comments = st.text_area("Reviewer comments", max_chars=2000)
        if st.form_submit_button("Record decision", type="primary"):
            if not decision:
                st.error("Select a decision first.")
                return
            data = {"decision": decision, "reviewer_comments": comments or None}
            if port == 8001:
                data["expected_document_id"] = application["document_id"]
            api(f"/kyc/applications/{selected}/review", "PATCH", json=data)
            success(f"Application #{selected} updated to {decision}.", PAGES[0])


st.session_state.setdefault("page", PAGES[0])
with st.sidebar:
    st.html('<div class="brand"><span class="bank">account_balance</span>FinCore</div>')
    st.write("AI Banking & Compliance Portal")
    st.space("small")
    icons = ["home", "person_add", "group", "description", "verified_user"]
    for page, icon in zip(PAGES, icons):
        st.button(page, icon=f":material/{icon}:", width="stretch", on_click=navigate, args=(page,),
                  type="primary" if page == st.session_state.page else "secondary")
    st.divider()
    source = st.selectbox("Data source", SOURCES.keys(), on_change=navigate, args=(PAGES[0],))
    port = SOURCES[source]
    base_url = f"http://127.0.0.1:{port}"
    st.caption("Changes are saved locally." if port == 8001 else "Temporary records. Changes expire with the demo.")
    st.button("Refresh", icon=":material/refresh:", width="stretch")
    st.link_button("API documentation", base_url + "/docs", icon=":material/open_in_new:")

if "notice" in st.session_state:
    st.success(st.session_state.pop("notice"))
pages = dict(zip(PAGES, [dashboard, registration, management, documents, review]))
pages[st.session_state.page]()
