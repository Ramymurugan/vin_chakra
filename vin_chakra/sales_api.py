from typing import Optional

import frappe

from vin_chakra.technician_api import mark_day_attendance


def _get_sales_employee(user: Optional[str]) -> Optional[str]:
    """Employee id only for an active Employee linked to an enabled Sales Person, else None."""
    if not user or user in ("Guest", "Administrator"):
        return None
    employee = frappe.db.get_value("Employee", {"user_id": user, "status": "Active"}, "name")
    if not employee:
        return None
    if not frappe.db.exists("Sales Person", {"employee": employee, "enabled": 1}):
        return None
    return employee


def _is_sales_person(user: Optional[str]) -> bool:
    return bool(_get_sales_employee(user))


def _current_state(employee: str) -> dict:
    """State comes from the LAST checkin log, whatever its date. No 24-hour reset."""
    last = frappe.db.get_value(
        "Employee Checkin",
        {"employee": employee},
        ["log_type", "time"],
        order_by="time desc, creation desc",
        as_dict=True,
    )
    if last and last.log_type == "IN":
        return {"state": "IN", "since": str(last.time)}
    return {"state": "OUT", "since": None}


@frappe.whitelist()
def get_sales_person_checkin_access() -> dict:
    """Used by the JS to decide whether to draw the buttons."""
    return {"allowed": _is_sales_person(frappe.session.user)}


@frappe.whitelist()
def sales_day_attendance_status() -> dict:
    """Current IN/OUT state, used to switch the button between Check-in and Check-out."""
    employee = _get_sales_employee(frappe.session.user)
    if not employee:
        return {"status": "error", "message": "Only Sales Persons can use this."}
    return {"status": "success", **_current_state(employee)}


@frappe.whitelist()
def sales_mark_day_attendance(
    log_type: str,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    accuracy: Optional[float] = None,
) -> dict:
    """Creates the Employee Checkin (IN needs a location, OUT does not)."""
    employee = _get_sales_employee(frappe.session.user)
    if not employee:
        return {"status": "error", "message": "Only Sales Persons can use this."}

    if log_type not in ("IN", "OUT"):
        return {"status": "error", "message": "Invalid log type."}

    state = _current_state(employee)["state"]
    if log_type == "IN" and state == "IN":
        return {"status": "error", "message": "You are already checked in. Please check out first."}
    if log_type == "OUT" and state == "OUT":
        return {"status": "error", "message": "You are not checked in."}

    if log_type == "IN" and (latitude is None or longitude is None):
        return {"status": "error", "message": "Location is required for Day Check-in."}

    return mark_day_attendance(log_type, latitude, longitude, accuracy, device_id="Desk")