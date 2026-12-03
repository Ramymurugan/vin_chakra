import re

import frappe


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
    where_clause = "q.party_name = %s AND qi.item_code = %s AND q.status = 'Open'"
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
