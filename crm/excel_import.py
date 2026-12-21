"""Excel (.xlsx) and CSV import for NEXORA CRM leads & customers.

Weekly feature 2026-12-21. Honest scope: this reads an uploaded spreadsheet
(first row = headers), validates every row, skips duplicates, creates the
valid records in the user's own tenant, and returns a truthful report
(total / added / skipped duplicates / bad rows with row numbers + reasons).
No external service or API key is involved; openpyxl (already in
requirements.txt) parses .xlsx files.
"""
import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction

from .models import Account, Contact, Lead

MAX_ROWS = 5000
MAX_FILE_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_REPORTED_REASONS = 20

# Canonical field -> accepted header aliases (matched case-insensitively,
# ignoring underscores/hyphens/extra spaces).
LEAD_ALIASES = {
    "name": ["name", "full name", "lead name", "contact name", "person name", "customer name"],
    "email": ["email", "email address", "e mail", "mail"],
    "phone": ["phone", "mobile", "mobile number", "phone number", "contact number",
              "whatsapp", "whatsapp number", "telephone", "cell", "cell number"],
    "company": ["company", "company name", "organisation", "organization", "business", "firm"],
    "city": ["city", "location", "town"],
    "source": ["source", "lead source", "channel"],
    "status": ["status", "lead status", "stage"],
    "notes": ["notes", "note", "remark", "remarks", "comment", "comments", "description"],
    "follow_up": ["follow up", "followup", "follow up date", "next follow up"],
    "value": ["value", "amount", "deal value", "expected value", "budget"],
    "score": ["score", "lead score"],
}
CUSTOMER_ALIASES = {
    "name": ["name", "customer name", "account name", "company", "company name",
             "business name", "organisation", "organization", "business"],
    "type": ["type", "customer type", "account type"],
    "industry": ["industry", "sector", "business type"],
    "city": ["city", "location", "town"],
    "tags": ["tags", "tag", "labels"],
    "segment": ["segment", "category", "group"],
    "contact_name": ["contact name", "contact person", "person name", "full name"],
    "contact_email": ["contact email", "email", "email address", "e mail", "mail"],
    "contact_phone": ["contact phone", "phone", "mobile", "mobile number", "phone number",
                      "contact number", "whatsapp", "whatsapp number", "telephone"],
    "contact_role": ["contact role", "role", "designation", "title", "job title"],
}

LEAD_TEMPLATE_HEADERS = ["name", "email", "phone", "company", "city", "source",
                         "status", "follow_up", "value", "notes"]
LEAD_TEMPLATE_EXAMPLE = ["EXAMPLE - delete this row", "example@example.com", "9876543210",
                         "Example Traders", "Mumbai", "Website", "new", "2026-12-28",
                         50000, "EXAMPLE row - replace with your own leads"]
CUSTOMER_TEMPLATE_HEADERS = ["name", "type", "industry", "city", "tags", "segment",
                             "contact_name", "contact_email", "contact_phone", "contact_role"]
CUSTOMER_TEMPLATE_EXAMPLE = ["EXAMPLE - delete this row", "company", "Retail", "Mumbai",
                             "vip, repeat", "SMB", "Example Person", "example@example.com",
                             "9876543210", "Owner"]


class ImportFileError(Exception):
    """User-facing problem with the uploaded file (never a 500)."""


def _norm_header(raw):
    text = str(raw or "").strip().lower()
    text = re.sub(r"[_\-/]+", " ", text)
    text = re.sub(r"[^a-z0-9 ]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _header_map(headers, aliases):
    """Map column index -> canonical field name using the alias table."""
    alias_to_field = {}
    for field, names in aliases.items():
        for alias in names:
            alias_to_field.setdefault(_norm_header(alias), field)
    mapping = {}
    for idx, header in enumerate(headers):
        field = alias_to_field.get(_norm_header(header))
        if field and field not in mapping.values():
            mapping[idx] = field
    return mapping


def cell_text(value):
    """Convert a spreadsheet cell to clean text (numbers/dates handled)."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def read_upload(uploaded, aliases, kind_label):
    """Parse an uploaded .xlsx/.csv into [(row_number, {field: raw}), ...].

    Raises ImportFileError with a clear message for anything unreadable.
    Row numbers are the real spreadsheet row numbers (header = row 1).
    """
    name = (getattr(uploaded, "name", "") or "").lower()
    size = getattr(uploaded, "size", None)
    if size is not None and size > MAX_FILE_BYTES:
        raise ImportFileError(
            f"File is too large ({size // 1024} KB). Maximum import file size is "
            f"{MAX_FILE_BYTES // (1024 * 1024)} MB.")
    if not (name.endswith(".xlsx") or name.endswith(".csv")):
        raise ImportFileError("Please upload an Excel (.xlsx) or CSV (.csv) file.")
    data = uploaded.read()
    if len(data) > MAX_FILE_BYTES:
        raise ImportFileError(
            f"File is too large. Maximum import file size is "
            f"{MAX_FILE_BYTES // (1024 * 1024)} MB.")
    if not data:
        raise ImportFileError("The uploaded file is empty.")

    if name.endswith(".xlsx"):
        raw_rows = _read_xlsx(data)
    else:
        raw_rows = _read_csv(data)
    if not raw_rows:
        raise ImportFileError("The file has no rows. The first row must be the headers.")

    headers = raw_rows[0][1]
    mapping = _header_map(headers, aliases)
    if "name" not in mapping.values():
        raise ImportFileError(
            f"Could not find a 'name' column in the first row. For {kind_label} the "
            f"header row must include a name column (see the sample template).")

    rows = []
    for row_number, cells in raw_rows[1:]:
        record = {}
        for idx, field in mapping.items():
            record[field] = cells[idx] if idx < len(cells) else None
        if all(cell_text(v) == "" for v in record.values()):
            continue  # fully empty row: ignored, not counted
        rows.append((row_number, record))
    if len(rows) > MAX_ROWS:
        raise ImportFileError(
            f"Too many rows: this file has {len(rows)} data rows. "
            f"Please import at most {MAX_ROWS} rows at a time.")
    if not rows:
        raise ImportFileError("No data rows found below the header row.")
    return rows


def _read_xlsx(data):
    try:
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise ImportFileError(
            "This .xlsx file could not be read — it may be corrupt or not a real "
            "Excel file. Please re-save it as .xlsx and try again.")
    try:
        ws = wb.active
        if ws is None:
            raise ImportFileError("The Excel file has no sheet with data.")
        return [(i + 1, list(cells)) for i, cells in enumerate(ws.iter_rows(values_only=True))]
    finally:
        wb.close()


def _read_csv(data):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("utf-8", errors="ignore")
    reader = csv.reader(io.StringIO(text))
    return [(i + 1, row) for i, row in enumerate(reader)]


def _phone_digits(raw):
    return re.sub(r"\D", "", cell_text(raw))


def _phone_key(raw):
    """Duplicate key for a phone: last-10-digits style normalization."""
    digits = _phone_digits(raw)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


def _check_email_phone(record, email_field, phone_field, errors, min_phone_digits):
    email = cell_text(record.get(email_field)).lower()
    if email:
        try:
            validate_email(email)
        except ValidationError:
            errors.append(f"invalid email '{email}'")
    phone = cell_text(record.get(phone_field))
    if phone:
        if re.search(r"[A-Za-z]", phone):
            errors.append(f"invalid phone '{phone}'")
        else:
            digits = _phone_digits(phone)
            if not (min_phone_digits <= len(digits) <= 15):
                errors.append(f"invalid phone '{phone}'")
    return email, phone


def _parse_date(raw):
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    text = cell_text(raw)
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%m/%d/%Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _new_report(total):
    return {"total": total, "added": 0, "skipped_duplicates": 0,
            "bad_rows": 0, "bad_reasons": [], "duplicate_rows": []}


def _bad(report, row_number, reasons):
    report["bad_rows"] += 1
    if len(report["bad_reasons"]) < MAX_REPORTED_REASONS:
        report["bad_reasons"].append(f"Row {row_number}: " + "; ".join(reasons))


def _duplicate(report, row_number, why):
    report["skipped_duplicates"] += 1
    if len(report["duplicate_rows"]) < MAX_REPORTED_REASONS:
        report["duplicate_rows"].append(f"Row {row_number}: duplicate {why} — skipped")


_SOURCE_MAP = {s.lower(): s for s in
               ["Website", "Referral", "Cold Call", "Email", "Social Media", "Event", "Partner", "Other"]}
_SOURCE_MAP.update({"web": "Website", "online": "Website", "call": "Cold Call",
                    "social": "Social Media", "whatsapp": "Social Media"})
_STATUS_MAP = {s: s for s in ["new", "contacted", "qualified", "converted", "lost"]}
_STATUS_MAP.update({"open": "new", "in progress": "contacted", "won": "converted"})


@transaction.atomic
def import_leads(tenant, rows, strict_phone=True):
    """Create leads from parsed rows. Duplicates (email/phone, existing or
    in-file) are skipped; invalid rows are reported, never created."""
    report = _new_report(len(rows))
    existing = Lead.objects.filter(tenant=tenant)
    seen_emails = {e.lower() for e in existing.exclude(email="").values_list("email", flat=True)}
    seen_phones = {_phone_key(p) for p in existing.exclude(phone="").values_list("phone", flat=True)}
    seen_phones.discard("")
    min_digits = 7 if strict_phone else 3  # legacy CSV files may hold short numbers

    for row_number, record in rows:
        errors = []
        name = cell_text(record.get("name"))
        if not name:
            errors.append("name is required")
        email, phone = _check_email_phone(record, "email", "phone", errors, min_digits)

        source_raw = cell_text(record.get("source"))
        source = _SOURCE_MAP.get(source_raw.lower(), "Other") if source_raw else "Website"
        status_raw = cell_text(record.get("status")).lower()
        status = _STATUS_MAP.get(status_raw, "new") if status_raw else "new"
        if status_raw and status_raw not in _STATUS_MAP:
            errors.append(f"unknown status '{cell_text(record.get('status'))}'")

        follow_up = None
        if cell_text(record.get("follow_up")):
            follow_up = _parse_date(record.get("follow_up"))
            if follow_up is None:
                errors.append(f"invalid follow-up date '{cell_text(record.get('follow_up'))}'")

        custom = {}
        if cell_text(record.get("value")):
            try:
                custom["value"] = str(Decimal(cell_text(record.get("value")).replace(",", "")))
            except InvalidOperation:
                errors.append(f"invalid value '{cell_text(record.get('value'))}'")
        score = 0
        if cell_text(record.get("score")):
            try:
                score = max(0, min(100, int(float(cell_text(record.get("score"))))))
            except ValueError:
                errors.append(f"invalid score '{cell_text(record.get('score'))}'")

        if errors:
            _bad(report, row_number, errors)
            continue
        phone_key = _phone_key(phone) if phone else ""
        if email and email in seen_emails:
            _duplicate(report, row_number, f"email {email}")
            continue
        if phone_key and phone_key in seen_phones:
            _duplicate(report, row_number, f"phone {phone}")
            continue

        Lead.objects.create(
            tenant=tenant, name=name[:200], email=email, phone=phone[:20],
            company=cell_text(record.get("company"))[:200],
            city=cell_text(record.get("city"))[:100], source=source, status=status,
            score=score, follow_up=follow_up, notes=cell_text(record.get("notes")),
            custom_fields=custom)
        report["added"] += 1
        if email:
            seen_emails.add(email)
        if phone_key:
            seen_phones.add(phone_key)
    return report


_TYPE_MAP = {"company": "company", "business": "company", "organisation": "company",
             "organization": "company", "individual": "individual", "person": "individual"}


@transaction.atomic
def import_customers(tenant, rows, strict_phone=True):
    """Create customer accounts (+ a contact when contact fields are given).
    Duplicate account names / contact emails are skipped and reported."""
    report = _new_report(len(rows))
    seen_names = {n.lower() for n in
                  Account.objects.filter(tenant=tenant).values_list("name", flat=True)}
    seen_contact_emails = {e.lower() for e in Contact.objects.filter(tenant=tenant)
                           .exclude(email="").values_list("email", flat=True)}
    min_digits = 7 if strict_phone else 3

    for row_number, record in rows:
        errors = []
        name = cell_text(record.get("name"))
        if not name:
            errors.append("name is required")
        type_raw = cell_text(record.get("type")).lower()
        acc_type = _TYPE_MAP.get(type_raw, "company") if type_raw else "company"
        if type_raw and type_raw not in _TYPE_MAP:
            errors.append(f"unknown type '{cell_text(record.get('type'))}'")
        contact_email, contact_phone = _check_email_phone(
            record, "contact_email", "contact_phone", errors, min_digits)

        if errors:
            _bad(report, row_number, errors)
            continue
        if name.lower() in seen_names:
            _duplicate(report, row_number, f"customer '{name}'")
            continue
        if contact_email and contact_email in seen_contact_emails:
            _duplicate(report, row_number, f"contact email {contact_email}")
            continue

        account = Account.objects.create(
            tenant=tenant, name=name[:200], type=acc_type,
            industry=cell_text(record.get("industry"))[:100],
            city=cell_text(record.get("city"))[:100],
            tags=cell_text(record.get("tags"))[:300],
            segment=cell_text(record.get("segment"))[:100])
        contact_name = cell_text(record.get("contact_name"))
        if contact_name or contact_email or contact_phone:
            Contact.objects.create(
                tenant=tenant, account=account, name=(contact_name or name)[:200],
                email=contact_email, phone=contact_phone[:20],
                role=cell_text(record.get("contact_role"))[:100])
            if contact_email:
                seen_contact_emails.add(contact_email)
        seen_names.add(name.lower())
        report["added"] += 1
    return report


def sample_template_bytes(kind):
    """Build a real .xlsx sample template (headers + one EXAMPLE row)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    if kind == "customers":
        headers, example, title = (CUSTOMER_TEMPLATE_HEADERS,
                                   CUSTOMER_TEMPLATE_EXAMPLE, "Customers")
    else:
        headers, example, title = LEAD_TEMPLATE_HEADERS, LEAD_TEMPLATE_EXAMPLE, "Leads"
    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws.append(headers)
    ws.append(example)
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="1E3A8A")
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = header_fill
    for idx, header in enumerate(headers, start=1):
        ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = max(14, len(header) + 4)
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
