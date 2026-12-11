import calendar

import frappe
from frappe.utils import flt, get_first_day, get_last_day, getdate, nowdate

from vin_chakra.api import get_branches
from vin_chakra.vin_chakra.custom.employee import get_core_assignees

MONTHS = list(calendar.month_name)[1:]
REGION_FIELD = "custom_region"  # Branch's Region field
TECH_ROLES = ("Agent", "TP Agent", "Chief Technician")

# True  = count draft + submitted documents (cancelled are always excluded)
# False = count only submitted documents
#
# Status "Open" is applied to Quotations only (Sales Person report).
# Sales Invoices are filtered by docstatus alone, with no status check.
INCLUDE_DRAFTS = False


# ---------------------------------------------------------------- branch logic (same as the dashboard)

def get_allowed_branches(user=None):
	"""(branches, default) the user is limited to, or (None, None) for every branch."""
	user = user or frappe.session.user
	roles = frappe.get_roles(user)

	if user == "Administrator" or ("System Manager" in roles and "Chief Technician" not in roles):
		return None, None

	# The core team sees every branch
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
		return sorted(set(region_branches) | {employee_branch}), employee_branch

	branch_permissions = frappe.permissions.get_user_permissions(user).get("Branch") or []
	allowed, default = frappe.permissions.filter_allowed_docs_for_doctype(branch_permissions, "HD Ticket")
	if allowed:
		return sorted(allowed), default

	return ["__no_branch__"], None


def get_region_branches(group_branch):
	"""For an "All <Region>" Branch return the branches of that region, else None."""
	if not group_branch.startswith("All "):
		return None
	region = frappe.db.get_value("Branch", group_branch, REGION_FIELD) or group_branch[len("All "):]
	branches = frappe.get_all(
		"Branch",
		filters={REGION_FIELD: region, "name": ["!=", group_branch]},
		pluck="name",
		ignore_permissions=True,
	)
	return sorted(branches)


def get_branch_filter(branch):
	"""Branches to filter on: the chosen one (or every branch of an "All <Region>"),
	else every branch the user is limited to, else None for all branches."""
	allowed = get_allowed_branches()[0]
	if branch in (None, "", "None", "null", "undefined", "All Branches"):
		return allowed
	if not frappe.db.exists("Branch", branch):
		frappe.throw("The selected Branch does not exist.")

	region_branches = get_region_branches(branch)
	if region_branches is not None:
		if allowed is not None:
			region_branches = [b for b in region_branches if b in allowed]
		return region_branches or ["__no_branch_in_region__"]

	if allowed is not None and branch not in allowed:
		frappe.throw(
			f"You are not permitted to view Branch {frappe.utils.escape_html(branch)}.", frappe.PermissionError
		)
	return [branch]


@frappe.whitelist()
def get_branch_options():
	"""Branch dropdown choices + the branch the report opens on."""
	allowed, permission_default = get_allowed_branches()
	if allowed is None:
		employee_branch = frappe.db.get_value(
			"Employee", {"user_id": frappe.session.user, "status": "Active"}, "branch"
		)
		return {"branches": get_branches(), "restricted": False, "default_branch": employee_branch or None}

	allowed = [b for b in allowed if b != "__no_branch__"]
	default_branch = permission_default if permission_default in allowed else (allowed[0] if allowed else None)
	return {"branches": allowed, "restricted": True, "default_branch": default_branch}


# ---------------------------------------------------------------- person helpers

def person_condition(person_type, vals):
	"""SQL condition (on alias e = Employee) for the chosen person type."""
	if person_type == "Sales Person":
		return """ and e.name in (
			select e2.name from `tabEmployee` e2
			join `tabSales Person` sp on sp.employee = e2.name or sp.sales_person_name = e2.employee_name
		)"""
	cond = " and ifnull(e.user_id, '') != ''"
	cond += " and e.user_id in (select parent from `tabHas Role` where parenttype = 'User' and role in %(tech_roles)s)"
	vals["tech_roles"] = TECH_ROLES
	core = get_core_assignees()
	if core:
		cond += " and e.user_id not in %(core_users)s"
		vals["core_users"] = tuple(core)
	return cond


@frappe.whitelist()
def employee_query(doctype, txt, searchfield, start, page_len, filters=None):
	"""Technician / Sales Person dropdown, limited by the chosen branch and person type."""
	filters = frappe.parse_json(filters) if isinstance(filters, str) else (filters or {})
	person_type = filters.get("person_type") or "Technician"
	branches = get_branch_filter(filters.get("branch") or None)

	vals = {"txt": f"%{txt}%", "start": int(start), "page_len": int(page_len)}
	cond = person_condition(person_type, vals)
	if branches:
		cond += " and e.branch in %(branches)s"
		vals["branches"] = tuple(branches)

	return frappe.db.sql(
		f"""
		select e.name, e.employee_name
		from `tabEmployee` e
		where e.status = 'Active' {cond}
			and (e.name like %(txt)s or e.employee_name like %(txt)s)
		order by e.employee_name
		limit %(start)s, %(page_len)s
		""",
		vals,
	)


# ---------------------------------------------------------------- report

def find_field(doctype, label):
	for df in frappe.get_meta(doctype).fields:
		if (df.label or "").strip().lower() == label.lower():
			return df.fieldname
	return None


def link_fields(doctype, options):
	return [
		df.fieldname for df in frappe.get_meta(doctype).fields
		if df.fieldtype == "Link" and df.options == options
	]


def execute(filters=None):
	filters = frappe._dict(filters or {})
	person_type = filters.get("person_type") or "Technician"
	start, end = get_period(filters)

	target_field = find_field("Employee", "Monthly Target") or "custom_monthly_target"
	if not frappe.db.has_column("Employee", target_field):
		frappe.throw("Could not find the 'Monthly Target' field on Employee.")

	employees = get_employees(filters, person_type, target_field)
	docs = [d for d in get_docs(person_type, start, end) if d.employee in employees]

	if filters.get("employee"):
		return get_detail(employees, docs, filters.employee, person_type, start)
	return get_summary(employees, docs, start)


def get_period(filters):
	today = getdate(nowdate())
	words = str(filters.get("month") or "").split()
	month_name = words[0] if words and words[0] in MONTHS else MONTHS[today.month - 1]
	month = MONTHS.index(month_name) + 1
	year = today.year if month <= today.month else today.year - 1
	start = get_first_day(f"{year}-{month:02d}-01")
	return start, get_last_day(start)


def get_employees(filters, person_type, target_field):
	vals = {}
	cond = person_condition(person_type, vals)

	branches = get_branch_filter(filters.get("branch"))
	if branches:
		cond += " and e.branch in %(branches)s"
		vals["branches"] = tuple(branches)
	if filters.get("employee"):
		cond += " and e.name = %(employee)s"
		vals["employee"] = filters.employee

	rows = frappe.db.sql(
		f"""
		select e.name as employee, e.employee_name, e.branch, e.`{target_field}` as monthly_target
		from `tabEmployee` e
		where e.status = 'Active' {cond}
		""",
		vals, as_dict=True,
	)
	return {r.employee: r for r in rows}


def get_docs(person_type, start, end):
	"""
	Fetch the documents that count towards each employee's achieved amount.

	docstatus filter (INCLUDE_DRAFTS):
	  - True:  docstatus < 2  (draft + submitted)
	  - False: docstatus = 1  (submitted only)

	Status filter:
	  - Quotation:     only status = 'Open' (extra condition below)
	  - Sales Invoice: no status filter, docstatus only
	"""
	ds = "d.docstatus < 2" if INCLUDE_DRAFTS else "d.docstatus = 1"
	emp_join = "join `tabEmployee` e on (e.name = sp.employee or e.employee_name = sp.sales_person_name)"
	parts = []

	def base(dt, date_col):
		return (
			f"d.{date_col} as date, '{dt}' as doc_type, d.name, e.name as employee, "
			"d.base_net_total as amount"
		)

	if person_type == "Technician":
		where = f"where {ds} and d.posting_date between %(start)s and %(end)s"
		b = base("Sales Invoice", "posting_date")
		parts.append(
			f"select {b} from `tabSales Invoice` d "
			"join `tabEmployee` e on d.custom_technician in (e.name, e.employee_name, e.user_id) "
			f"{where} and ifnull(d.custom_technician, '') != ''"
		)
	else:
		# "extra" is an additional status filter: only Quotations are limited to Open
		for dt, date_col, extra in [
			("Quotation", "transaction_date", " and d.status = 'Open'"),
			("Sales Invoice", "posting_date", ""),
		]:
			where = f"where {ds}{extra} and d.{date_col} between %(start)s and %(end)s"
			b = base(dt, date_col)
			parts.append(
				f"select {b} from `tab{dt}` d "
				f"join `tabSales Team` st on st.parent = d.name and st.parenttype = '{dt}' "
				f"join `tabSales Person` sp on sp.name = st.sales_person {emp_join} {where}"
			)
			for f in link_fields(dt, "Sales Person"):
				parts.append(
					f"select {b} from `tab{dt}` d "
					f"join `tabSales Person` sp on sp.name = d.`{f}` {emp_join} {where}"
				)

	return frappe.db.sql(
		" union ".join(parts) + " order by date, name",
		{"start": start, "end": end}, as_dict=True,
	)


def get_summary(employees, docs, start):
	achieved = {}
	for d in docs:
		achieved[d.employee] = achieved.get(d.employee, 0) + flt(d.amount)

	rows = []
	for emp, r in employees.items():
		target = flt(r.monthly_target)
		got = flt(achieved.get(emp))
		if not target and not got:
			continue
		rows.append({
			"employee": emp, "employee_name": r.employee_name, "branch": r.branch or "",
			"monthly_target": target, "achieved": got,
			"percent": round(got / target * 100, 1) if target else 0,
			"remaining": max(0, target - got),
		})

	rows.sort(key=lambda x: (x["branch"], -x["achieved"]))
	rank = {}
	for r in rows:
		rank[r["branch"]] = rank.get(r["branch"], 0) + 1
		r["rank"] = rank[r["branch"]]

	columns = [
		{"label": "Rank in Branch", "fieldname": "rank", "fieldtype": "Int", "width": 110},
		{"label": "Employee", "fieldname": "employee", "fieldtype": "Link", "options": "Employee", "width": 130},
		{"label": "Name", "fieldname": "employee_name", "fieldtype": "Data", "width": 170},
		{"label": "Branch", "fieldname": "branch", "fieldtype": "Link", "options": "Branch", "width": 160},
		{"label": "Monthly Target", "fieldname": "monthly_target", "fieldtype": "Currency", "width": 140},
		{"label": "Achieved", "fieldname": "achieved", "fieldtype": "Currency", "width": 140},
		{"label": "Achieved %", "fieldname": "percent", "fieldtype": "Percent", "width": 110},
		{"label": "Remaining", "fieldname": "remaining", "fieldtype": "Currency", "width": 140},
	]

	if not rows:
		msg = (
			f"No data for {start.strftime('%B %Y')}. Employees need a Monthly Target, "
			"and documents must be linked to them."
		)
		return columns, [], msg

	tt = sum(r["monthly_target"] for r in rows)
	ta = sum(r["achieved"] for r in rows)
	summary = [
		{"label": "Total Target", "value": tt, "datatype": "Currency", "indicator": "Blue"},
		{"label": "Achieved", "value": ta, "datatype": "Currency", "indicator": "Green"},
		{"label": "Remaining", "value": max(0, tt - ta), "datatype": "Currency", "indicator": "Orange"},
		{"label": "Achieved %", "value": round(ta / tt * 100, 1) if tt else 0, "datatype": "Percent"},
	]
	chart = {
		"data": {
			"labels": [r["employee_name"] for r in rows],
			"datasets": [
				{"name": "Target", "values": [r["monthly_target"] for r in rows]},
				{"name": "Achieved", "values": [r["achieved"] for r in rows]},
			],
		},
		"type": "bar",
		"colors": ["#4B2EFF", "#9A8CFF"],
	}
	return columns, rows, None, chart, summary


def get_detail(employees, docs, employee, person_type, start):
	emp = employees.get(employee)
	target = flt(emp.monthly_target) if emp else 0

def get_detail(employees, docs, employee, person_type, start):
	emp = employees.get(employee)
	target = flt(emp.monthly_target) if emp else 0

	columns = [
		{"label": "Date", "fieldname": "date", "fieldtype": "Date", "width": 100},
		{"label": "Type", "fieldname": "doc_type", "fieldtype": "Data", "width": 110},
		{"label": "Doc No", "fieldname": "name", "fieldtype": "Dynamic Link", "options": "doc_type", "width": 170},
		{"label": "Monthly Target", "fieldname": "monthly_target", "fieldtype": "Currency", "width": 140},
		{"label": "Target Before", "fieldname": "target_before", "fieldtype": "Currency", "width": 140},
		{"label": "Remaining After", "fieldname": "remaining_after", "fieldtype": "Currency", "width": 140},
		{"label": "Total Reduced", "fieldname": "total_reduced", "fieldtype": "Currency", "width": 130},
	]

	data, before = [], target
	for d in docs:
		if d.employee != employee:
			continue
		amount = flt(d.amount)
		after = max(0, before - amount)
		data.append({
			"date": d.date, "doc_type": d.doc_type, "name": d.name,
			"monthly_target": target, "target_before": before,
			"remaining_after": after, "total_reduced": amount,
		})
		before = after

	if not data:
		return columns, [], explain_empty(emp, employee, person_type, start)

	data.append({
		"doc_type": "Total",
		"monthly_target": target,
		"remaining_after": before,
		"total_reduced": sum(flt(r.get("total_reduced")) for r in data),
	})
	return columns, data


def explain_empty(emp, employee, person_type, start):
	month = start.strftime("%B %Y")
	if not emp:
		return (
			f"{employee} is not Active, is not in the selected branch, or is not a "
			f"{person_type} (Sales Person needs the Employee link; Technician needs a User ID and an Agent role)."
		)
	if person_type == "Sales Person":
		return (
			f"No Quotation / Sales Invoice for {emp.employee_name} in {month}. "
			"Quotation > Sales Person must be this person's Sales Person record."
		)
	return (
		f"No Sales Invoice for {emp.employee_name} in {month}. The invoice's Technician field, "
		"or its HD Ticket's assigned user, must match this employee."
	)