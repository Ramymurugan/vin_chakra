frappe.provide("frappe.listview_settings.Customer");

(function () {
	const prev_onload = frappe.listview_settings["Customer"].onload;

	frappe.listview_settings["Customer"].onload = function (listview) {
		if (prev_onload) {
			prev_onload.apply(this, arguments);
		}

		// Sent here by the New Customer button on /ticket-support
		if (sessionStorage.getItem("tk_return_to_ticket_support") === "1") {
			open_quick_entry_for_ticket();
		}
	};

	// Opens the New Customer dialog; after Save, goes back to /ticket-support with the new
	// customer selected. ("Edit Full Form" → Save is handled by after_save in customer.js.)
	function open_quick_entry_for_ticket() {
		let quick_entry = null;
		let saved = false;

		frappe.ui.form
			.make_quick_entry("Customer", (doc) => {
				saved = true;
				return_to_ticket_support(doc, quick_entry);
			})
			.then((qe) => {
				quick_entry = qe;
				if (!qe || !qe.dialog) return;
				const prev_onhide = qe.dialog.onhide;
				qe.dialog.onhide = function () {
					if (prev_onhide) prev_onhide.apply(this, arguments);
					// Closed without saving (and not moved to the full form): forget the flag so the
					// dialog doesn't open by itself the next time the Customer list is opened
					setTimeout(() => {
						if (!saved && frappe.get_route()[0] !== "Form") {
							sessionStorage.removeItem("tk_return_to_ticket_support");
							sessionStorage.removeItem("tk_quick_entry_target");
						}
					}, 500);
				};
			});
	}

	function return_to_ticket_support(doc, quick_entry) {
		sessionStorage.removeItem("tk_return_to_ticket_support");

		let target = null;
		try {
			target = JSON.parse(sessionStorage.getItem("tk_quick_entry_target") || "null");
		} catch (e) { }

		// The address isn't sent back on the Customer, so read it from the dialog
		const dialog_value = (fieldname) =>
			(quick_entry && quick_entry.dialog && quick_entry.dialog.get_value(fieldname)) || "";

		sessionStorage.setItem("tk_created_doc", JSON.stringify({ doctype: "Customer", doc: doc, target: target }));
		sessionStorage.setItem(
			"tk_selected_customer",
			JSON.stringify({
				name: doc.name,
				customer_name: doc.customer_name || doc.name,
				mobile_no: doc.mobile_no || dialog_value("mobile_number"),
				email_id: doc.email_id || dialog_value("email_address"),
				address_line1: dialog_value("address_line1"),
				city: dialog_value("city"),
				state: dialog_value("state"),
			})
		);
		window.location.assign("/ticket-support");
	}
})();