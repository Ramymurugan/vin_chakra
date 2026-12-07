import re

import frappe
from frappe import _
from frappe.desk.form.assign_to import add as add_assign
from frappe.desk.form.assign_to import set_status as set_assignment_status

ABBR_PATTERN = re.compile(r"[A-Z]{2}")

# Core team: the Active Employees with "Assign to Core Team" ticked on the Employee page. Only
# they are assigned (by vin_chakra.api.enforce_branch_assignment) to a new ticket, together with
# that branch's Chief Technician. Tick or untick the box to add or remove someone. They stay
# assigned when a technician takes the ticket, and they cannot be assigned by hand.
CORE_TEAM_FIELD = "custom_assign_to_core_team"
TICKET_DOCTYPES = ["HD Ticket"]


def get_core_assignees() -> list:
    """Users of Active Employees with "Assign to Core Team" ticked (enabled users or not)."""
    return sorted(set(frappe.get_all(
        "Employee",
        filters={CORE_TEAM_FIELD: 1, "status": "Active", "user_id": ["is", "set"]},
        pluck="user_id",
    )))


def get_enabled_core_assignees() -> list:
    """The ticked Employees whose User is enabled: the ones actually assigned."""
    core = get_core_assignees()
    enabled = set(frappe.get_all("User", filters={"name": ["in", core or [""]], "enabled": 1}, pluck="name"))
    return [u for u in core if u in enabled]


def assign_users_to_ticket(ticket_name: str, users: list, doctype: str = "HD Ticket") -> None:
    """Assign `users` to the ticket, skipping those already assigned. Runs as Administrator
    with the core_team_assigning flag, so it works for Guest-created tickets, is not refused
    by block_core_team_assignment and does not trigger the technician hand-over."""
    original_user = frappe.session.user
    previous = (frappe.flags.get("core_team_assigning"), frappe.flags.get("in_auto_assignment"))
    frappe.set_user("Administrator")
    frappe.flags.core_team_assigning = True
    frappe.flags.in_auto_assignment = True
    try:
        current = set(get_open_assignees(doctype, ticket_name))
        for user in users:
            if not user or user in current:
                continue
            try:
                add_assign({"assign_to": [user], "doctype": doctype, "name": ticket_name})
                current.add(user)
            except Exception:
                frappe.log_error(frappe.get_traceback(), f"Ticket auto-assign failed: {user}")
    finally:
        frappe.flags.core_team_assigning, frappe.flags.in_auto_assignment = previous
        frappe.set_user(original_user)


def assign_core_team(ticket_name: str, doctype: str = "HD Ticket") -> None:
    """Assign the core team (Employees with "Assign to Core Team" ticked) to a ticket. Can be called
    from anywhere, e.g. api.enforce_branch_assignment on ticket create."""
    assign_users_to_ticket(ticket_name, get_enabled_core_assignees(), doctype)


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

    core = set(get_core_assignees())
    return [u for u in assignees if u and u not in core and _is_technician(u)]


def block_core_team_assignment(todo, method=None):
    """ToDo before_insert: the core team is assigned only by enforce_branch_assignment
    (flag core_team_assigning). A manual assignment is refused; one made by an Assignment
    Rule or other automation is dropped quietly so ticket creation is not blocked."""
    if todo.reference_type not in TICKET_DOCTYPES or todo.status != "Open":
        return
    if frappe.flags.get("core_team_assigning") or todo.allocated_to not in get_core_assignees():
        return
    if todo.get("assignment_rule") or frappe.flags.get("in_auto_assignment"):
        todo.status = "Cancelled"
        return
    frappe.throw(
        _("{0} is in the core team and cannot be assigned to tickets.").format(
            frappe.utils.get_fullname(todo.allocated_to)
        ),
        title=_("Not Allowed"),
    )


def hand_over_to_technician(reference_type, reference_name, description=None):
    """Once a technician is on the ticket, the Chief Technicians (and anyone else who is not
    a technician) are unassigned. The core team stays assigned."""
    if frappe.flags.get("core_team_assigning"):
        return

    current = get_open_assignees(reference_type, reference_name)
    technicians = get_ticket_technicians(current)
    if not technicians:
        return

    core = set(get_core_assignees())
    to_remove = [u for u in current if u not in technicians and u not in core]
    if not to_remove:
        return

    previous = (frappe.flags.get("core_team_assigning"), frappe.flags.get("in_auto_assignment"))
    # in_auto_assignment: validate_todo_assignment must not block these system changes
    frappe.flags.core_team_assigning = True
    frappe.flags.in_auto_assignment = True
    try:
        for user in to_remove:
            set_assignment_status(reference_type, reference_name, assign_to=user, status="Cancelled", ignore_permissions=True)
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
