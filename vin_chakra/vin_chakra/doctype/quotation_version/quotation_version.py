# Copyright (c) 2026, harrishragavan and contributors
# For license information, please see license.txt

# import frappe
from frappe.model.document import Document


class QuotationVersion(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		changes: DF.SmallText | None
		parent: DF.Data
		parentfield: DF.Data
		parenttype: DF.Data
		saved_by: DF.Link | None
		snapshot: DF.LongText | None
		version_date: DF.Datetime | None
		version_no: DF.Int
	# end: auto-generated types

	pass
