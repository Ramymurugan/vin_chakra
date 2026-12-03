// Quotation — customer lock + version history (snapshots stored server side on every save).
// Server side: vin_chakra/utils/quotation_snapshot.py
(function () {
	var QS_TABLE = "custom_version_history";
	var QS_API = "vin_chakra.utils.quotation_snapshot.";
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

	frappe.ui.form.on("Quotation", {
		refresh: function (frm) {
			qs_lock_customer(frm);
			qs_setup_history_table(frm);

			if (!frm.is_new()) {
				frm.add_custom_button(__("Version History"), function () {
					qs_show_history_dialog(frm);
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

	// ── 3. Version History dialog with filters ──────────────────────────────
	function qs_show_history_dialog(frm) {
		var d = new frappe.ui.Dialog({
			title: __("Version History — {0}", [frm.doc.customer_name || frm.doc.party_name]),
			size: "extra-large",
			fields: [
				{ fieldtype: "Date", fieldname: "from_date", label: __("From Date") },
				{ fieldtype: "Column Break" },
				{ fieldtype: "Date", fieldname: "to_date", label: __("To Date") },
				{ fieldtype: "Column Break" },
				{ fieldtype: "Link", fieldname: "user", label: __("Saved By"), options: "User" },
				{ fieldtype: "Column Break" },
				{
					fieldtype: "Link", fieldname: "filter_quotation", label: __("Quotation"), options: "Quotation",
					description: __("Leave empty to see all quotations of this customer"),
					get_query: function () {
						return { filters: { quotation_to: frm.doc.quotation_to, party_name: frm.doc.party_name } };
					},
				},
				{ fieldtype: "Section Break" },
				{
					fieldtype: "Button", fieldname: "apply_filters", label: __("Apply Filters"),
					click: function () { load(); },
				},
				{ fieldtype: "Column Break" },
				{
					fieldtype: "Button", fieldname: "clear_filters", label: __("Clear Filters"),
					click: function () {
						d.set_values({ from_date: "", to_date: "", user: "", filter_quotation: "" });
						load();
					},
				},
				{ fieldtype: "Section Break" },
				{ fieldtype: "HTML", fieldname: "versions_html" },
			],
		});

		var $list = d.get_field("versions_html").$wrapper;

		function load() {
			var v = d.get_values(true) || {};
			if (v.from_date && v.to_date && v.from_date > v.to_date) {
				frappe.msgprint(__("From Date cannot be after To Date"));
				return;
			}
			$list.html(`<div class="text-muted p-3">${__("Loading...")}</div>`);
			frappe.call({
				method: QS_API + "get_versions",
				args: {
					quotation: frm.doc.name,
					from_date: v.from_date || null,
					to_date: v.to_date || null,
					user: v.user || null,
					filter_quotation: v.filter_quotation || null,
				},
				callback: function (r) {
					render(r.message || []);
				},
			});
		}

		function render(rows) {
			if (!rows.length) {
				$list.html(`<div class="text-muted p-3">${__("No versions found.")}</div>`);
				return;
			}
			var can_restore = frm.doc.docstatus === 0 && frappe.model.can_write("Quotation", frm.doc.name);

			var html = `<div class="table-responsive"><table class="table table-bordered table-sm">
				<thead><tr>
					<th style="width:190px">${__("Quotation")}</th>
					<th style="width:70px">${__("Version")}</th>
					<th style="width:160px">${__("Saved On")}</th>
					<th style="width:160px">${__("Saved By")}</th>
					<th>${__("Changes")}</th>
					<th style="width:330px">${__("Actions")}</th>
				</tr></thead><tbody>`;

			rows.forEach(function (r) {
				var is_this_doc = r.quotation === frm.doc.name;
				var is_current = r.is_latest;
				var data = `data-q="${esc(r.quotation)}" data-v="${r.version_no}"`;
				// Restore into this form: any version except this form's own current one
				var restore_btn = can_restore && !(is_this_doc && is_current)
					? `<button class="btn btn-xs btn-primary qs-restore" ${data}>${__("Apply / Restore")}</button>`
					: "";
				var q_link = `<a href="/app/quotation/${encodeURIComponent(r.quotation)}" target="_blank">${esc(r.quotation)}</a>`;
				html += `<tr${is_this_doc ? ' style="background:var(--yellow-highlight-color, #fffbe6)"' : ""}>
					<td>${q_link}${is_this_doc ? ` <span class="text-muted small">(${__("this")})</span>` : ""}
						<div class="text-muted small">${esc(r.quotation_status || "")}</div></td>
					<td><b>v${esc(r.version_no)}</b>${is_current ? ` <span class="indicator-pill green">${__("Current")}</span>` : ""}</td>
					<td style="white-space:nowrap">${esc(frappe.datetime.str_to_user(r.version_date))}</td>
					<td>${esc(r.saved_by_name || r.saved_by)}</td>
					<td>${esc(r.changes)}</td>
					<td style="white-space:nowrap">
						<button class="btn btn-xs btn-default qs-view" ${data}>${__("View")}</button>
						${restore_btn}
						<button class="btn btn-xs btn-default qs-dl" ${data} data-fmt="pdf">PDF</button>
					</td>
				</tr>`;
			});
			html += "</tbody></table></div>";
			$list.html(html);
		}

		$list.on("click", ".qs-view", function () {
			qs_view_version(frm, $(this).attr("data-q"), cint($(this).attr("data-v")), d);
		});
		$list.on("click", ".qs-restore", function () {
			qs_restore_version(frm, $(this).attr("data-q"), cint($(this).attr("data-v")), d);
		});
		$list.on("click", ".qs-dl", function () {
			qs_download($(this).attr("data-q"), cint($(this).attr("data-v")), $(this).attr("data-fmt"));
		});

		d.show();
		load();
	}

	function qs_view_version(frm, quotation, version_no, history_dialog) {
		frappe.call({
			method: QS_API + "get_version_html",
			args: { quotation: quotation, version_no: version_no },
			callback: function (r) {
				var v = new frappe.ui.Dialog({
					title: __("{0} — Version {1}", [quotation, version_no]),
					size: "extra-large",
					fields: [{ fieldtype: "HTML", fieldname: "preview" }],
					primary_action_label: __("Use Quotation"),
					primary_action: function () {
						qs_use_as_new_quotation(quotation, version_no, [v, history_dialog]);
					},
				});
				// Server renders this from a Jinja template with autoescape
				v.get_field("preview").$wrapper.html(r.message || "");
				v.show();
			},
		});
	}

	// ── Use Quotation: open a NEW Quotation pre-filled from this version ────
	function qs_use_as_new_quotation(quotation, version_no, dialogs) {
		frappe.call({
			method: QS_API + "get_version_snapshot",
			args: { quotation: quotation, version_no: version_no },
			freeze: true,
			callback: function (r) {
				var snap = r.message && r.message.snapshot;
				if (!snap) return;

				snap.doctype = "Quotation";
				delete snap[QS_TABLE];
				// Same copy logic as Frappe's "Duplicate" (skips no_copy fields)
				var newdoc = frappe.model.copy_doc(snap);
				newdoc.transaction_date = frappe.datetime.get_today();
				newdoc.valid_till = null;
				newdoc.status = "Draft";
				newdoc[QS_TABLE] = [];

				(dialogs || []).forEach(function (dlg) { if (dlg) dlg.hide(); });
				frappe.set_route("Form", "Quotation", newdoc.name);
				frappe.show_alert({
					message: __("New Quotation created from {0} v{1}. Review and Save.", [quotation, version_no]),
					indicator: "green",
				}, 7);
			},
		});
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

	// ── 4. Apply / Restore a version into the current form ──────────────────
	function qs_restore_version(frm, quotation, version_no, dialog) {
		if (frm.doc.docstatus !== 0) {
			frappe.msgprint(__("Only draft Quotations can be restored."));
			return;
		}
		frappe.confirm(
			__("Load {0} Version {1} into this form? Current values (except Customer) will be replaced. You can review and then Save.", [quotation, version_no]),
			function () {
				frappe.call({
					method: QS_API + "get_version_snapshot",
					args: { quotation: quotation, version_no: version_no },
					freeze: true,
					callback: function (r) {
						if (!r.message || !r.message.snapshot) return;
						qs_apply_snapshot(frm, r.message.snapshot);
						if (dialog) dialog.hide();
						frappe.show_alert({
							message: __("{0} v{1} loaded. Click Save to keep it.", [quotation, version_no]),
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
})();
