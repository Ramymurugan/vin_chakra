const MT_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const MT_PATH = "vin_chakra.vin_chakra.report.monthly_target_report.monthly_target_report";

frappe.query_reports["Monthly Target Report"] = {
	// Table fills the full width, no blank inline-filter row / checkbox column
	get_datatable_options(options) {
		return Object.assign(options, {
			layout: "fluid",
			inlineFilters: false,
			checkboxColumn: false,
			cellHeight: 36,
		});
	},

	filters: [
		{
			fieldname: "month", label: __("Month"), fieldtype: "Select",
			options: MT_MONTHS.join("\n"), default: moment().format("MMMM"), reqd: 1,
		},
		{
			fieldname: "person_type", label: __("Person Type"), fieldtype: "Select",
			options: "Technician\nSales Person", default: "Technician", reqd: 1,
			on_change: function (report) {
				const lbl = report.get_filter_value("person_type") || "Technician";
				const f = report.get_filter("employee");
				if (f) { f.df.label = lbl; f.set_label(lbl); f.refresh(); }
				if (report.get_filter_value("employee")) report.set_filter_value("employee", "");
				else report.refresh();
			},
		},
		{
			fieldname: "employee", label: __("Technician"), fieldtype: "Link", options: "Employee",
			get_query: function () {
				return {
					query: MT_PATH + ".employee_query",
					filters: {
						branch: frappe.query_report.get_filter_value("branch") || "",
						person_type: frappe.query_report.get_filter_value("person_type") || "Technician",
					},
				};
			},
			on_change: function (report) {
				const emp = report.get_filter_value("employee");
				if (!emp) { report.refresh(); return; }
				frappe.db.get_value("Employee", emp, "branch").then((r) => {
					const b = r.message && r.message.branch;
					if (b && report.get_filter_value("branch") !== b) report.set_filter_value("branch", b);
					else report.refresh();
				});
			},
		},
		{
			fieldname: "branch", label: __("Branch"), fieldtype: "Select", options: "",
			on_change: function (report) {
				// A technician from another branch no longer applies
				if (report.get_filter_value("employee")) {
					frappe.db.get_value("Employee", report.get_filter_value("employee"), "branch").then((r) => {
						const eb = r.message && r.message.branch;
						const b = report.get_filter_value("branch");
						if (b && eb && b !== eb && !b.startsWith("All ")) report.set_filter_value("employee", "");
						else report.refresh();
					});
				} else report.refresh();
			},
		},
	],

	onload: function (report) {
		report.page.add_inner_button(__("Clear Filters"), function () {
			report.set_filter_value({
				month: moment().format("MMMM"),
				person_type: "Technician",
				employee: "",
				branch: (report.mt_branch_default || ""),
			});
			report.refresh();
		});

		// Branch choices come from the server (role / region based)
		frappe.call({ method: MT_PATH + ".get_branch_options" }).then((r) => {
			const o = r.message || {};
			const f = report.get_filter("branch");
			const current = report.get_filter_value("branch");
			report.mt_branch_default = o.default_branch || "";
			f.df.options = [""].concat(o.branches || []).join("\n");
			f.refresh();
			const pick = current && (o.branches || []).includes(current) ? current : o.default_branch;
			if (pick) report.set_filter_value("branch", pick);
		});
	},
};