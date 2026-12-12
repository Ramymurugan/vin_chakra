import json

import frappe
from vin_chakra.api import get_branches
from vin_chakra.vin_chakra.custom.employee import get_core_assignees
from vin_chakra.technician_api import enrich_tickets_customer_details

# Whose attendance the Attendance tab shows; the first one is the default
ATTENDANCE_PERSON_TYPES = ("Technician", "Sales Person")


REGION_FIELD = "custom_region"   # Branch's Region field


def get_allowed_branches(user=None):
    """(branches, default) the user is limited to, or (None, None) for every branch.

    - Administrator, and System Managers who are NOT Chief Technicians: every branch.
    - Core team (Active Employee with "Assign to Core Team" ticked): every branch, even as a
      Chief Technician and even with no Employee branch.
    - Chief Technician (even if also System Manager): own Employee branch + every branch
      of that branch's Region. Default = own Employee branch.
    - Chief Technician with no Employee branch / Branch User Permission: nothing (fail closed).
    """
    user = user or frappe.session.user
    roles = frappe.get_roles(user)

    if user == "Administrator" or ("System Manager" in roles and "Chief Technician" not in roles):
        return None, None

    # The core team is assigned to the tickets of every branch, so they see every branch
    if user in get_core_assignees():
        return None, None

    employee_branch = frappe.db.get_value("Employee", {"user_id": user, "status": "Active"}, "branch")
    if employee_branch:
        region = frappe.db.get_value("Branch", employee_branch, REGION_FIELD)
        region_branches = []
        if region:
            region_branches = frappe.get_all(
                "Branch", filters={REGION_FIELD: region}, pluck="name", ignore_permissions=True
            )
        allowed = sorted(set(region_branches) | {employee_branch})
        return allowed, employee_branch

    branch_permissions = frappe.permissions.get_user_permissions(user).get("Branch") or []
    allowed, default = frappe.permissions.filter_allowed_docs_for_doctype(branch_permissions, "HD Ticket")
    if allowed:
        return sorted(allowed), default

    return ["__no_branch__"], None

def get_region_branches(group_branch):
    """If `group_branch` is an "All <Region>" Branch (e.g. All Chennai), return the branches in
    that region. Returns None when it is a normal branch."""
    if not group_branch.startswith("All "):
        return None
    # The region comes from the "All" branch's own Region field, else from its name
    region = frappe.db.get_value("Branch", group_branch, REGION_FIELD) or group_branch[len("All "):]
    branches = frappe.get_all(
        "Branch",
        filters={REGION_FIELD: region, "name": ["!=", group_branch]},
        pluck="name",
        ignore_permissions=True,
    )
    return sorted(branches)


def get_branch_filter(branch):
    """The Branches to filter on: the chosen one (or, for "All <Region>", every branch in that
    region), else every branch the user is limited to, else None for All Branches."""
    allowed = get_allowed_branches()[0]
    if branch in (None, "", "None", "null", "undefined"):
        return allowed
    if not frappe.db.exists("Branch", branch):
        frappe.throw("The selected Branch does not exist.")

    region_branches = get_region_branches(branch)
    if region_branches is not None:
        if allowed is not None:
            region_branches = [b for b in region_branches if b in allowed]
        # An empty list would mean "All Branches" to the callers, so use a name that matches nothing
        return region_branches or ["__no_branch_in_region__"]

    if allowed is not None and branch not in allowed:
        frappe.throw(f"You are not permitted to view Branch {frappe.utils.escape_html(branch)}.", frappe.PermissionError)
    return [branch]

@frappe.whitelist()
def technician_query(doctype, txt, searchfield, start, page_len, filters=None):
    """Technician dropdown: users whose Employee record is in the chosen Branch
    ("All <Region>" = every branch of that region). No Branch = all users, as before."""
    if not (frappe.has_permission("HD Ticket", "read") and ("Chief Technician" in frappe.get_roles() or "System Manager" in frappe.get_roles())):
        frappe.throw("You are not permitted to access this dashboard.")

    filters = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
    branches = get_branch_filter(filters.get("branch") or None)

    values = {"txt": f"%{txt}%", "start": int(start), "page_len": int(page_len)}
    branch_join, branch_cond = "", ""
    if branches:
        branch_join = "JOIN `tabEmployee` e ON e.user_id = u.name AND e.status = 'Active'"
        branch_cond = "AND e.branch IN %(branches)s"
        values["branches"] = tuple(branches)

    return frappe.db.sql(f"""
        SELECT DISTINCT u.name, u.full_name
        FROM `tabUser` u
        {branch_join}
        WHERE u.enabled = 1 AND u.name NOT IN ('Administrator', 'Guest')
            AND (u.name LIKE %(txt)s OR u.full_name LIKE %(txt)s)
            {branch_cond}
        ORDER BY u.full_name
        LIMIT %(start)s, %(page_len)s
    """, values)

@frappe.whitelist()
def get_branch_options() -> dict:
    """Branch dropdown choices + the branch the dashboard opens on.

    A Chief Technician gets only their own branch + their region's branches, and the
    dashboard opens on their own Employee branch (e.g. Showroom – Madurai).
    """
    if not (frappe.has_permission("HD Ticket", "read") and ("Chief Technician" in frappe.get_roles() or "System Manager" in frappe.get_roles())):
        frappe.throw("You are not permitted to access this dashboard.")

    allowed, permission_default = get_allowed_branches()

    if allowed is None:
        # Unrestricted user (Administrator / System Manager only)
        employee_branch = frappe.db.get_value("Employee", {"user_id": frappe.session.user, "status": "Active"}, "branch")
        return {
            "branches": get_branches(),
            "restricted": False,
            "default_branch": employee_branch or None,
        }

    allowed = [b for b in allowed if b != "__no_branch__"]
    default_branch = permission_default if permission_default in allowed else (allowed[0] if allowed else None)

    return {
        "branches": allowed,
        "restricted": True,
        "default_branch": default_branch,
    }

@frappe.whitelist()
def get_branch_agents(branch=None):
    """Users who may be assigned to a ticket of `branch`: the active Employees of that branch's
    region (a branch without a Region counts as its own region)."""
    if not branch:
        return []
    region = frappe.db.get_value("Branch", branch, "custom_region")
    if region:
        branches = frappe.get_all("Branch", filters={"custom_region": region}, pluck="name")
    else:
        branches = [branch]
    branches = [b for b in branches if not b.startswith("All ")]
    return frappe.get_all(
        "Employee",
        filters={"branch": ["in", branches or [""]], "status": "Active", "user_id": ["is", "set"]},
        pluck="user_id",
    )


def validate_ticket_assignee(doc, method=None):
    """ToDo validate (hooks.py): a ticket can only be assigned to technicians of its branch's region."""
    if doc.reference_type != "HD Ticket" or not doc.allocated_to or doc.status == "Cancelled":
        return
    # The core team is auto-assigned by the system only (employee.block_core_team_assignment)
    if doc.allocated_to in get_core_assignees():
        return
    branch = frappe.db.get_value("HD Ticket", doc.reference_name, "custom_branch")
    if not branch:
        return
    if doc.allocated_to not in get_branch_agents(branch):
        frappe.throw(
            ("{0} is not a technician of Branch {1}, so they can't be assigned to this ticket.").format(
                frappe.utils.get_fullname(doc.allocated_to), branch
            )
        )


@frappe.whitelist()
def get_google_maps_api_key() -> str:
	"""Return the Google Maps API key stored in Google Maps Settings DocType."""
	if not ("Chief Technician" in frappe.get_roles() or "System Manager" in frappe.get_roles()):
		frappe.throw("Not permitted")
	settings = frappe.get_single("Google Maps Settings")
	if not settings.enabled:
		return ""
	return (settings.get_password("api_key", raise_exception=False) or "").strip()


@frappe.whitelist()
def get_dashboard_data(
    date_from: str = None, 
    date_to: str = None, 
    technician: str = None,
    status: str = None,
    priority: str = None,
    ticket_type: str = None,
    search_query: str = None,
    limit_start: int = 0,
    limit_page_length: int = 10,
    view: str = "tickets",
    person_type: str = None,
    sales_person: str = None,
    branch: str = None
):
    if not (frappe.has_permission("HD Ticket", "read") and ("Chief Technician" in frappe.get_roles() or "System Manager" in frappe.get_roles())):
        frappe.throw("You are not permitted to access this dashboard.")
        
    # Sanitize input parameters to normalize empty strings/falsy values
    date_from = date_from if date_from not in (None, "", "None", "null", "undefined") else None
    date_to = date_to if date_to not in (None, "", "None", "null", "undefined") else None
    technician = technician if technician not in (None, "", "None", "null", "undefined") else None
    status = status if status not in (None, "", "None", "null", "undefined") else None
    priority = priority if priority not in (None, "", "None", "null", "undefined") else None
    ticket_type = ticket_type if ticket_type not in (None, "", "None", "null", "undefined") else None
    search_query = search_query if search_query not in (None, "", "None", "null", "undefined") else None
    person_type = person_type if person_type not in (None, "", "None", "null", "undefined") else None
    sales_person = sales_person if sales_person not in (None, "", "None", "null", "undefined") else None
    branches = get_branch_filter(branch)

        
    # Construct base conditions for HD Tickets
    summary_conditions = ["status NOT IN ('Replied', 'Closed')"]
    summary_values = {}
    
    if date_from or date_to:
        date_conds = []
        if date_from:
            date_conds.append("COALESCE(custom_date, DATE(creation)) >= %(date_from)s")
            summary_values["date_from"] = date_from
        if date_to:
            date_conds.append("COALESCE(custom_date, DATE(creation)) <= %(date_to)s")
            summary_values["date_to"] = date_to
            
        subquery_conds = []
        if date_from:
            subquery_conds.append("DATE(timestamp) >= %(date_from)s")
        if date_to:
            subquery_conds.append("DATE(timestamp) <= %(date_to)s")
            
        working_conds = ["status = 'Working'"]
        if date_from:
            working_conds.append("%(today)s >= %(date_from)s")
        if date_to:
            working_conds.append("%(today)s <= %(date_to)s")
        summary_values["today"] = frappe.utils.today()
        
        summary_conditions.append(f"""(
            ({" AND ".join(date_conds)})
            OR name IN (SELECT parent FROM `tabHD Ticket Check Log` WHERE {" AND ".join(subquery_conds)})
            OR ({" AND ".join(working_conds)})
        )""")
    if technician:
        summary_conditions.append("`tabHD Ticket`._assign LIKE %(technician_like)s")
        summary_values["technician_like"] = f'%"{technician}"%'
    if priority:
        summary_conditions.append("priority = %(priority)s")
        summary_values["priority"] = priority
    if ticket_type:
        summary_conditions.append("ticket_type = %(ticket_type)s")
        summary_values["ticket_type"] = ticket_type
    if branches:
        summary_conditions.append("custom_branch IN %(branches)s")
        summary_values["branches"] = tuple(branches)
    if search_query:
        search_escaped = f"%{search_query}%"
        summary_conditions.append("(name LIKE %(search)s OR subject LIKE %(search)s OR custom_customer_name LIKE %(search)s OR customer LIKE %(search)s)")
        summary_values["search"] = search_escaped

    summary_where = " AND ".join(summary_conditions)

    result = {}

    # 1. TICKETS VIEW
    if view == "tickets":
        # Additional filters for status
        ticket_conditions = summary_conditions[:]
        ticket_values = summary_values.copy()
        
        if status:
            ticket_conditions.append("status = %(status)s")
            ticket_values["status"] = status
            
        ticket_where = " AND ".join(ticket_conditions)
        
        # Paginated tickets query
        tickets = frappe.db.sql(f"""
            SELECT name, subject, status, priority, custom_customer_name, custom_customer_mobile_number, custom__secondary_phone_number, custom_address, custom_city__district_, custom_state, custom_machine_name, custom_date, resolution_date, modified, _assign, customer, contact, custom_branch
            FROM `tabHD Ticket`
            WHERE {ticket_where}
            ORDER BY creation DESC
            LIMIT {int(limit_start)}, {int(limit_page_length)}
        """, ticket_values, as_dict=True)
        tickets = enrich_tickets_customer_details(tickets)
        
        # Total count query
        total_count_row = frappe.db.sql(f"""
            SELECT COUNT(name) as count
            FROM `tabHD Ticket`
            WHERE {ticket_where}
        """, ticket_values, as_dict=True)
        total_count = total_count_row[0].count if total_count_row else 0

        # Summary card metrics (total, open, working, resolved, pending)
        _, summary, enabled_statuses = get_status_summary(summary_where, summary_values)

        result = {
            "tickets": tickets,
            "total_count": total_count,
            "summary": summary,
            "enabled_statuses": enabled_statuses,
            # The core team is auto-assigned too; never show them as the technician
            "core_users": get_core_assignees(),
        }

    # 2. ANALYTICS VIEW
    elif view == "analytics":
        # Group status summary (also feeds the summary cards shown above the charts)
        status_summary, summary, enabled_statuses = get_status_summary(summary_where, summary_values)

        # Group priority summary
        priority_summary = frappe.db.sql(f"""
            SELECT priority, COUNT(name) as count
            FROM `tabHD Ticket`
            WHERE {summary_where}
            GROUP BY priority
        """, summary_values, as_dict=True)

        # Leaderboard performance: built from the same tickets as the summary cards and
        # charts, and credited to each ticket's current assignees (`_assign`) — the same
        # rule the Ticket Board's technician filter uses. ToDos cancelled when a ticket is
        # reassigned are not counted, so a technician is never credited with tickets that
        # were handed over to (and resolved by) someone else.
        assigned_tickets = frappe.db.sql(f"""
            SELECT name, status, _assign
            FROM `tabHD Ticket`
            WHERE {summary_where}
        """, summary_values, as_dict=True)

        performance_by_user = {}
        for t in assigned_tickets:
            for user in set(json.loads(t._assign or "[]") or []):
                if technician and user != technician:
                    continue
                p = performance_by_user.setdefault(user, frappe._dict(assigned_to=user, total_assigned=0, total_resolved=0))
                p.total_assigned += 1
                if t.status == "Resolved":
                    p.total_resolved += 1
        performance = sorted(performance_by_user.values(), key=lambda p: p.total_resolved, reverse=True)

        filtered_performance = []
        if performance:
            # Fetch all users carrying the target roles in a single query
            technicians_with_roles = frappe.get_all(
                "Has Role",
                filters={"role": ["in", ["Agent", "TP Agent", "Chief Technician"]]},
                fields=["parent"],
                distinct=True
            )
            allowed_techs = {r.parent for r in technicians_with_roles}
            core_users = set(get_core_assignees())

            for p in performance:
                user = p.assigned_to
                # The core team does not work tickets
                if user in ["Administrator", "admin@example.com"] or user in core_users:
                    continue
                if user in allowed_techs:
                    filtered_performance.append(p)
                
        result = {
            "status_summary": status_summary,
            "priority_summary": priority_summary,
            "performance": filtered_performance,
            "summary": summary,
            "enabled_statuses": enabled_statuses
        }

    # 3. MOVEMENT VIEW
    elif view == "movement":
        movement_conditions = ["cl.latitude IS NOT NULL", "cl.longitude IS NOT NULL"]
        movement_values = {}
        
        if date_from:
            movement_conditions.append("DATE(cl.timestamp) >= %(date_from)s")
            movement_values["date_from"] = date_from
        if date_to:
            movement_conditions.append("DATE(cl.timestamp) <= %(date_to)s")
            movement_values["date_to"] = date_to
        if technician:
            movement_conditions.append("cl.technician = %(technician)s")
            movement_values["technician"] = technician
        if search_query:
            search_escaped = f"%{search_query}%"
            movement_conditions.append("(t.name LIKE %(search)s OR t.subject LIKE %(search)s OR t.custom_customer_name LIKE %(search)s)")
            movement_values["search"] = search_escaped
        if branches:
            movement_conditions.append("t.custom_branch IN %(branches)s")
            movement_values["branches"] = tuple(branches)

        movement_where = " AND ".join(movement_conditions)
        
        movement = frappe.db.sql(f"""
            SELECT 
                cl.name, cl.technician as user, cl.check_type, cl.latitude, cl.longitude, 
                cl.timestamp as creation, cl.parent as ticket, cl.location_address, t.subject, t.custom_customer_name, t.customer, t.contact
            FROM `tabHD Ticket Check Log` cl
            LEFT JOIN `tabHD Ticket` t ON cl.parent = t.name
            WHERE {movement_where}
            ORDER BY cl.timestamp DESC
            LIMIT {int(limit_start)}, {int(limit_page_length)}
        """, movement_values, as_dict=True)
        movement = enrich_tickets_customer_details(movement)
        for m in movement:
            m["customer"] = m.get("custom_customer_name") or m.get("customer") or "N/A"
        
        movement_total_row = frappe.db.sql(f"""
            SELECT COUNT(cl.name) as count
            FROM `tabHD Ticket Check Log` cl
            LEFT JOIN `tabHD Ticket` t ON cl.parent = t.name
            WHERE {movement_where}
        """, movement_values, as_dict=True)
        
        movement_total = movement_total_row[0].count if movement_total_row else 0

        map_points = frappe.db.sql(f"""
            SELECT 
                cl.name, cl.technician as user, cl.check_type, cl.latitude, cl.longitude, 
                cl.timestamp as creation, cl.parent as ticket, cl.location_address, t.subject, t.custom_customer_name, t.customer, t.contact
            FROM `tabHD Ticket Check Log` cl
            LEFT JOIN `tabHD Ticket` t ON cl.parent = t.name
            WHERE {movement_where}
            ORDER BY cl.timestamp ASC
        """, movement_values, as_dict=True)
        map_points = enrich_tickets_customer_details(map_points)
        for mp in map_points:
            mp["customer"] = mp.get("custom_customer_name") or mp.get("customer") or "N/A"
        
        result = {
            "movement": movement,
            "total_count": movement_total,
            "map_points": map_points
        }
        
    # 4. ATTENDANCE VIEW
    elif view == "attendance":
        attendance_conditions = ["1=1"]
        attendance_values = {}

        # Attendance is Employee Checkin, kept per Employee. A Technician is a User, matched
        # through Employee.user_id; a Sales Person is matched through the Employee linked
        # on the Sales Person record. Each type has its own parameter, and one sent for the
        # other type is refused rather than reinterpreted.
        person_type = person_type or ATTENDANCE_PERSON_TYPES[0]
        if person_type not in ATTENDANCE_PERSON_TYPES:
            frappe.throw(f"Invalid Person Type: {person_type}")
        if person_type == "Technician" and sales_person:
            frappe.throw("A Sales Person cannot be used to filter Technician attendance.")
        if person_type == "Sales Person" and technician:
            frappe.throw("A Technician cannot be used to filter Sales Person attendance.")
        if date_from and date_to and frappe.utils.getdate(date_from) > frappe.utils.getdate(date_to):
            frappe.throw("From Date cannot be after To Date.")

        if date_from:
            attendance_conditions.append("DATE(ec.time) >= %(date_from)s")
            attendance_values["date_from"] = date_from
        if date_to:
            attendance_conditions.append("DATE(ec.time) <= %(date_to)s")
            attendance_values["date_to"] = date_to
        # Check-ins have no ticket, so this is the branch on the person's Employee record
        if branches:
            attendance_conditions.append("e.branch IN %(branches)s")
            attendance_values["branches"] = tuple(branches)

        if person_type == "Technician":
            if technician:
                if not frappe.db.exists("User", technician):
                    frappe.throw(f"Technician {technician} does not exist.")
                attendance_conditions.append("e.user_id = %(technician)s")
                attendance_values["technician"] = technician
        else:
            if not frappe.has_permission("Sales Person", "select"):
                frappe.throw("You are not permitted to view Sales Persons.", frappe.PermissionError)
            if sales_person:
                sales_person_doc = frappe.db.get_value("Sales Person", sales_person, ["is_group", "employee"], as_dict=True)
                if not sales_person_doc:
                    frappe.throw(f"Sales Person {sales_person} does not exist.")
                if sales_person_doc.is_group:
                    frappe.throw(f"{sales_person} is a Sales Person group. Select an individual Sales Person.")
                if not sales_person_doc.employee:
                    # Nothing can be attributed to them — don't fall back to everyone's logs
                    return {
                        "attendance": [],
                        "total_count": 0,
                        "message": f"{sales_person} is not linked to an Employee, so no attendance can be shown. Set the Employee on the Sales Person record."
                    }
                attendance_conditions.append("ec.employee = %(employee)s")
                attendance_values["employee"] = sales_person_doc.employee
            else:
                # No one selected: every individual Sales Person that has an Employee
                attendance_conditions.append("""ec.employee IN (
                    SELECT employee FROM `tabSales Person`
                    WHERE is_group = 0 AND IFNULL(employee, '') != ''
                )""")

        attendance_where = " AND ".join(attendance_conditions)
        
        attendance = frappe.db.sql(f"""
            SELECT 
                ec.name, ec.employee, ec.employee_name, ec.time, ec.log_type, ec.latitude, ec.longitude, ec.custom_accuracy, ec.device_id, e.user_id
            FROM `tabEmployee Checkin` ec
            LEFT JOIN `tabEmployee` e ON ec.employee = e.name
            WHERE {attendance_where}
            ORDER BY ec.time DESC
            LIMIT {int(limit_start)}, {int(limit_page_length)}
        """, attendance_values, as_dict=True)
        
        attendance_total_row = frappe.db.sql(f"""
            SELECT COUNT(ec.name) as count
            FROM `tabEmployee Checkin` ec
            LEFT JOIN `tabEmployee` e ON ec.employee = e.name
            WHERE {attendance_where}
        """, attendance_values, as_dict=True)
        
        attendance_total = attendance_total_row[0].count if attendance_total_row else 0
        
        result = {
            "attendance": attendance,
            "total_count": attendance_total
        }

    return result


def get_status_summary(where, values):
    """Ticket counts per status for `where`, plus the summary-card dict built from them."""
    status_counts = frappe.db.sql(f"""
        SELECT status, COUNT(name) as count
        FROM `tabHD Ticket`
        WHERE {where}
        GROUP BY status
    """, values, as_dict=True)

    # Fetch enabled ticket statuses (excluding Replied and Closed)
    enabled_statuses = frappe.cache().get_value("enabled_hd_ticket_statuses")
    if not enabled_statuses:
        enabled_statuses = frappe.get_all(
            "HD Ticket Status",
            filters={
                "enabled": 1,
                "name": ["not in", ["Replied", "Closed"]]
            },
            fields=["name", "color"],
            order_by="order asc, name asc"
        )
        frappe.cache().set_value("enabled_hd_ticket_statuses", enabled_statuses, expires_in_sec=3600)
    else:
        enabled_statuses = frappe.parse_json(enabled_statuses)

    summary = {"Total": 0}
    for status_obj in enabled_statuses:
        summary[status_obj.name] = 0

    for row in status_counts:
        if row.status in summary:
            summary[row.status] = row.count
        summary["Total"] += row.count

    return status_counts, summary, enabled_statuses


IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif")


def get_technician_images(users):
    """
    Get technician images from File DocType.

    Image filename must match Employee name.
    Example: Ramya.jpeg, Surya.png.

    Signature images are excluded.
    """

    users = list(set(u for u in users if u))

    if not users:
        return {}

    # Get Employee details for the selected users
    employees = frappe.get_all(
        "Employee",
        filters={
            "user_id": ["in", users],
            "status": "Active"
        },
        fields=[
            "user_id",
            "employee_name"
        ]
    )

    if not employees:
        return {}

    # Map employee name to user email
    employee_names = {
        e.user_id: (e.employee_name or "").strip().lower()
        for e in employees
    }

    images = {}

    # Get files from File DocType only
    files = frappe.get_all(
        "File",
        filters={
            "is_folder": 0
        },
        fields=[
            "file_name",
            "file_url",
            "attached_to_field",
            "creation"
        ],
        order_by="creation desc"
    )

    for file in files:

        file_name = file.file_name or ""
        file_url = file.file_url or ""

        # Only image files
        if not file_url.lower().endswith(IMAGE_EXTENSIONS):
            continue

        # Exclude agent signature images
        if file.attached_to_field == "custom_agent_signature":
            continue

        # Get filename without extension
        image_name = file_name.rsplit(".", 1)[0].strip().lower()

        if not image_name:
            continue

        # Match image filename with Employee name
        for user, employee_name in employee_names.items():

            if not employee_name:
                continue

            if image_name == employee_name:

                # Newest matching image is selected
                if user not in images:
                    images[user] = file_url

                break

    return images


@frappe.whitelist()
def get_technician_map_data(date, technician=None, customer=None, ticket_status=None):
    if not (frappe.has_permission("HD Ticket", "read") and ("Chief Technician" in frappe.get_roles() or "System Manager" in frappe.get_roles())):
        frappe.throw("You are not permitted to access this dashboard.")
        
    # Sanitize inputs
    date_str = date if date not in (None, "", "None", "null", "undefined") else frappe.utils.today()
    technician = technician if technician not in (None, "", "None", "null", "undefined") else None
    customer = customer if customer not in (None, "", "None", "null", "undefined") else None
    
    # Normalize ticket_status (None vs empty string "")
    if ticket_status in (None, "None", "null", "undefined"):
        ticket_status = None

    # The map has no Branch filter, but a user limited to some branches only sees visits to
    # those branches' tickets
    allowed_branches = get_allowed_branches()[0]

    result = {}

    # 1. Without technician: Latest check log for each technician on the date
    if not technician:
        conditions = ["DATE(cl.timestamp) = %(date)s", "cl.latitude IS NOT NULL", "cl.longitude IS NOT NULL"]
        values = {"date": date_str}
        if allowed_branches:
            conditions.append("t.custom_branch IN %(branches)s")
            values["branches"] = tuple(allowed_branches)

        if customer:
            conditions.append("t.custom_customer_name = %(customer)s")
            values["customer"] = customer
        if ticket_status:
            conditions.append("t.status = %(ticket_status)s")
            values["ticket_status"] = ticket_status
            
        where_clause = " AND ".join(conditions)
        
        # Single DB call to retrieve all logs on this date to avoid N+1 query loop
        query = f"""
            SELECT 
                cl.name, cl.technician as user, cl.latitude, cl.longitude, cl.timestamp as creation, 
                cl.parent as ticket, cl.location_address, t.status, t.custom_customer_name, t.customer, t.contact,
                t.custom_address, t.custom_branch
            FROM `tabHD Ticket Check Log` cl
            LEFT JOIN `tabHD Ticket` t ON cl.parent = t.name
            WHERE {where_clause}
            ORDER BY cl.timestamp DESC
        """
        all_logs = frappe.db.sql(query, values, as_dict=True)
        all_logs = enrich_tickets_customer_details(all_logs)
        for log in all_logs:
            log["customer"] = log.get("custom_customer_name") or log.get("customer") or "N/A"
            # Priority: Customer doctype address (enriched) → HD Ticket custom_address → GPS location_address
            log["display_address"] = (
                log.get("custom_address") or
                log.get("location_address") or
                ""
            )
        
        # Keep only the latest log per technician
        seen_users = set()
        results = []

        for log in all_logs:
            if log.user not in seen_users:
                seen_users.add(log.user)
                results.append(log)

        # Get technician images from File DocType
        images = get_technician_images([r.user for r in results])

        # Add image URL to each technician's result
        for r in results:
            r["image"] = images.get(r.user) or ""

        result = {
            "mode": "all_technicians",
            "markers": results
        }

    # 2. With technician: All completed tickets for technician
    else:
        conditions = ["DATE(cl.timestamp) = %(date)s", "cl.technician = %(technician)s"]
        values = {"date": date_str, "technician": technician}
        if allowed_branches:
            conditions.append("t.custom_branch IN %(branches)s")
            values["branches"] = tuple(allowed_branches)

        if customer:
            conditions.append("(t.custom_customer_name = %(customer)s OR t.customer = %(customer)s)")
            values["customer"] = customer
        
        if ticket_status:
            conditions.append("t.status = %(ticket_status)s")
            values["ticket_status"] = ticket_status
        elif ticket_status == "":
            # "All Statuses" selected, do not filter by status
            pass
        else:
            # Defaults to 'Resolved' if None
            conditions.append("t.status = 'Resolved'")
            
        where_clause = " AND ".join(conditions)
        
        logs = frappe.db.sql(f"""
            SELECT 
                cl.name, cl.check_type, cl.latitude, cl.longitude, cl.timestamp, 
                cl.parent as ticket, cl.location_address, t.status, t.custom_customer_name, t.customer, t.contact,
                t.custom_address, t.custom_branch
            FROM `tabHD Ticket Check Log` cl
            LEFT JOIN `tabHD Ticket` t ON cl.parent = t.name
            WHERE {where_clause}
            ORDER BY cl.timestamp ASC
        """, values, as_dict=True)
        logs = enrich_tickets_customer_details(logs)
        for log in logs:
            log["customer"] = log.get("custom_customer_name") or log.get("customer") or "N/A"
            # Priority: Customer doctype address (enriched) → HD Ticket custom_address → GPS location_address
            log["display_address"] = (
                log.get("custom_address") or
                log.get("location_address") or
                ""
            )
        
        tickets_map = {}
        for log in logs:
            t_id = log.ticket
            if t_id not in tickets_map:
                tickets_map[t_id] = {
                    "ticket": t_id,
                    "customer": log.customer,
                    "branch": log.custom_branch,
                    "status": log.status,
                    "check_in": None,
                    "check_out": None,
                    "latitude": None,
                    "longitude": None,
                    "address": None
                }
            
            if log.check_type == "Check-in" and not tickets_map[t_id]["check_in"]:
                tickets_map[t_id]["check_in"] = log.timestamp
                tickets_map[t_id]["latitude"] = log.latitude
                tickets_map[t_id]["longitude"] = log.longitude
                tickets_map[t_id]["address"] = log.display_address
            elif log.check_type == "Check-out":
                tickets_map[t_id]["check_out"] = log.timestamp
                if not tickets_map[t_id]["latitude"]:
                    tickets_map[t_id]["latitude"] = log.latitude
                    tickets_map[t_id]["longitude"] = log.longitude
                    tickets_map[t_id]["address"] = log.display_address
                    
        visits = []
        for t_id, data in tickets_map.items():
            duration = None
            if data["check_in"] and data["check_out"]:
                diff = data["check_out"] - data["check_in"]
                duration = diff.total_seconds()
            
            data["time_spent_seconds"] = duration
            visits.append(data)
            
        def get_sort_key(v):
            if v["check_in"]: return v["check_in"]
            if v["check_out"]: return v["check_out"]
            from datetime import datetime
            return datetime.max
            
        visits.sort(key=get_sort_key)
        
        valid_visits = [v for v in visits if v["latitude"] and v["longitude"]]
        
        total_tickets = len(valid_visits)
        first_check_in = valid_visits[0]["check_in"] if total_tickets > 0 else None
        last_check_out = valid_visits[-1]["check_out"] if total_tickets > 0 and valid_visits[-1]["check_out"] else None
        
        total_duration = sum([v["time_spent_seconds"] for v in valid_visits if v["time_spent_seconds"] is not None])
        avg_time = (total_duration / total_tickets) if total_tickets > 0 else 0
        
        summary = {
            "technician": technician,
            "date": date_str,
            "total_tickets": total_tickets,
            "first_check_in": first_check_in,
            "last_check_out": last_check_out,
            "total_duration_seconds": total_duration,
            "avg_time_seconds": avg_time
        }
        
        result = {
            "mode": "technician_route",
            "visits": valid_visits,
            "summary": summary,
            "image": get_technician_images([technician]).get(technician) or ""
        }

    return result
