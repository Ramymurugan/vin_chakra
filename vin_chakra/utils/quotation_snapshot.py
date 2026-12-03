"""Quotation version history.

- Customer (party) is locked once the Quotation exists.
- Every save stores a JSON snapshot row in the `custom_version_history` child table.
- Whitelisted helpers to list/filter versions, fetch a snapshot for restore, and
  download a version as JSON / HTML / PDF.
"""

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, fmt_money, format_date, format_datetime, getdate, now_datetime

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

# Top-level fields ignored when computing the "changes" summary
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


def store_snapshot(doc, method=None):
	"""on_update / on_update_after_submit: store a snapshot of the saved Quotation."""
	if not doc.meta.has_field(TABLE_FIELD):
		return

	snapshot = _build_snapshot(doc)
	rows = sorted(doc.get(TABLE_FIELD) or [], key=lambda r: cint(r.version_no))
	previous = _load_json(rows[-1].snapshot) if rows else None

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
			"changes": _summarize_changes(doc, previous, snapshot),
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


def _summarize_changes(doc, previous: dict | None, current: dict) -> str:
	if not previous:
		return _("Initial version")

	changed = []
	for df in doc.meta.fields:
		key = df.fieldname
		if key in SUMMARY_IGNORE or df.fieldtype in frappe.model.no_value_fields:
			continue
		old, new = previous.get(key), current.get(key)
		if df.fieldtype in frappe.model.table_fields:
			old_rows = [_strip_row(r) for r in (old or [])]
			new_rows = [_strip_row(r) for r in (new or [])]
			if old_rows != new_rows:
				changed.append(f"{_(df.label or key)} ({len(old_rows)} → {len(new_rows)} rows)")
		elif (old in (None, "") and new in (None, "")) or old == new:
			continue
		elif df.fieldtype in ("Currency", "Float", "Percent", "Int", "Check") and flt(old) == flt(new):
			continue
		else:
			changed.append(_(df.label or key))

	if not changed:
		return _("No field changes")
	extra = len(changed) - 8
	text = ", ".join(changed[:8])
	return text + (_(" and {0} more").format(extra) if extra > 0 else "")


def _get_quotation(quotation: str, ptype: str = "read"):
	doc = frappe.get_doc("Quotation", quotation)
	doc.check_permission(ptype)
	return doc


def _get_version_row(quotation: str, version_no: int):
	_get_quotation(quotation)
	row = frappe.db.get_value(
		CHILD_DOCTYPE,
		{"parent": quotation, "parenttype": "Quotation", "parentfield": TABLE_FIELD, "version_no": cint(version_no)},
		["version_no", "version_date", "saved_by", "changes", "snapshot"],
		as_dict=True,
	)
	if not row:
		frappe.throw(_("Version {0} not found for {1}").format(version_no, quotation), frappe.DoesNotExistError)
	return row


# ─── Whitelisted API ─────────────────────────────────────────────────────────

@frappe.whitelist()
def get_versions(
	quotation: str,
	from_date: str | None = None,
	to_date: str | None = None,
	user: str | None = None,
	filter_quotation: str | None = None,
) -> list[dict]:
	"""List versions (without snapshot payload) of ALL quotations of the same customer,
	newest first, filtered by date range / user / a single quotation."""
	doc = _get_quotation(quotation)

	# Quotations of this customer the user may read (get_list applies permission rules)
	q_filters = {"quotation_to": doc.quotation_to, "party_name": doc.party_name}
	if filter_quotation:
		q_filters["name"] = filter_quotation
	quotations = {
		q.name: q
		for q in frappe.get_list(
			"Quotation",
			filters=q_filters,
			fields=["name", "transaction_date", "docstatus", "status"],
			limit_page_length=0,
		)
	}
	if not quotations:
		return []

	filters = {"parent": ["in", list(quotations)], "parenttype": "Quotation", "parentfield": TABLE_FIELD}
	if from_date and to_date:
		filters["version_date"] = ["between", [f"{getdate(from_date)} 00:00:00", f"{getdate(to_date)} 23:59:59.999999"]]
	elif from_date:
		filters["version_date"] = [">=", f"{getdate(from_date)} 00:00:00"]
	elif to_date:
		filters["version_date"] = ["<=", f"{getdate(to_date)} 23:59:59.999999"]
	if user:
		filters["saved_by"] = user

	rows = frappe.get_all(
		CHILD_DOCTYPE,
		filters=filters,
		fields=["parent as quotation", "version_no", "version_date", "saved_by", "changes"],
		order_by="version_date desc, version_no desc",
		limit_page_length=0,
	)

	latest = {}
	for r in rows:
		latest[r.quotation] = max(latest.get(r.quotation, 0), r.version_no)
	# "Current" must be the true latest version, even if filters hide it
	if latest:
		for name, max_no in frappe.db.sql(
			f"""select parent, max(version_no) from `tab{CHILD_DOCTYPE}`
			where parenttype='Quotation' and parentfield=%s and parent in %s group by parent""",
			(TABLE_FIELD, tuple(latest)),
		):
			latest[name] = cint(max_no)

	for r in rows:
		q = quotations[r.quotation]
		r["saved_by_name"] = frappe.utils.get_fullname(r.saved_by) if r.saved_by else ""
		r["is_latest"] = r.version_no == latest.get(r.quotation)
		r["quotation_docstatus"] = q.docstatus
		r["quotation_status"] = q.status
		r["transaction_date"] = q.transaction_date
	return rows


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
		from frappe.utils.pdf import get_pdf

		try:
			content = get_pdf(render_version_html(row, standalone=True))
		except OSError:
			frappe.log_error(title="Quotation Version PDF")
			frappe.throw(_("PDF generation failed. Please make sure wkhtmltopdf is installed on the server."))
		frappe.local.response.filename = f"{base}.pdf"
		frappe.local.response.filecontent = content
		frappe.local.response.type = "pdf"
	else:
		frappe.throw(_("Unsupported format: {0}").format(fmt))


# ─── HTML rendering ──────────────────────────────────────────────────────────

VERSION_TEMPLATE = """
<div class="qv-print" style="font-family: Arial, Helvetica, sans-serif; font-size: 12px; color: #222;">
	<h2 style="margin:0 0 4px;">{{ _("Quotation") }} {{ s.name }}</h2>
	<div style="color:#666; margin-bottom:12px;">
		{{ _("Version") }} {{ v.version_no }} &middot; {{ v.version_date_fmt }} &middot; {{ v.saved_by_name }}
		{% if v.changes %}<br>{{ _("Changes") }}: {{ v.changes }}{% endif %}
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

	<table style="width:100%; border-collapse:collapse;" border="1" cellpadding="5">
		<thead style="background:#f3f3f3;">
			<tr>
				<th>#</th><th style="text-align:left;">{{ _("Item") }}</th>
				<th style="text-align:right;">{{ _("Qty") }}</th><th>{{ _("UOM") }}</th>
				<th style="text-align:right;">{{ _("Rate") }}</th><th style="text-align:right;">{{ _("Amount") }}</th>
			</tr>
		</thead>
		<tbody>
		{% for it in (s["items"] or []) %}
			<tr>
				<td>{{ loop.index }}</td>
				<td><b>{{ it.item_code }}</b>{% if it.item_name and it.item_name != it.item_code %}<br>{{ it.item_name }}{% endif %}</td>
				<td style="text-align:right;">{{ it.qty }}</td>
				<td>{{ it.uom or "" }}</td>
				<td style="text-align:right;">{{ money(it.rate) }}</td>
				<td style="text-align:right;">{{ money(it.amount) }}</td>
			</tr>
		{% endfor %}
		</tbody>
	</table>

	{% if s.taxes %}
	<table style="width:100%; border-collapse:collapse; margin-top:10px;" border="1" cellpadding="5">
		<thead style="background:#f3f3f3;"><tr><th style="text-align:left;">{{ _("Tax") }}</th><th style="text-align:right;">{{ _("Rate") }}</th><th style="text-align:right;">{{ _("Amount") }}</th></tr></thead>
		<tbody>
		{% for t in s.taxes %}
			<tr><td>{{ t.description or t.account_head }}</td><td style="text-align:right;">{{ t.rate }}%</td><td style="text-align:right;">{{ money(t.tax_amount) }}</td></tr>
		{% endfor %}
		</tbody>
	</table>
	{% endif %}

	<table style="width:45%; margin-left:55%; margin-top:10px; border-collapse:collapse;" cellpadding="4">
		<tr><td>{{ _("Net Total") }}</td><td style="text-align:right;">{{ money(s.net_total or s.total) }}</td></tr>
		{% if s.total_taxes_and_charges %}<tr><td>{{ _("Taxes") }}</td><td style="text-align:right;">{{ money(s.total_taxes_and_charges) }}</td></tr>{% endif %}
		{% if s.discount_amount %}<tr><td>{{ _("Discount") }}</td><td style="text-align:right;">- {{ money(s.discount_amount) }}</td></tr>{% endif %}
		<tr style="font-weight:bold; border-top:1px solid #999;"><td>{{ _("Grand Total") }}</td><td style="text-align:right;">{{ money(s.rounded_total or s.grand_total) }}</td></tr>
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
