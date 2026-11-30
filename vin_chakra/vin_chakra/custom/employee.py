import json
import re

import frappe
from frappe import _
from frappe.desk.form.assign_to import add as add_assignment

ABBR_PATTERN = re.compile(r"[A-Z]{2}")

CORE_ASSIGNEES = [
    "Administrator",
    "ponsakthivel@vintrosys.com",
    "vp7977273@gmail.com",
    "ceo@sreechakrasewing.com",
]
TICKET_DOCTYPES = ["HD Ticket"]


def normalize_abbr(value: str | None) -> str:
    """Trim and uppercase an abbreviation. Returns an empty string for blank values."""
    return (value or "").strip().upper()


def is_valid_abbr(value: str | None) -> bool:
    return bool(ABBR_PATTERN.fullmatch(value or ""))

def validate_abbr(doc, method=None):
    abbr = normalize_abbr(doc.get("custom_abbr"))
    doc.custom_abbr = abbr or None

    # 1. In-use protection FIRST (blank pannaalum protect aaganum)
    if not doc.is_new() and doc.has_value_changed("custom_abbr"):
        before = doc.get_doc_before_save()
        old_abbr = normalize_abbr(before.get("custom_abbr") if before else None)
        if old_abbr and old_abbr != abbr:
            from vin_chakra.vin_chakra.custom.sales_invoice import abbr_in_use

            if abbr_in_use(old_abbr):
                frappe.throw(
                    _("Abbreviation {0} cannot be changed because Sales Invoices were already numbered with it.").format(
                        frappe.bold(old_abbr)
                    ),
                    title=_("Abbreviation In Use"),
                )

    if not abbr:
        return

    if not is_valid_abbr(abbr):
        frappe.throw(
            _("Abbreviation {0} is invalid. It must be exactly two letters, for example AB.").format(frappe.bold(abbr)),
            title=_("Invalid Abbreviation"),
        )

    duplicate = frappe.db.get_value(
        "Employee",
        {"custom_abbr": abbr, "name": ("!=", doc.name or "")},
        ["name", "employee_name"],
        as_dict=True,
    )
    if duplicate:
        frappe.throw(
            _("Abbreviation {0} is already used by employee {1} ({2}).").format(
                frappe.bold(abbr), duplicate.name, duplicate.employee_name
            ),
            title=_("Duplicate Abbreviation"),
        )


def ensure_core_team(reference_type, reference_name, assignees=None, description=None):
    """Add the core team to a ticket when one of `assignees` (default: everyone currently
    assigned) is an Employee with 'Assign Core Team' ticked. Returns the users newly assigned."""
    if frappe.flags.get("core_team_assigning"):
        return []

    if assignees is None:
        assignees = json.loads(frappe.db.get_value(reference_type, reference_name, "_assign") or "[]")

    triggers = [u for u in assignees if u and u not in CORE_ASSIGNEES]
    if not triggers or not frappe.db.exists(
        "Employee", {"user_id": ("in", triggers), "custom_assign_core_team": 1}
    ):
        frappe.logger("core_team").info(f"{reference_name}: no flagged employee among {triggers}")
        return []

    users = frappe.get_all(
        "User", filters={"name": ("in", CORE_ASSIGNEES), "enabled": 1}, pluck="name"
    )
    missing = set(CORE_ASSIGNEES) - set(users)
    if missing:
        frappe.log_error(
            title="Core team assignment: users missing/disabled",
            message=f"{reference_name}: {', '.join(sorted(missing))}",
        )

    already = frappe.get_all(
        "ToDo",
        filters={
            "reference_type": reference_type,
            "reference_name": reference_name,
            "status": "Open",
            "allocated_to": ("in", users or [""]),
        },
        pluck="allocated_to",
    )
    to_assign = [u for u in users if u not in already]
    if not to_assign:
        return []

    frappe.flags.core_team_assigning = True
    try:
        add_assignment(
            {
                "doctype": reference_type,
                "name": reference_name,
                "assign_to": to_assign,
                "description": description or _("Core team assignment"),
            }
        )
    finally:
        frappe.flags.core_team_assigning = False
    return to_assign


def assign_core_team_on_ticket(doc, method=None):
    """ToDo after_insert: a flagged technician was assigned, so add the core team."""
    if doc.reference_type not in TICKET_DOCTYPES or not doc.reference_name:
        return
    if doc.status != "Open" or not doc.allocated_to:
        return
    ensure_core_team(doc.reference_type, doc.reference_name, [doc.allocated_to], doc.description)