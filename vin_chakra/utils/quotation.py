import json
import re

import frappe
from frappe import _
from frappe.utils import cint, flt, fmt_money, format_date, format_datetime, now_datetime


@frappe.whitelist()
def get_item_and_previous_quotations(item_code, customer=None, current_quotation=None):
    out = {
        "previous_quotations": [],
        "minimum_bargaining_rate": 0
    }
    
    if not item_code:
        return out
        
    # Get minimum bargaining rate (check column exists first - requires bench migrate after field creation)
    if frappe.db.has_column("Item", "custom_minimum_bargaining_rate"):
        min_rate = frappe.db.get_value("Item", item_code, "custom_minimum_bargaining_rate")
        out["minimum_bargaining_rate"] = min_rate or 0
    
    if not customer:
        return out
        
    # Get previous quotations for this customer and item
    where_clause = "q.party_name = %s AND qi.item_code = %s AND q.docstatus < 2"
    values = [customer, item_code]
    
    if current_quotation and not current_quotation.startswith("new-"):
        # Fetch the creation date of the current quotation
        current_creation = frappe.db.get_value("Quotation", current_quotation, "creation")
        if current_creation:
            where_clause += " AND q.creation < %s"
            values.append(current_creation)
        else:
            where_clause += " AND q.name != %s"
            values.append(current_quotation)

    query = f"""
        SELECT 
            q.transaction_date as date,
            q.name as quotation_id,
            q.customer_name,
            qi.qty,
            qi.rate,
            q.status,
            q.docstatus
        FROM `tabQuotation Item` qi
        JOIN `tabQuotation` q ON q.name = qi.parent
        WHERE 
            {where_clause}
        ORDER BY q.transaction_date DESC, q.creation DESC
        LIMIT 5
    """
    
    past_quotes = frappe.db.sql(query, tuple(values), as_dict=True)
    out["previous_quotations"] = past_quotes
    
    return out

def validate_quotation(doc, method=None):
    if not doc.custom_sales_person:
        doc.custom_sales_person = get_sales_person_for_user(frappe.session.user)

    set_branch_from_sales_person(doc)
    set_quotation_email(doc)

    warnings = []
    
    for item in doc.get("items"):
        if not item.item_code or not item.rate:
            continue
            
        # Try getting the minimum rate directly from the Quotation Item row first
        min_rate = item.get("custom_minimum_bargaining_rate")
        
        # If it's not there, try fetching it from the Item master
        if not min_rate and frappe.db.has_column("Item", "custom_minimum_bargaining_rate"):
            min_rate = frappe.db.get_value("Item", item.item_code, "custom_minimum_bargaining_rate")
        
        # Ensure min_rate is not None and greater than 0 before checking
        if min_rate and float(min_rate) > 0 and float(item.rate) < float(min_rate):
            warnings.append(
                f"Item <b>{item.item_code}</b> rate ({item.rate}) is below the minimum allowed rate ({min_rate})."
            )
            
    if warnings:
        frappe.throw(
            "Some items are quoted below their Minimum Bargaining Rate. You cannot save this Quotation.<br><br>" + "<br>".join(warnings),
            title="Minimum Rate Validation Failed"
        )
def quotation_query(user):
    if "System Manager" in frappe.get_roles(user):
        return ""

    return f"`tabQuotation`.`owner` = {frappe.db.escape(user)}"

# ─── Branch from Sales Person → Employee ─────────────────────────────────────

@frappe.whitelist()
def get_sales_person_branch(sales_person: str | None = None) -> str | None:
    """Branch of the Employee linked to the Sales Person (None if not set)."""
    if not sales_person:
        return None
    employee = frappe.db.get_value("Sales Person", sales_person, "employee")
    if not employee:
        return None
    return frappe.db.get_value("Employee", employee, "branch")


def get_sales_person_for_user(user):
    """Sales Person linked (via Employee) to the given user, or None."""
    if not user or user in ("Guest", "Administrator"):
        return None
    employee = frappe.db.get_value("Employee", {"user_id": user}, "name")
    if not employee:
        return None
    return frappe.db.get_value("Sales Person", {"employee": employee}, "name")


def set_branch_from_sales_person(doc):
    """Fill Branch from the Sales Person's Employee when the Sales Person is new/changed,
    or when Branch is still empty. Leaves Branch alone if the Employee has no branch."""
    if not doc.get("custom_sales_person"):
        return
    if doc.get("custom_branch") and not doc.has_value_changed("custom_sales_person"):
        return
    branch = get_sales_person_branch(doc.custom_sales_person)
    if branch:
        doc.custom_branch = branch


# ─── Editable Email synced to the Customer ───────────────────────────────────

QUOTATION_EMAIL_REGEX = re.compile(r"^[a-z0-9._-]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$")


def get_quotation_email_error(email):
    """Same rule as quotation.js: only lowercase a-z, 0-9 and . _ - ; no capitals, spaces
    or other special characters. Returns an error message, or "" if valid/empty."""
    if not email:
        return ""
    if re.search(r"\s", email):
        return "Email must not contain spaces."
    if re.search(r"[A-Z]", email):
        return "Email must be in small letters only (no capital letters)."
    if not QUOTATION_EMAIL_REGEX.match(email):
        return "Invalid email. Use only small letters, numbers and . _ - (example: name@gmail.com)."
    return ""


def set_quotation_email(doc):
    """Default the editable Email from the Contact / Customer and validate it.
    contact_email is kept in step so print formats show the same address."""
    email = doc.get("custom_email") or ""

    if not email:
        # Auto-filled from existing records: normalise instead of rejecting
        email = doc.get("contact_email") or ""
        if not email and doc.quotation_to == "Customer" and doc.party_name:
            email = frappe.db.get_value("Customer", doc.party_name, "email_id") or ""
        email = email.strip().lower()

    error = get_quotation_email_error(email)
    if error:
        frappe.throw(f"{error}<br><b>{frappe.utils.escape_html(email)}</b>", title="Invalid Email")

    doc.custom_email = email or None
    if email:
        doc.contact_email = email


def update_customer_email(doc, method=None):
    """on_update: when the Email was entered/changed on the Quotation, save it on the
    Customer. ERPNext takes the Customer's email from its primary Contact, so the
    Contact is updated (or created) and the Customer's email_id is set to match."""
    if doc.quotation_to != "Customer" or not doc.party_name:
        return
    email = (doc.get("custom_email") or "").strip()
    if not email or not doc.has_value_changed("custom_email"):
        return

    customer = frappe.db.get_value(
        "Customer", doc.party_name, ["email_id", "customer_primary_contact", "customer_name"], as_dict=True
    )
    if not customer or (customer.email_id or "").lower() == email.lower():
        return

    contact_name = customer.customer_primary_contact or doc.get("contact_person")
    if contact_name and frappe.db.exists("Contact", contact_name):
        contact = frappe.get_doc("Contact", contact_name)
        existing = None
        for row in contact.email_ids:
            if (row.email_id or "").lower() == email.lower():
                existing = row
            row.is_primary = 0
        if existing:
            existing.is_primary = 1
        else:
            contact.append("email_ids", {"email_id": email, "is_primary": 1})
        contact.save(ignore_permissions=True)
    else:
        contact = frappe.get_doc({
            "doctype": "Contact",
            "first_name": customer.customer_name or doc.party_name,
            "email_ids": [{"email_id": email, "is_primary": 1}],
            "links": [{"link_doctype": "Customer", "link_name": doc.party_name}],
        }).insert(ignore_permissions=True)
        contact_name = contact.name

    frappe.db.set_value(
        "Customer", doc.party_name,
        {"customer_primary_contact": contact_name, "email_id": email},
        update_modified=False,
    )
    frappe.msgprint(
        frappe._("Customer {0} email updated to {1}").format(frappe.bold(doc.party_name), email),
        alert=True, indicator="green",
    )


# ═══ Quotation Version History ══════════════════════════════════════════════
# - Customer (party) is locked once the Quotation exists.
# - Every save stores a JSON snapshot row in the `custom_version_history` child table.
# - Whitelisted helpers to list / view / compare / restore versions and download a PDF.
# Client side: public/js/quotation.js (Version History section)

TABLE_FIELD = "custom_version_history"
CHILD_DOCTYPE = "Quotation Version"

# Fields locked after creation
LOCKED_FIELDS = ("quotation_to", "party_name")

# Keys never stored in / restored from a snapshot
META_KEYS = {
	"name", "owner", "creation", "modified", "modified_by", "docstatus", "idx",
	"parent", "parentfield", "parenttype", "doctype", "_user_tags", "_comments",
	"_assign", "_liked_by", "_seen",
}

# Top-level fields ignored when checking a save for changes and in the compare view
SUMMARY_IGNORE = META_KEYS | {TABLE_FIELD, "status", "amended_from"}


# ─── Doc events ──────────────────────────────────────────────────────────────

def lock_customer(doc, method=None):
	"""before_validate: block changing the customer after the Quotation was created."""
	if doc.is_new():
		return
	before = doc.get_doc_before_save()
	if not before:
		return
	for field in LOCKED_FIELDS:
		if (before.get(field) or "") != (doc.get(field) or ""):
			label = doc.meta.get_label(field)
			frappe.throw(
				_("{0} cannot be changed after the Quotation is created (was {1}).").format(
					_(label), frappe.bold(before.get(field))
				),
				title=_("Customer Locked"),
			)


def protect_history(doc, method=None):
	"""before_validate: saved versions are immutable.

	The history rows travel with the form, so a client could send edited or
	missing rows. Always keep the rows exactly as stored in the database.
	"""
	if doc.is_new() or not doc.meta.has_field(TABLE_FIELD):
		return
	stored = frappe.get_all(
		CHILD_DOCTYPE,
		filters={"parent": doc.name, "parenttype": "Quotation", "parentfield": TABLE_FIELD},
		fields=["name", "idx", "version_no", "version_date", "saved_by", "snapshot"],
		order_by="version_no asc",
	)
	doc.set(TABLE_FIELD, [])
	for row in stored:
		doc.append(TABLE_FIELD, row)


def reset_history(doc, method=None):
	"""before_insert: a new Quotation starts with an empty history.

	Server-side copies (frappe.copy_doc, API duplicate, mapped docs) keep no_copy
	tables, so without this a copy would inherit the source's versions as its own v1.
	"""
	if doc.meta.has_field(TABLE_FIELD):
		doc.set(TABLE_FIELD, [])


def store_snapshot(doc, method=None):
	"""on_update / on_update_after_submit: store a snapshot of the saved Quotation.

	A save that changed nothing does not create a new version.
	"""
	if not doc.meta.has_field(TABLE_FIELD):
		return

	snapshot = _build_snapshot(doc)
	rows = sorted(doc.get(TABLE_FIELD) or [], key=lambda r: cint(r.version_no))
	previous = _load_json(rows[-1].snapshot) if rows else None
	if previous is not None and not _has_changes(previous, snapshot):
		return

	version_no = cint(
		frappe.db.sql(
			f"select max(version_no) from `tab{CHILD_DOCTYPE}` where parent=%s and parenttype='Quotation'",
			doc.name,
		)[0][0]
	) + 1

	row = doc.append(
		TABLE_FIELD,
		{
			"version_no": version_no,
			"version_date": now_datetime(),
			"saved_by": frappe.session.user,
			"snapshot": frappe.as_json(snapshot, indent=None),
		},
	)
	# Insert directly: we are already past save, a second save would loop.
	# Appending to `doc` too keeps the row in the response, so the next save
	# from the form does not delete it.
	row.db_insert()


# ─── Snapshot helpers ────────────────────────────────────────────────────────

def _build_snapshot(doc) -> dict:
	data = doc.as_dict(no_private_properties=True, convert_dates_to_str=True)
	data.pop(TABLE_FIELD, None)
	return json.loads(frappe.as_json(data))


def _load_json(value):
	if not value:
		return None
	try:
		return json.loads(value)
	except Exception:
		return None


def _strip_row(row: dict) -> dict:
	return {k: v for k, v in row.items() if k not in META_KEYS}


NUMERIC_TYPES = ("Currency", "Float", "Percent", "Int", "Check")


def _same(old, new, fieldtype=None) -> bool:
	if old in (None, "") and new in (None, ""):
		return True
	if fieldtype in NUMERIC_TYPES:
		return flt(old) == flt(new)
	return old == new


def _has_changes(previous: dict, current: dict) -> bool:
	"""True when any stored value (field or child row) differs from the last version."""
	ignore = SUMMARY_IGNORE | {"modified"}
	for key in set(previous) | set(current):
		if key in ignore:
			continue
		old, new = previous.get(key), current.get(key)
		if isinstance(old, list) or isinstance(new, list):
			if [_strip_row(r) for r in (old or [])] != [_strip_row(r) for r in (new or [])]:
				return True
			continue
		numeric = isinstance(old, (int, float)) or isinstance(new, (int, float))
		if not _same(old, new, "Float" if numeric else None):
			return True
	return False


def _get_quotation(quotation: str, ptype: str = "read"):
	doc = frappe.get_doc("Quotation", quotation)
	doc.check_permission(ptype)
	return doc


def _get_version_row(quotation: str, version_no: int):
	_get_quotation(quotation)
	row = frappe.db.get_value(
		CHILD_DOCTYPE,
		{"parent": quotation, "parenttype": "Quotation", "parentfield": TABLE_FIELD, "version_no": cint(version_no)},
		["version_no", "version_date", "saved_by", "snapshot"],
		as_dict=True,
	)
	if not row:
		frappe.throw(_("Version {0} not found for {1}").format(version_no, quotation), frappe.DoesNotExistError)
	return row


# ─── Whitelisted API ─────────────────────────────────────────────────────────

@frappe.whitelist()
def get_versions(quotation: str) -> list[dict]:
	"""All versions of this one Quotation, oldest first, with the item count,
	grand total and a plain-language summary of what changed in each."""
	_get_quotation(quotation)
	rows = frappe.get_all(
		CHILD_DOCTYPE,
		filters={"parent": quotation, "parenttype": "Quotation", "parentfield": TABLE_FIELD},
		fields=["version_no", "version_date", "saved_by", "snapshot"],
		order_by="version_no asc",
		limit_page_length=0,
	)
	out = []
	for i, r in enumerate(rows):
		snap = _load_json(r.snapshot) or {}
		out.append({
			"version_no": r.version_no,
			"version_date": r.version_date,
			"saved_by": r.saved_by,
			"saved_by_name": frappe.utils.get_fullname(r.saved_by) if r.saved_by else "",
			"items": len(snap.get("items") or []),
			"grand_total": flt(snap.get("rounded_total") or snap.get("grand_total")),
			"currency": snap.get("currency"),
			"is_latest": i == len(rows) - 1,
		})
	return out


@frappe.whitelist()
def get_version_snapshot(quotation: str, version_no: int) -> dict:
	"""Return a stored snapshot so the form can restore it."""
	row = _get_version_row(quotation, version_no)
	return {
		"version_no": row.version_no,
		"version_date": row.version_date,
		"saved_by": row.saved_by,
		"snapshot": _load_json(row.snapshot) or {},
	}


@frappe.whitelist()
def compare_versions(quotation: str, version_no: int, other_version_no: int | str | None = None) -> dict:
	# `str` allowed: the browser sends an empty other_version_no as "", which Frappe's
	# type check rejects for `int | None`; cint() below turns "" into 0 (= previous version).
	"""Diff two versions of the same Quotation; the lower version number is "from".
	`other_version_no` defaults to the version just before `version_no`."""
	version_no = cint(version_no)
	other_version_no = cint(other_version_no) or version_no - 1
	if other_version_no < 1:
		frappe.throw(_("Version {0} is the first version, nothing to compare with.").format(version_no))
	if other_version_no == version_no:
		frappe.throw(_("Pick two different versions to compare."))

	a = _get_version_row(quotation, min(version_no, other_version_no))
	b = _get_version_row(quotation, max(version_no, other_version_no))
	a.quotation = b.quotation = quotation

	old, new = _load_json(a.snapshot) or {}, _load_json(b.snapshot) or {}
	currency = new.get("currency") or old.get("currency")

	return {
		"from": _version_header(a),
		"to": _version_header(b),
		"fields": _diff_fields(old, new, currency),
		"items": _diff_rows(
			old.get("items"), new.get("items"), "Quotation Item",
			key=lambda r: r.get("item_code") or r.get("item_name"),
			fields=COMPARE_ITEM_FIELDS, currency=currency,
		),
		"taxes": _diff_rows(
			old.get("taxes"), new.get("taxes"), "Sales Taxes and Charges",
			key=lambda r: f"{r.get('account_head') or ''}|{r.get('description') or ''}",
			fields=COMPARE_TAX_FIELDS, currency=currency,
		),
		"totals": [
			{
				"label": _(label),
				"old": _fmt(old.get(f), "Currency", currency),
				"new": _fmt(new.get(f), "Currency", currency),
				"changed": flt(old.get(f)) != flt(new.get(f)),
			}
			for f, label in COMPARE_TOTALS
		],
	}


COMPARE_ITEM_FIELDS = ("item_name", "qty", "uom", "price_list_rate", "discount_percentage", "discount_amount", "rate", "amount")
COMPARE_TAX_FIELDS = ("rate", "tax_amount")
COMPARE_TOTALS = (
	("total", "Total"),
	("discount_amount", "Discount Amount"),
	("net_total", "Net Total"),
	("total_taxes_and_charges", "Total Taxes and Charges"),
	("grand_total", "Grand Total"),
	("rounded_total", "Rounded Total"),
)
# Header fields left out of the field diff: shown in totals, derived, or noise
COMPARE_SKIP_FIELDS = SUMMARY_IGNORE | {f for f, _l in COMPARE_TOTALS} | {
	"in_words", "other_charges_calculation", "item_wise_tax_details", "total_qty",
	"rounding_adjustment", "title",
}


def _version_header(row) -> dict:
	return {
		"quotation": row.quotation,
		"version_no": row.version_no,
		"version_date": row.version_date,
		"saved_by": frappe.utils.get_fullname(row.saved_by) if row.saved_by else "",
	}


def _fmt(value, fieldtype=None, currency=None) -> str:
	if value in (None, ""):
		return ""
	if fieldtype == "Currency":
		return fmt_money(flt(value), currency=currency)
	if fieldtype == "Check":
		return _("Yes") if cint(value) else _("No")
	if fieldtype in ("Date",):
		return format_date(value)
	if fieldtype in ("Datetime",):
		return format_datetime(value)
	if fieldtype in ("Text Editor", "HTML Editor", "Small Text", "Text", "Long Text"):
		return frappe.utils.strip_html(str(value)).strip()
	return str(value)


def _diff_fields(old: dict, new: dict, currency) -> list[dict]:
	out = []
	for df in frappe.get_meta("Quotation").fields:
		f = df.fieldname
		if (
			f in COMPARE_SKIP_FIELDS
			or f.startswith("base_")
			or df.fieldtype in frappe.model.no_value_fields
			or df.fieldtype in frappe.model.table_fields
		):
			continue
		if _same(old.get(f), new.get(f), df.fieldtype):
			continue
		out.append({
			"label": _(df.label or f),
			"old": _fmt(old.get(f), df.fieldtype, currency),
			"new": _fmt(new.get(f), df.fieldtype, currency),
		})
	return out


def _diff_rows(old_rows, new_rows, child_doctype: str, key, fields, currency) -> list[dict]:
	"""Match rows by key (n-th occurrence of the same key pairs with the n-th),
	then report each as added / removed / changed / unchanged."""
	meta = frappe.get_meta(child_doctype)

	def keyed(rows):
		seen, out = {}, {}
		for r in rows or []:
			k = key(r)
			seen[k] = seen.get(k, 0) + 1
			out[(k, seen[k])] = r
		return out

	old_map, new_map = keyed(old_rows), keyed(new_rows)
	order = list(new_map) + [k for k in old_map if k not in new_map]

	result = []
	for k in order:
		o, n = old_map.get(k), new_map.get(k)
		label = (n or o).get("item_code") or (n or o).get("description") or (n or o).get("account_head") or ""
		if child_doctype == "Quotation Item" and (n or o).get("item_name") not in (None, "", label):
			label = f"{label}: {(n or o).get('item_name')}"
		cells = []
		for f in fields:
			df = meta.get_field(f)
			ft = df.fieldtype if df else None
			ov, nv = (o or {}).get(f), (n or {}).get(f)
			cells.append({
				"field": f,
				"label": _(df.label) if df else f,
				"old": _fmt(ov, ft, currency) if o else "",
				"new": _fmt(nv, ft, currency) if n else "",
				"changed": bool(o and n) and not _same(ov, nv, ft),
			})
		status = "added" if not o else "removed" if not n else (
			"changed" if any(c["changed"] for c in cells) else "unchanged"
		)
		result.append({"label": label, "status": status, "cells": cells})
	return result


@frappe.whitelist()
def get_version_html(quotation: str, version_no: int) -> str:
	row = _get_version_row(quotation, version_no)
	return render_version_html(row)


@frappe.whitelist()
def download_version(quotation: str, version_no: int, fmt: str = "json") -> None:
	"""Download a version as json / html / pdf (opened via GET from the browser)."""
	row = _get_version_row(quotation, version_no)
	fmt = (fmt or "json").lower()
	base = f"{quotation}-v{row.version_no}".replace("/", "-")

	if fmt == "json":
		payload = {
			"quotation": quotation,
			"version_no": row.version_no,
			"version_date": str(row.version_date),
			"saved_by": row.saved_by,
			"changes": row.changes,
			"snapshot": _load_json(row.snapshot),
		}
		frappe.local.response.filename = f"{base}.json"
		frappe.local.response.filecontent = json.dumps(payload, indent=2, default=str)
		frappe.local.response.type = "download"
	elif fmt == "html":
		frappe.local.response.filename = f"{base}.html"
		frappe.local.response.filecontent = render_version_html(row, standalone=True)
		frappe.local.response.type = "download"
	elif fmt == "pdf":
		content = _html_to_pdf(render_version_html(row, standalone=True))
		frappe.local.response.filename = f"{base}.pdf"
		frappe.local.response.filecontent = content
		frappe.local.response.type = "pdf"
	else:
		frappe.throw(_("Unsupported format: {0}").format(fmt))


def _html_to_pdf(html: str) -> bytes:
	"""wkhtmltopdf when installed, else WeasyPrint (bundled with Frappe v16)."""
	import shutil

	if shutil.which("wkhtmltopdf"):
		from frappe.utils.pdf import get_pdf

		try:
			return get_pdf(html)
		except OSError:
			frappe.log_error(title="Quotation Version PDF (wkhtmltopdf)")

	try:
		from weasyprint import HTML

		return HTML(string=html, base_url=frappe.utils.get_url()).write_pdf()
	except Exception:
		frappe.log_error(title="Quotation Version PDF")
		frappe.throw(_("PDF generation failed. Please check the Error Log."))


# ─── HTML rendering ──────────────────────────────────────────────────────────

VERSION_TEMPLATE = """
<style>
	.qv-print table.qv-grid { width:100%; border-collapse:collapse; }
	.qv-print table.qv-grid th, .qv-print table.qv-grid td { border:1px solid #999; padding:5px 6px; vertical-align:top; }
	.qv-print table.qv-grid th { background:#f3f3f3; font-weight:bold; }
	.qv-print .r { text-align:right; }
	.qv-print .c { text-align:center; }
	.qv-print .l { text-align:left; }
</style>
<div class="qv-print" style="font-family: Arial, Helvetica, sans-serif; font-size: 12px; color: #222;">
	<h2 style="margin:0 0 4px;">{{ _("Quotation") }} {{ s.name }}</h2>
	<div style="color:#666; margin-bottom:12px;">
		{{ _("Version") }} {{ v.version_no }} &middot; {{ v.version_date_fmt }} &middot; {{ v.saved_by_name }}
	</div>

	<table style="width:100%; border-collapse:collapse; margin-bottom:12px;">
		<tr>
			<td style="vertical-align:top; width:50%;">
				<b>{{ _("Customer") }}:</b> {{ s.customer_name or s.party_name or "" }}<br>
				{% if s.party_name and s.customer_name and s.party_name != s.customer_name %}<span style="color:#666;">{{ s.party_name }}</span><br>{% endif %}
				{% if s.contact_display %}<b>{{ _("Contact") }}:</b> {{ s.contact_display }}<br>{% endif %}
				{% if s.contact_mobile %}<b>{{ _("Mobile") }}:</b> {{ s.contact_mobile }}<br>{% endif %}
				{% if s.address_display %}<div style="margin-top:4px;">{{ s.address_display | safe }}</div>{% endif %}
			</td>
			<td style="vertical-align:top; text-align:right;">
				<b>{{ _("Company") }}:</b> {{ s.company or "" }}<br>
				<b>{{ _("Date") }}:</b> {{ fdate(s.transaction_date) }}<br>
				{% if s.valid_till %}<b>{{ _("Valid Till") }}:</b> {{ fdate(s.valid_till) }}<br>{% endif %}
				{% if s.custom_sales_person %}<b>{{ _("Sales Person") }}:</b> {{ s.custom_sales_person }}<br>{% endif %}
				<b>{{ _("Status") }}:</b> {{ s.status or "" }}
			</td>
		</tr>
	</table>

	<table class="qv-grid">
		<thead>
			<tr>
				<th class="c" style="width:5%;">#</th><th class="l">{{ _("Item") }}</th>
				<th class="r" style="width:8%;">{{ _("Qty") }}</th><th class="c" style="width:8%;">{{ _("UOM") }}</th>
				<th class="r" style="width:16%;">{{ _("Rate") }}</th><th class="r" style="width:18%;">{{ _("Amount") }}</th>
			</tr>
		</thead>
		<tbody>
		{% for it in (s["items"] or []) %}
			<tr>
				<td class="c">{{ loop.index }}</td>
				<td><b>{{ it.item_code }}</b>{% if it.item_name and it.item_name != it.item_code %}<br>{{ it.item_name }}{% endif %}</td>
				<td class="r">{{ it.qty }}</td>
				<td class="c">{{ it.uom or "" }}</td>
				<td class="r">{{ money(it.rate) }}</td>
				<td class="r">{{ money(it.amount) }}</td>
			</tr>
		{% endfor %}
		</tbody>
	</table>

	{% if s.taxes %}
	<table class="qv-grid" style="margin-top:10px;">
		<thead><tr><th class="l">{{ _("Tax") }}</th><th class="r" style="width:16%;">{{ _("Rate") }}</th><th class="r" style="width:18%;">{{ _("Amount") }}</th></tr></thead>
		<tbody>
		{% for t in s.taxes %}
			<tr><td>{{ t.description or t.account_head }}</td><td class="r">{{ t.rate }}%</td><td class="r">{{ money(t.tax_amount) }}</td></tr>
		{% endfor %}
		</tbody>
	</table>
	{% endif %}

	<table class="qv-grid" style="width:45%; margin-left:55%; margin-top:10px;">
		<tr><td>{{ _("Net Total") }}</td><td class="r">{{ money(s.net_total or s.total) }}</td></tr>
		{% if s.total_taxes_and_charges %}<tr><td>{{ _("Taxes") }}</td><td class="r">{{ money(s.total_taxes_and_charges) }}</td></tr>{% endif %}
		{% if s.discount_amount %}<tr><td>{{ _("Discount") }}</td><td class="r">- {{ money(s.discount_amount) }}</td></tr>{% endif %}
		<tr style="font-weight:bold; background:#f3f3f3;"><td>{{ _("Grand Total") }}</td><td class="r">{{ money(s.rounded_total or s.grand_total) }}</td></tr>
	</table>

	{% if s.terms %}<div style="margin-top:14px;"><b>{{ _("Terms") }}</b><div>{{ s.terms | safe }}</div></div>{% endif %}
</div>
"""


def render_version_html(row, standalone: bool = False) -> str:
	s = frappe._dict(_load_json(row.snapshot) or {})
	s["items"] = [frappe._dict(r) for r in (s.get("items") or [])]
	s["taxes"] = [frappe._dict(r) for r in (s.get("taxes") or [])]
	currency = s.get("currency")

	v = frappe._dict(row)
	v.version_date_fmt = format_datetime(row.version_date) if row.version_date else ""
	v.saved_by_name = frappe.utils.get_fullname(row.saved_by) if row.saved_by else ""

	# Autoescaping env: snapshot values are user input. Only address/terms
	# (HTML that Frappe already sanitizes on save) are marked |safe.
	from jinja2.sandbox import SandboxedEnvironment

	env = SandboxedEnvironment(autoescape=True)
	html = env.from_string(VERSION_TEMPLATE).render(
		{
			"_": _,
			"s": s,
			"v": v,
			"money": lambda x: fmt_money(flt(x), currency=currency),
			"fdate": lambda d: format_date(d) if d else "",
		},
	)
	if standalone:
		title = frappe.utils.escape_html(f"{s.get('name', '')} v{row.version_no}")
		html = f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title}</title></head><body>{html}</body></html>'
	return html


@frappe.whitelist()
def get_customer_item_rate(
    customer: str | None = None,
    item_code: str | None = None,
    current_quotation: str | None = None,
) -> float:
    """Rate from this customer's latest quotation containing this item (0 if none)."""
    if not customer or not item_code:
        return 0.0

    conditions = "q.party_name = %s AND qi.item_code = %s AND q.docstatus < 2"
    values = [customer, item_code]

    if current_quotation and not current_quotation.startswith("new-"):
        conditions += " AND q.name != %s"
        values.append(current_quotation)

    rows = frappe.db.sql(
        f"""
        SELECT qi.rate
        FROM `tabQuotation Item` qi
        JOIN `tabQuotation` q ON q.name = qi.parent
        WHERE {conditions}
        ORDER BY q.creation DESC
        LIMIT 1
        """,
        tuple(values),
    )
    return flt(rows[0][0]) if rows else 0.0