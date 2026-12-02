import re

import frappe
from frappe import _
from frappe.desk.form.assign_to import add as add_assignment
from frappe.desk.form.assign_to import set_status as set_assignment_status

ABBR_PATTERN = re.compile(r"[A-Z]{2}")

# Assigned to every new ticket with the Branch's Chief Technician(s), and unassigned once a
# technician is assigned unless that technician's Employee has 'Assign Core Team' ticked.
CORE_ASSIGNEES = [
    "Administrator",
    "ponsakthivel@vintrosys.com",  # ERP Admin
    "vp7977273@gmail.com",  # Vishnu
    "ceo@sreechakrasewing.com",  # CEO
    "frontofficescs04@gmail.com",  # Arockya
]
CORE_TEAM_FIELD = "custom_assign_core_team"  # Employee checkbox "Assign Core Team"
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


def get_open_assignees(reference_type, reference_name):
    """Users with an open ToDo on the document, oldest first. Read from ToDo rather than
    `_assign`, which is only refreshed after a new ToDo's after_insert hooks have run."""
    users = frappe.get_all(
        "ToDo",
        filters={"reference_type": reference_type, "reference_name": reference_name, "status": "Open"},
        pluck="allocated_to",
        order_by="creation asc",
    )
    return list(dict.fromkeys(u for u in users if u))


def get_ticket_technicians(assignees):
    """The technicians among `assignees`: not core team, not Chief Technician / manager."""
    from vin_chakra.vin_chakra.custom.hd_ticket import _is_technician

    return [u for u in assignees if u and u not in CORE_ASSIGNEES and _is_technician(u)]


def wants_core_team(technicians):
    """True when one of `technicians` is an Employee with 'Assign Core Team' ticked."""
    return bool(technicians) and bool(
        frappe.db.exists("Employee", {"user_id": ("in", technicians), CORE_TEAM_FIELD: 1})
    )


def add_core_team(reference_type, reference_name, description=None):
    """Assign the enabled core team members not yet on the document. Returns the users added."""
    users = frappe.get_all("User", filters={"name": ("in", CORE_ASSIGNEES), "enabled": 1}, pluck="name")
    missing = set(CORE_ASSIGNEES) - set(users)
    if missing:
        frappe.log_error(
            title="Core team assignment: users missing/disabled",
            message=f"{reference_name}: {', '.join(sorted(missing))}",
        )

    current = get_open_assignees(reference_type, reference_name)
    to_assign = [u for u in users if u not in current]
    if not to_assign:
        return []

    previous = frappe.flags.get("core_team_assigning")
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
        frappe.flags.core_team_assigning = previous
    return to_assign


def hand_over_to_technician(reference_type, reference_name, description=None):
    """Once a technician is on the ticket, the Chief Technician(s) and the core team
    (CEO, ERP Admin, Administrator, Vishnu, Arockya) are unassigned. The core team stays,
    or is added back, only when one of the technicians has 'Assign Core Team' ticked."""
    if frappe.flags.get("core_team_assigning"):
        return

    current = get_open_assignees(reference_type, reference_name)
    technicians = get_ticket_technicians(current)
    if not technicians:
        return

    keep_core = wants_core_team(technicians)
    to_remove = [u for u in current if u not in technicians and not (keep_core and u in CORE_ASSIGNEES)]

    previous = (frappe.flags.get("core_team_assigning"), frappe.flags.get("in_auto_assignment"))
    # in_auto_assignment: validate_todo_assignment must not block these system changes
    frappe.flags.core_team_assigning = True
    frappe.flags.in_auto_assignment = True
    try:
        for user in to_remove:
            set_assignment_status(reference_type, reference_name, assign_to=user, status="Cancelled", ignore_permissions=True)
        if keep_core:
            add_core_team(reference_type, reference_name, description)
    finally:
        frappe.flags.core_team_assigning, frappe.flags.in_auto_assignment = previous


def assign_core_team_on_ticket(doc, method=None):
    """ToDo after_insert: when a technician is assigned to a ticket, hand it over to them
    (see hand_over_to_technician)."""
    if doc.reference_type not in TICKET_DOCTYPES or not doc.reference_name:
        return
    if doc.status != "Open" or not doc.allocated_to:
        return
    hand_over_to_technician(doc.reference_type, doc.reference_name, doc.description)
