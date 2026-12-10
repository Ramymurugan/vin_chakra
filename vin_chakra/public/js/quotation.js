// Inject responsive CSS for the custom grid buttons
$(`<style>
	/* Give the actions container enough room for both icons (history + pencil) */
	.row-actions.responsive-row-actions {
		display: flex !important;
		visibility: visible !important;
		align-items: center !important;
		justify-content: flex-end !important;
		gap: 6px !important;
		min-width: 55px !important;
		width: auto !important;
		overflow: visible !important;
	}
	/* Keep the history icon compact — NO display rule here so display:none on the element is respected */
	.btn-prev-quote {
		align-items: center;
		justify-content: center;
		padding: 2px 4px !important;
		line-height: 1;
	}
	.btn-prev-quote i {
		font-size: 13px !important;
	}

	.grid-row {
		position: relative;
	}
	.qs-history-dot {
		position: absolute;
		right: -34px;
		top: 50%;
		transform: translateY(-50%);
		width: 20px;
		height: 20px;
		background: #f5a142;
		border-radius: 50%;
		cursor: pointer;
		z-index: 5;
	}
	/* Let the dot sit outside the grid without being clipped */
	[data-fieldname="items"] .form-grid-container,
	[data-fieldname="items"] .form-grid,
	[data-fieldname="items"] .grid-body,
	[data-fieldname="items"] .rows {
		overflow: visible !important;
	}
</style>`).appendTo('head');

// ─── Constants ────────────────────────────────────────────────────────────────
// CC email that must always be injected when sending from the Quotation DocType.
var QUOTATION_CC_EMAIL = 'sreechakrasewing@gmail.com';

// ─── Layer 1: CommunicationComposer Prototype Hook ─────────────────────────────
// In Frappe, sending email creates an instance of `frappe.views.CommunicationComposer`.
// Patching `make()` ensures `this.cc` contains QUOTATION_CC_EMAIL when `frm.doctype === 'Quotation'`.
// This guarantees `set_values()` in CommunicationComposer populates the CC field when the modal opens.
(function () {
	function patch_communication_composer() {
		if (
			window.frappe &&
			frappe.views &&
			frappe.views.CommunicationComposer &&
			!frappe.views.CommunicationComposer._quotation_cc_patched
		) {
			frappe.views.CommunicationComposer._quotation_cc_patched = true;
			var original_make = frappe.views.CommunicationComposer.prototype.make;

			frappe.views.CommunicationComposer.prototype.make = function () {
				try {
					var active_frm = this.frm || window.cur_frm;
					if (active_frm && active_frm.doctype === 'Quotation') {
						var existing_cc = this.cc || '';
						var list = existing_cc.trim()
							? existing_cc.split(/[,;]+/).map(function (e) { return e.trim(); }).filter(Boolean)
							: [];

						var exists = list.some(function (e) {
							return e.toLowerCase() === QUOTATION_CC_EMAIL.toLowerCase();
						});

						if (!exists) {
							list.push(QUOTATION_CC_EMAIL);
						}
						this.cc = list.join(', ');
					}
				} catch (err) {
					console.warn('[Quotation CC Patch Error]', err);
				}
				return original_make.apply(this, arguments);
			};
		}
	}

	patch_communication_composer();
	$(document).on('app_ready page_change', patch_communication_composer);
})();

// ─── DOM Observer & Field Injector ─────────────────────────────────────────────
function _inject_quotation_cc(dialogEl) {
	try {
		var $dialog = $(dialogEl);
		var $cc = $dialog.find('input[data-fieldname="cc"], textarea[data-fieldname="cc"]');
		if (!$cc.length) {
			$cc = $dialog.find('.frappe-control[data-fieldname="cc"] input, .frappe-control[data-fieldname="cc"] textarea');
		}
		if (!$cc.length) return;

		var current = ($cc.val() || '').trim();
		var emails = current
			? current.split(/[,;]+/).map(function (e) { return e.trim(); }).filter(Boolean)
			: [];

		var already_added = emails.some(function (e) {
			return e.toLowerCase() === QUOTATION_CC_EMAIL.toLowerCase();
		});

		if (!already_added) {
			emails.push(QUOTATION_CC_EMAIL);
			$cc.val(emails.join(', ')).trigger('input').trigger('change');
		}
	} catch (err) {
		console.warn('[Quotation CC] Could not inject CC:', err);
	}
}

function _watch_email_dialog_for_cc(frm) {
	if (!frm || frm.doctype !== 'Quotation') return;

	if (window.__quotation_cc_observer) {
		window.__quotation_cc_observer.disconnect();
		window.__quotation_cc_observer = null;
	}

	var observer = new MutationObserver(function (mutations, obs) {
		var dialogEl = document.querySelector(
			'.modal.compose-mail-dialog, .modal[data-modal-name="compose-mail"], .modal .compose-mail'
		);

		if (!dialogEl) {
			var modals = document.querySelectorAll('.modal.show, .modal.in');
			for (var i = 0; i < modals.length; i++) {
				if (modals[i].querySelector('[data-fieldname="cc"]')) {
					dialogEl = modals[i];
					break;
				}
			}
		}

		if (dialogEl) {
			_inject_quotation_cc(dialogEl);
			obs.disconnect();
			window.__quotation_cc_observer = null;
		}
	});

	observer.observe(document.body, { childList: true, subtree: true });

	setTimeout(function () {
		if (observer) observer.disconnect();
		window.__quotation_cc_observer = null;
	}, 10000);

	window.__quotation_cc_observer = observer;
}

frappe.ui.form.on('Quotation', {
	// Standard Frappe hook for default email recipients
	get_email_recipients: function (frm, fieldname) {
		if (frm.doctype === 'Quotation' && fieldname === 'cc') {
			return [QUOTATION_CC_EMAIL];
		}
	},

	onload: function (frm) {
		// Override frm.email_doc to explicitly include CC
		if (frm && !frm._quotation_email_doc_patched) {
			frm._quotation_email_doc_patched = true;
			var orig_email_doc = frm.email_doc;
			frm.email_doc = function (message) {
				_watch_email_dialog_for_cc(frm);
				var composer = orig_email_doc.call(frm, message);
				if (composer) {
					var existing_cc = composer.cc || '';
					if (!existing_cc.toLowerCase().includes(QUOTATION_CC_EMAIL.toLowerCase())) {
						composer.cc = existing_cc ? existing_cc + ', ' + QUOTATION_CC_EMAIL : QUOTATION_CC_EMAIL;
					}
				}
				return composer;
			};
		}

		if (frm.is_new() && !frm.doc.custom_sales_person) {
			// Get Employee linked to current logged-in user
			frappe.db.get_value(
				'Employee',
				{ user_id: frappe.session.user },
				'name'
			).then(r => {
				if (!r.message || !r.message.name) {
					return;
				}
				// Get Sales Person linked to that Employee
				frappe.db.get_value(
					'Sales Person',
					{ employee: r.message.name },
					'name'
				).then(sp => {
					if (sp.message && sp.message.name) {
						frm.set_value(
							'custom_sales_person',
							sp.message.name
						);
					}
				});
			});
		}
	},

	custom_sales_person: function (frm) {
		console.log("SALES PERSON SELECTED:", frm.doc.custom_sales_person);
		update_sales_person_phone(frm);
		set_branch_from_sales_person(frm);
	},

	// ─── Editable Email (saved back to the Customer on Save) ───────────────
	party_name: function (frm) {
		fill_email_from_customer(frm, true);
	},

	contact_email: function (frm) {
		// Contact Person picked/changed → use that contact's email
		let contact_email = (frm.doc.contact_email || "").trim().toLowerCase();
		if (contact_email && contact_email !== frm.doc.custom_email) {
			frm.set_value("custom_email", contact_email);
		}
	},


	refresh: function (frm) {
		// Email is editable; changes are saved to the Customer on Save
		frm.set_df_property("custom_email", "read_only", 0);
		frm.set_df_property("custom_email", "description");
		if (!frm.doc.custom_email) {
			fill_email_from_customer(frm, false);
		}

		// Check the email once, when the user leaves the field — not on every keystroke
		let email_field = frm.fields_dict.custom_email;
		if (email_field && email_field.$input) {
			email_field.$input.off("blur.qs_email").on("blur.qs_email", function () {
				let error = get_quotation_email_error(frm.doc.custom_email);
				if (error) {
					frappe.show_alert({ message: error, indicator: "red" }, 5);
				}
			});
		}

		// On form load, inject buttons for all existing rows that already have an item
		setTimeout(() => {
			(frm.doc.items || []).forEach(row => {
				if (row.item_code) {
					// Always re-fetch so button visibility is always based on live data
					fetch_historical_data(frm, row.name);
				}
			});
		}, 400);

		// Intercept toolbar and timeline email button clicks
		var $page = $(frm.wrapper);
		$page.off('click.quotation_cc', '.btn-send-email, [data-action="send_email"], .email-compose-btn')
			.on('click.quotation_cc', '.btn-send-email, [data-action="send_email"], .email-compose-btn', function () {
				_watch_email_dialog_for_cc(frm);
			});

		$(document)
			.off('click.quotation_cc_toolbar')
			.on('click.quotation_cc_toolbar', '.page-head .btn[data-action="send_email"], .page-actions [data-action="send_email"], .action-btn-email', function () {
				if (cur_frm && cur_frm.doctype === 'Quotation') {
					_watch_email_dialog_for_cc(cur_frm);
				}
			});
	},

	validate: function (frm) {
		let email_error = get_quotation_email_error(frm.doc.custom_email);
		if (email_error) {
			frappe.msgprint({
				title: __("Invalid Email"),
				indicator: "red",
				message: email_error,
			});
			frappe.validated = false;
			return;
		}

		let warnings = [];
		(frm.doc.items || []).forEach(row => {
			let min_rate = row.custom_minimum_bargaining_rate || row.__min_rate || 0;
			if (min_rate > 0 && row.rate < min_rate) {
				warnings.push(`Item <b>${row.item_code}</b> rate (${format_currency(row.rate, frm.doc.currency)}) is below minimum (${format_currency(min_rate, frm.doc.currency)}).`);
			}
		});
		if (warnings.length > 0) {
			frappe.msgprint({
				title: __('Minimum Rate Error'),
				indicator: 'red',
				message: __('Some items are quoted below their Minimum Bargaining Rate. You cannot save this Quotation.<br><br>' + warnings.join('<br>'))
			});
			frappe.validated = false;
		}
	}
});

// Email rule: only lowercase a-z, 0-9 and . _ - ; one @ ; domain with a dot (e.g. name@gmail.com).
// Capitals, spaces and other special characters (+ # ! etc.) are errors.
var QUOTATION_EMAIL_REGEX = /^[a-z0-9._-]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$/;

// Returns an error message, or "" when the email is empty/valid.
function get_quotation_email_error(email) {
	if (!email) return "";
	if (/\s/.test(email)) return __("Email must not contain spaces.");
	if (/[A-Z]/.test(email)) return __("Email must be in small letters only (no capital letters).");
	if (!QUOTATION_EMAIL_REGEX.test(email)) {
		return __("Invalid email. Use only small letters, numbers and . _ - (example: name@gmail.com).");
	}
	return "";
}

// Branch ← Employee.branch of the selected Sales Person
function set_branch_from_sales_person(frm) {
	let sales_person = frm.doc.custom_sales_person;
	if (!sales_person) return;

	frappe.db.get_value("Sales Person", sales_person, "employee").then(r => {
		let employee = r.message && r.message.employee;
		if (!employee) return null;
		return frappe.db.get_value("Employee", employee, "branch");
	}).then(r => {
		// Ignore late replies if the Sales Person was changed again meanwhile
		if (!r || frm.doc.custom_sales_person !== sales_person) return;
		let branch = r.message && r.message.branch;
		if (branch && branch !== frm.doc.custom_branch) {
			frm.set_value("custom_branch", branch);
		}
	});
}

// Email ← Contact email, else Customer email.
// as_change=false only fills the box for display (form is not marked unsaved).
function fill_email_from_customer(frm, as_change) {
	let set_email = function (email) {
		email = (email || "").trim().toLowerCase();
		if (!email) return;
		if (as_change) {
			frm.set_value("custom_email", email);
		} else if (!frm.doc.custom_email) {
			frm.doc.custom_email = email;
			frm.refresh_field("custom_email");
		}
	};

	// On a customer change contact_email may still be the old customer's, so skip it
	if (!as_change && frm.doc.contact_email) {
		set_email(frm.doc.contact_email);
		return;
	}
	if (frm.doc.quotation_to !== "Customer" || !frm.doc.party_name) return;

	let customer = frm.doc.party_name;
	frappe.db.get_value("Customer", customer, "email_id").then(r => {
		if (frm.doc.party_name !== customer) return;
		set_email(r.message && r.message.email_id);
	});
}

function update_sales_person_phone(frm) {
	console.log("Updating sales person phone...");

	if (!frm.doc.custom_sales_person) {
		frm.set_value("custom_sales_person_phone", "");
		return;
	}

	frappe.db.get_value(
		"Sales Person",
		frm.doc.custom_sales_person,
		"employee"
	).then(r => {
		console.log("Sales Person result:", r);

		const employee = r.message && r.message.employee;

		if (!employee) {
			console.log("No employee linked");
			frm.set_value("custom_sales_person_phone", "");
			return;
		}

		console.log("Employee:", employee);

		return frappe.db.get_value(
			"Employee",
			employee,
			"cell_number"
		);
	}).then(r => {
		if (!r) return;

		console.log("Employee phone result:", r);

		const phone = r.message ? r.message.cell_number : "";

		frm.set_value(
			"custom_sales_person_phone",
			phone || ""
		);
	});
}

frappe.ui.form.on('Quotation Item', {
	item_code: function (frm, cdt, cdn) {
		let row = locals[cdt][cdn];
		row.__prev_quotes_fetched = false;
		fetch_historical_data(frm, cdn);
	},

	rate: function (frm, cdt, cdn) {
		let row = locals[cdt][cdn];
		// Prioritize the actual custom field if it exists, fallback to API variable
		let min_rate = row.custom_minimum_bargaining_rate || row.__min_rate || 0;
		if (min_rate > 0 && row.rate < min_rate) {
			frappe.msgprint({
				title: __('Rate Warning'),
				indicator: 'orange',
				message: __('The entered rate <b>{0}</b> is below the Minimum Bargaining Rate <b>{1}</b> for item {2}.',
					[format_currency(row.rate, frm.doc.currency), format_currency(min_rate, frm.doc.currency), row.item_code])
			});
		}
	},

	form_render: function (frm, cdt, cdn) {
		// Inject the button into the Edit Form modal header
		let grid_row = get_grid_row(frm, cdn);
		if (!grid_row || !grid_row.grid_form) return;

		let $wrapper = grid_row.grid_form.wrapper;
		let $header = $wrapper.find('.grid-form-heading');

		// Remove existing button if any to re-render cleanly
		$header.find('.btn-form-prev-quote').remove();

		let row = frappe.get_doc(cdt, cdn);
		let history_exists = row.__prev_quotes && row.__prev_quotes.length > 0;

		// Only display the button if there are previous quotations
		if (history_exists) {
			let $btn = $(`<button class="btn btn-xs btn-default btn-form-prev-quote" style="margin-left: 10px;">
				<i class="fa fa-history" style="color: orange;"></i> Previous Quotations
			</button>`);

			$btn.on('click', function () {
				let current_row = frappe.get_doc(cdt, cdn);
				if (current_row.__prev_quotes_fetched) {
					show_previous_quotations_dialog(frm, current_row);
				} else {
					frappe.show_alert({ message: 'Fetching history...', indicator: 'blue' });
					frappe.call({
						method: 'vin_chakra.utils.quotation.get_item_and_previous_quotations',
						args: {
							item_code: current_row.item_code,
							customer: frm.doc.party_name || null,
							current_quotation: frm.doc.name
						},
						callback: function (r) {
							if (r.message) {
								current_row.__prev_quotes = r.message.previous_quotations || [];
								current_row.__min_rate = r.message.minimum_bargaining_rate || 0;
								current_row.__prev_quotes_fetched = true;
								show_previous_quotations_dialog(frm, current_row);
							}
						}
					});
				}
			});

			// Append to the header actions
			$header.find('.text-right, .level-right').prepend($btn);
			// Fallback if header layout is different
			if (!$header.find('.btn-form-prev-quote').length) {
				$header.append($btn);
			}
		}
	}
});

// ─── API Fetch ────────────────────────────────────────────────────────────────

function fetch_historical_data(frm, cdn) {
	let row = frappe.get_doc('Quotation Item', cdn);
	if (!row || !row.item_code) return;

	frappe.call({
		method: 'vin_chakra.utils.quotation.get_item_and_previous_quotations',
		args: {
			item_code: row.item_code,
			customer: frm.doc.party_name || null,
			current_quotation: frm.doc.name
		},
		callback: function (r) {
			if (!r.message) return;

			row.__prev_quotes = r.message.previous_quotations || [];
			row.__min_rate = r.message.minimum_bargaining_rate || 0;
			row.__prev_quotes_fetched = true;

			// Highlight the specific item row if history exists
			highlight_grid_row(frm, cdn, row.__prev_quotes.length > 0);

			// Fill the custom_minimum_bargaining_rate column in the grid if it exists
			if (frappe.meta.has_field('Quotation Item', 'custom_minimum_bargaining_rate')) {
				// Only update the value if it's a draft and the value actually changed.
				// This prevents marking the form as 'Not Saved' on every page refresh.
				let current_val = flt(row.custom_minimum_bargaining_rate);
				let new_val = flt(row.__min_rate);
				if (frm.doc.docstatus === 0 && current_val !== new_val) {
					frappe.model.set_value(row.doctype, row.name, 'custom_minimum_bargaining_rate', new_val);
				}
			}

			// Inject the history button — retry up to 5 times if DOM not ready yet
			inject_history_button_with_retry(frm, cdn, 0);
		}
	});
}

// ─── Button Injection & Row Styling ───────────────────────────────────────────

function highlight_grid_row(frm, cdn, has_history, attempts) {
	attempts = attempts || 0;
	let grid_row = get_grid_row(frm, cdn);

	// Grid row not rendered yet: retry a few times
	if (!grid_row || !grid_row.row) {
		if (attempts < 8) {
			setTimeout(() => highlight_grid_row(frm, cdn, has_history, attempts + 1), 250);
		}
		return;
	}

	let $row_el = $(grid_row.row);
	$row_el.find('.qs-history-dot').remove();

	if (has_history) {
		$row_el.addClass('grid-row-has-history');

		// Orange dot to the right of the row
		let $dot = $(`<span class="qs-history-dot" title="${__('Previously quoted to this customer')}"></span>`);
		$dot.on('click', function (e) {
			e.stopPropagation();
			// Call your existing function that opens the previous quotations dialog
			// e.g. show_history_dialog(frm, cdn);
		});
		$row_el.append($dot);
	} else {
		$row_el.removeClass('grid-row-has-history');
	}
}

function inject_history_button_with_retry(frm, cdn, attempts) {
	let success = inject_history_button(frm, cdn);
	if (!success && attempts < 5) {
		setTimeout(() => inject_history_button_with_retry(frm, cdn, attempts + 1), 250);
	}
}

function get_grid_row(frm, cdn) {
	let grid = frm.fields_dict && frm.fields_dict.items && frm.fields_dict.items.grid;
	if (!grid) return null;

	// Frappe v14+ — direct dictionary lookup (fastest and most reliable)
	if (grid.grid_rows_by_docname && grid.grid_rows_by_docname[cdn]) {
		return grid.grid_rows_by_docname[cdn];
	}

	// Fallback for older versions — search the array
	return (grid.grid_rows || []).find(r => r.doc && r.doc.name === cdn) || null;
}

function inject_history_button(frm, cdn) {
	let row = frappe.get_doc('Quotation Item', cdn);
	if (!row) return false;

	let grid_row = get_grid_row(frm, cdn);
	if (!grid_row || !grid_row.row) return false;

	let $row_el = $(grid_row.row);

	// In newer Frappe versions, find the parent container of the edit (pencil) button
	let $actions = $row_el.find('.row-actions');
	if (!$actions.length) $actions = $row_el.find('.grid-row-actions');
	if (!$actions.length) $actions = $row_el.find('.btn-open-row').parent();

	if (!$actions.length) return false;

	// Add the CSS class — all layout/visibility is handled by the stylesheet above
	$actions.addClass('responsive-row-actions');

	// Create button only once
	let $btn = $actions.find('.btn-prev-quote');
	if (!$btn.length) {
		$btn = $(`<a class="btn-prev-quote" 
			style="cursor:pointer; text-decoration:none; display:none;" 
			title="Previous Quotations">
			<i class="fa fa-history"></i>
		</a>`);

		// Insert it right before the edit pencil if it exists, otherwise prepend
		let $pencil = $actions.find('.btn-open-row');
		if ($pencil.length) {
			$pencil.before($btn);
		} else {
			$actions.prepend($btn);
		}

		$btn.on('click', function (e) {
			e.stopPropagation();
			e.preventDefault();
			let current_row = frappe.get_doc('Quotation Item', cdn);
			if (!current_row) return;

			// If data already fetched, show dialog immediately
			if (current_row.__prev_quotes_fetched) {
				show_previous_quotations_dialog(frm, current_row);
				return;
			}

			// Otherwise, fetch on-demand and then show dialog
			frappe.show_alert({ message: 'Fetching history...', indicator: 'blue' });
			frappe.call({
				method: 'vin_chakra.utils.quotation.get_item_and_previous_quotations',
				args: {
					item_code: current_row.item_code,
					customer: frm.doc.party_name || null,
					current_quotation: frm.doc.name
				},
				callback: function (r) {
					if (r.message) {
						current_row.__prev_quotes = r.message.previous_quotations || [];
						current_row.__min_rate = r.message.minimum_bargaining_rate || 0;
						current_row.__prev_quotes_fetched = true;

						if (current_row.__prev_quotes.length > 0) {
							// History found — show dialog
							show_previous_quotations_dialog(frm, current_row);
						} else {
							// No history — hide the button so it won't show again
							$btn.hide();
						}
					}
				}
			});
		});
	}

	// Show button only if history exists
	let $icon = $btn.find('i');
	if (row.__prev_quotes && row.__prev_quotes.length > 0) {
		$icon.css('color', '#ff9800'); // Orange = history found
		$btn.attr('title', `${row.__prev_quotes.length} Previous Quotation(s) — Click to view`);
		$btn.show();
	} else {
		$btn.hide();
	}

	return true;
}

// ─── Dialog ───────────────────────────────────────────────────────────────────

function show_previous_quotations_dialog(frm, row) {
	if (!row) {
		frappe.msgprint("Could not load row data.");
		return;
	}

	let html = `
		<div class="table-responsive">
			<table class="table table-bordered table-sm" style="min-width: 500px;">
			<thead class="thead-dark">
				<tr>
					<th>Date</th>
					<th>Quotation ID</th>
					<th>Customer Name</th>
					<th>Qty</th>
					<th>Rate</th>
					<th>Status</th>
				</tr>
			</thead>
			<tbody>
	`;

	if (!row.__prev_quotes || row.__prev_quotes.length === 0) {
		// This should not happen — button is hidden when no history exists.
		// But as a safety net, just close without showing anything.
		return;
	} else {
		row.__prev_quotes.forEach(q => {
			let color = q.docstatus === 0 ? 'orange' : 'blue';
			html += `
				<tr>
					<td style="white-space: nowrap;">${frappe.datetime.str_to_user(q.date)}</td>
					<td style="white-space: nowrap;"><a href="/app/quotation/${q.quotation_id}" target="_blank">${q.quotation_id}</a></td>
					<td>${q.customer_name || ''}</td>
					<td>${q.qty}</td>
					<td style="white-space: nowrap;"><b>${format_currency(q.rate, frm.doc.currency)}</b></td>
					<td><span class="indicator-pill ${color}">${q.status}</span></td>
				</tr>
			`;
		});
	}

	html += `</tbody></table></div>`;

	let d = new frappe.ui.Dialog({
		title: `Previous Quotations — ${row.item_code}`,
		fields: [{ fieldtype: 'HTML', fieldname: 'history_html', options: html }],
		primary_action_label: 'Close',
		primary_action: function () { d.hide(); }
	});

	d.show();
}

// ═══ Quotation Version History ═══════════════════════════════════════════════
// Quotation — customer lock + version history (snapshots stored server side on every save).
// Server side: vin_chakra/utils/quotation.py (Version History section)
(function () {
	var QS_TABLE = "custom_version_history";
	var QS_API = "vin_chakra.utils.quotation.";
	var QS_LOCKED_FIELDS = ["quotation_to", "party_name"];

	// Top-level fields never restored from a snapshot
	var QS_SKIP_FIELDS = [
		"name", "owner", "creation", "modified", "modified_by", "docstatus", "idx", "doctype",
		"parent", "parentfield", "parenttype", "naming_series", "amended_from", "status",
		"quotation_to", "party_name", "customer_name", "workflow_state", QS_TABLE,
		"_user_tags", "_comments", "_assign", "_liked_by", "_seen",
	];
	// Child row keys never copied on restore
	var QS_SKIP_ROW_KEYS = [
		"name", "owner", "creation", "modified", "modified_by", "docstatus", "idx", "doctype",
		"parent", "parentfield", "parenttype",
	];

	var esc = function (v) {
		return frappe.utils.escape_html(v == null ? "" : String(v));
	};

	var QS_HTML = "custom_version_history_html";

	frappe.ui.form.on("Quotation", {
		refresh: function (frm) {
			qs_lock_customer(frm);
			qs_setup_history_table(frm);
			qs_render_history_tab(frm);

			if (!frm.is_new()) {
				frm.add_custom_button(__("Version History"), function () {
					// Opens the Version History tab of this same Quotation
					frm.scroll_to_field(QS_HTML);
				});
			}
		},
		onload_post_render: function (frm) {
			qs_lock_customer(frm);
		},
	});

	// ── 1. Customer lock ────────────────────────────────────────────────────
	function qs_lock_customer(frm) {
		var editable = frm.is_new();
		QS_LOCKED_FIELDS.forEach(function (f) {
			if (frm.fields_dict[f]) frm.toggle_enable(f, editable);
		});
		if (!editable && frm.fields_dict.party_name) {
			frm.set_df_property("party_name", "description", __("Customer is locked after the Quotation is created."));
		}
	}

	// History table is system-managed: no manual add/delete/edit
	function qs_setup_history_table(frm) {
		if (!frm.fields_dict[QS_TABLE]) return;
		frm.set_df_property(QS_TABLE, "read_only", 1);
		frm.set_df_property(QS_TABLE, "cannot_add_rows", 1);
		frm.set_df_property(QS_TABLE, "cannot_delete_rows", 1);
	}

	// ── 3. Version History tab: every saved version of THIS quotation ─────
	function qs_render_history_tab(frm) {
		var field = frm.fields_dict[QS_HTML];
		if (!field) return;
		var $list = field.$wrapper;
		if (frm.is_new()) {
			$list.html(`<div class="text-muted p-3">${__("Versions are recorded after the first save.")}</div>`);
			return;
		}

		// Bind once per wrapper: refresh re-renders the content, not the handlers
		if (!$list.data("qs-bound")) {
			$list.data("qs-bound", 1);
			$list.on("click", ".qs-view", function () {
				qs_view_version(frm, cint($(this).attr("data-v")));
			});
			$list.on("click", ".qs-restore", function () {
				qs_restore_version(frm, cint($(this).attr("data-v")));
			});
			$list.on("click", ".qs-dl", function () {
				qs_download(frm.doc.name, cint($(this).attr("data-v")), "pdf");
			});
			$list.on("change", ".qs-pick", function () {
				// Keep at most two ticked
				var $checked = $list.find(".qs-pick:checked");
				if ($checked.length > 2) $list.find(".qs-pick").not(this).filter(":checked").first().prop("checked", false);
			});
			$list.on("click", ".qs-compare-picked", function () {
				var v = $list.find(".qs-pick:checked").map(function () { return cint($(this).attr("data-v")); }).get();
				if (v.length !== 2) {
					frappe.msgprint(__("Tick exactly two versions in the list, then click Compare Selected."));
					return;
				}
				qs_compare(frm.doc.name, v[0], v[1]);
			});
		}

		var name = frm.doc.name;
		$list.html(`<div class="text-muted p-3">${__("Loading...")}</div>`);
		frappe.call({
			method: QS_API + "get_versions",
			args: { quotation: name },
			callback: function (r) {
				// The user may have moved to another Quotation meanwhile
				if (frm.doc.name !== name) return;
				$list.html(qs_history_table(frm, r.message || []));
			},
		});
	}

	function qs_history_table(frm, rows) {
		if (!rows.length) return `<div class="text-muted p-3">${__("No versions saved yet.")}</div>`;
		var can_restore = frm.doc.docstatus === 0 && frappe.model.can_write("Quotation", frm.doc.name);

		var html = `<div class="d-flex justify-content-between align-items-center mb-2">
			<div class="text-muted small">${__("Every save of this quotation is kept as a version. Older versions never change.")}</div>
			<button class="btn btn-xs btn-default qs-compare-picked"
				title="${__("Tick two versions to compare them")}">${__("Compare Selected")}</button>
		</div>
		<div class="table-responsive"><table class="table table-bordered table-sm">
			<thead><tr>
				<th style="width:30px"></th>
				<th style="width:110px">${__("Version")}</th>
				<th style="width:70px" class="text-right">${__("Items")}</th>
				<th style="width:130px" class="text-right">${__("Grand Total")}</th>
				<th style="width:150px">${__("Saved On")}</th>
				<th style="width:140px">${__("Saved By")}</th>
				<th style="width:260px">${__("Actions")}</th>
			</tr></thead><tbody>`;

		// Newest on top: the current version is the one people look at most
		rows.slice().reverse().forEach(function (r) {
			var data = `data-v="${cint(r.version_no)}"`;
			html += `<tr${r.is_latest ? ' style="background:var(--green-highlight-color, #f0fff4)"' : ""}>
				<td><input type="checkbox" class="qs-pick" ${data}></td>
				<td><b>${__("Version {0}", [cint(r.version_no)])}</b>${r.is_latest ? `<br><span class="indicator-pill green">${__("Current")}</span>` : ""}</td>
				<td class="text-right">${cint(r.items)}</td>
				<td class="text-right">${esc(format_currency(r.grand_total, r.currency))}</td>
				<td style="white-space:nowrap">${esc(frappe.datetime.str_to_user(r.version_date))}</td>
				<td>${esc(r.saved_by_name || r.saved_by)}</td>
				<td style="white-space:nowrap">
					<button class="btn btn-xs btn-default qs-view" ${data}>${__("View")}</button>
					<button class="btn btn-xs btn-default qs-dl" ${data}>${__("PDF")}</button>
					${can_restore && !r.is_latest ? `<button class="btn btn-xs btn-primary qs-restore" ${data}>${__("Restore")}</button>` : ""}
				</td>
			</tr>`;
		});
		return html + "</tbody></table></div>";
	}

	function qs_view_version(frm, version_no) {
		var can_restore = frm.doc.docstatus === 0 && frappe.model.can_write("Quotation", frm.doc.name);
		frappe.call({
			method: QS_API + "get_version_html",
			args: { quotation: frm.doc.name, version_no: version_no },
			callback: function (r) {
				var opts = {
					title: __("{0} — Version {1}", [frm.doc.name, version_no]),
					size: "extra-large",
					fields: [{ fieldtype: "HTML", fieldname: "preview" }],
					primary_action_label: __("Download PDF"),
					primary_action: function () {
						qs_download(frm.doc.name, version_no, "pdf");
					},
				};
				if (can_restore) {
					opts.secondary_action_label = __("Restore this Version");
					opts.secondary_action = function () {
						v.hide();
						qs_restore_version(frm, version_no);
					};
				}
				var v = new frappe.ui.Dialog(opts);
				// Server renders this from a Jinja template with autoescape
				v.get_field("preview").$wrapper.html(r.message || "");
				v.show();
			},
		});
	}

	// ── Compare two versions ────────────────────────────────────────────────
	// other_version_no empty = the version just before `version_no`
	function qs_compare(quotation, version_no, other_version_no) {
		frappe.call({
			method: QS_API + "compare_versions",
			args: {
				quotation: quotation,
				version_no: version_no,
				other_version_no: other_version_no || null,
			},
			freeze: true,
			callback: function (r) {
				if (!r.message) return;
				var c = r.message;
				var dlg = new frappe.ui.Dialog({
					title: __("{0}: Version {1} → Version {2}", [esc(quotation), cint(c.from.version_no), cint(c.to.version_no)]),
					size: "extra-large",
					fields: [{ fieldtype: "HTML", fieldname: "diff" }],
				});
				dlg.get_field("diff").$wrapper.html(qs_render_compare(c));
				dlg.show();
			},
		});
	}

	function qs_render_compare(c) {
		var OLD = "background:var(--red-highlight-color, #fdecea)";
		var NEW = "background:var(--green-highlight-color, #e8f5e9)";
		var head = function (h, tag) {
			return `<div class="col-sm-6"><div class="text-muted small">${tag}</div>
				<b>${__("Version {0}", [cint(h.version_no)])}</b>
				<div class="small">${esc(frappe.datetime.str_to_user(h.version_date))} · ${esc(h.saved_by)}</div>
				</div>`;
		};
		var html = `<div class="row mb-3">${head(c.from, __("From (older)"))}${head(c.to, __("To (newer)"))}</div>`;

		// Totals
		html += `<h6>${__("Totals")}</h6><table class="table table-bordered table-sm">
			<thead><tr><th></th><th class="text-right">${label_old()}</th><th class="text-right">${label_new()}</th></tr></thead><tbody>`;
		c.totals.forEach(function (t) {
			if (!t.old && !t.new) return;
			html += `<tr${t.changed ? ' style="font-weight:bold"' : ""}><td>${esc(t.label)}</td>
				<td class="text-right" style="${t.changed ? OLD : ""}">${esc(t.old)}</td>
				<td class="text-right" style="${t.changed ? NEW : ""}">${esc(t.new)}</td></tr>`;
		});
		html += "</tbody></table>";

		// Items / taxes
		html += rows_table(__("Items"), c.items);
		if (c.taxes.length) html += rows_table(__("Taxes"), c.taxes);

		// Other fields
		html += `<h6>${__("Other Fields")}</h6>`;
		if (!c.fields.length) {
			html += `<div class="text-muted small mb-3">${__("No other fields changed.")}</div>`;
		} else {
			html += `<table class="table table-bordered table-sm"><thead><tr><th style="width:25%">${__("Field")}</th>
				<th>${label_old()}</th><th>${label_new()}</th></tr></thead><tbody>`;
			c.fields.forEach(function (f) {
				html += `<tr><td>${esc(f.label)}</td><td style="${OLD}">${esc(f.old)}</td><td style="${NEW}">${esc(f.new)}</td></tr>`;
			});
			html += "</tbody></table>";
		}
		return html;

		function label_old() { return __("v{0}", [esc(c.from.version_no)]); }
		function label_new() { return __("v{0}", [esc(c.to.version_no)]); }

		function rows_table(title, rows) {
			var counts = { added: 0, removed: 0, changed: 0 };
			rows.forEach(function (r) { if (counts[r.status] != null) counts[r.status]++; });
			var badge = { added: "green", removed: "red", changed: "orange", unchanged: "gray" };
			var badge_label = { added: __("Added"), removed: __("Removed"), changed: __("Changed"), unchanged: __("Same") };

			var out = `<h6>${title} <span class="text-muted small">(${__("{0} added, {1} removed, {2} changed", [counts.added, counts.removed, counts.changed])})</span></h6>`;
			if (!rows.length) return out + `<div class="text-muted small mb-3">${__("None")}</div>`;
			var cols = rows[0].cells.map(function (x) { return x.label; });
			out += `<div class="table-responsive"><table class="table table-bordered table-sm"><thead><tr>
				<th></th><th>${title}</th>${cols.map(function (l) { return `<th>${esc(l)}</th>`; }).join("")}</tr></thead><tbody>`;
			rows.forEach(function (r) {
				var row_style = r.status === "added" ? NEW : r.status === "removed" ? OLD + ";text-decoration:line-through" : "";
				out += `<tr style="${row_style}"><td><span class="indicator-pill ${badge[r.status]}">${badge_label[r.status]}</span></td>
					<td>${esc(r.label)}</td>`;
				r.cells.forEach(function (cell) {
					if (cell.changed) {
						out += `<td><span style="${OLD};text-decoration:line-through">${esc(cell.old)}</span><br>
							<span style="${NEW};font-weight:bold">${esc(cell.new)}</span></td>`;
					} else {
						out += `<td>${esc(r.status === "removed" ? cell.old : cell.new)}</td>`;
					}
				});
				out += "</tr>";
			});
			return out + "</tbody></table></div>";
		}
	}

	// ── 5. Download PDF ─────────────────────────────────────────────────────
	function qs_download(quotation, version_no, fmt) {
		var url = "/api/method/" + QS_API + "download_version?" + $.param({
			quotation: quotation,
			version_no: version_no,
			fmt: fmt,
		});
		window.open(url, "_blank");
	}

	// ── 4. Restore an older version into this same Quotation ───────────────
	// Loads it into the form; saving then records it as a new version, so the
	// versions in between are kept.
	function qs_restore_version(frm, version_no) {
		if (frm.doc.docstatus !== 0) {
			frappe.msgprint(__("Only draft Quotations can be restored."));
			return;
		}
		frappe.confirm(
			__("Load Version {0} into this Quotation? Current values (except Customer) will be replaced. Review and Save to keep it; it is then saved as a new version.", [version_no]),
			function () {
				frappe.call({
					method: QS_API + "get_version_snapshot",
					args: { quotation: frm.doc.name, version_no: version_no },
					freeze: true,
					callback: function (r) {
						if (!r.message || !r.message.snapshot) return;
						qs_apply_snapshot(frm, r.message.snapshot);
						frappe.show_alert({
							message: __("Version {0} loaded. Click Save to keep it.", [version_no]),
							indicator: "green",
						}, 7);
					},
				});
			}
		);
	}

	function qs_apply_snapshot(frm, snap) {
		var meta_fields = frappe.get_meta("Quotation").fields;

		meta_fields.forEach(function (df) {
			var f = df.fieldname;
			if (QS_SKIP_FIELDS.indexOf(f) !== -1) return;
			if (frappe.model.no_value_type.indexOf(df.fieldtype) !== -1 && !frappe.model.table_fields.includes(df.fieldtype)) return;
			if (!(f in snap)) return;

			if (frappe.model.table_fields.includes(df.fieldtype)) {
				frm.clear_table(f);
				(snap[f] || []).forEach(function (src) {
					var child = frm.add_child(f);
					Object.keys(src).forEach(function (k) {
						if (QS_SKIP_ROW_KEYS.indexOf(k) === -1 && k.indexOf("__") !== 0) child[k] = src[k];
					});
				});
			} else {
				// Direct assignment: avoid triggering field events (price refetch, etc.)
				frm.doc[f] = snap[f];
			}
		});

		frm.refresh_fields();
		try {
			if (frm.cscript && typeof frm.cscript.calculate_taxes_and_totals === "function") {
				frm.cscript.calculate_taxes_and_totals();
			}
		} catch (e) {
			console.warn("[Quotation Restore] totals recalculation failed", e);
		}
		frm.dirty();
		frm.refresh_fields();
	}


	// Fetch the customer's last quoted rate for an item and apply it to the row
	function apply_customer_rate(frm, cdt, cdn, item_code) {
		if (!item_code || frm.doc.quotation_to !== "Customer" || !frm.doc.party_name) return;

		frappe.call({
			method: "vin_chakra.utils.quotation.get_customer_item_rate",
			args: {
				customer: frm.doc.party_name,
				item_code: item_code,
				current_quotation: frm.doc.name,
			},
			callback(r) {
				const saved_rate = flt(r.message);
				if (!saved_rate) return; // no history: keep the normal price list rate

				// wait for ERPNext's own price fetch to finish, then override it
				setTimeout(() => {
					const row = locals[cdt] && locals[cdt][cdn];
					if (!row || row.item_code !== item_code) return; // row changed meanwhile
					frappe.model.set_value(cdt, cdn, "rate", saved_rate);
				}, 800);
			},
		});
	}

	frappe.ui.form.on("Quotation Item", {
		item_code(frm, cdt, cdn) {
			apply_customer_rate(frm, cdt, cdn, locals[cdt][cdn].item_code);
		},
	});

	// Optional: if the customer is changed after items were added, refresh their rates
	frappe.ui.form.on("Quotation", {
		party_name(frm) {
			(frm.doc.items || []).forEach((row) => {
				apply_customer_rate(frm, row.doctype, row.name, row.item_code);
			});
		},
	});


})();
