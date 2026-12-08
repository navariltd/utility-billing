const RESULT_EVENT = "completed_bulk_bill_structure_assignment";
const ASSIGNMENT_DOCTYPE = "Utility Bill Structure Assignment";

frappe.ui.form.on("Bulk Bill Structure Assignment", {
	setup(frm) {
		frm.set_query("utility_bill_structure", () => ({ filters: { docstatus: 1 } }));
		setup_filter_group(frm);
	},

	refresh(frm) {
		frm.disable_save();
		frm.page.clear_indicator();
		frm.set_intro(
			__(
				"Each assignment is customer level, with no Property. Customers whose assignment would overlap or be replaced are skipped.",
			),
			"blue",
		);
		frm.page.set_primary_action(__("Assign Structure"), () => assign_structure(frm));
		load_customers(frm);

		frappe.realtime.off(RESULT_EVENT);
		frappe.realtime.on(RESULT_EVENT, (result) => {
			show_result(result);
			load_customers(frm);
		});
	},

	utility_bill_structure: load_customers,
	start_date: load_customers,
	territory: load_customers,
	customer_group: load_customers,
	customer_type: load_customers,
});

function setup_filter_group(frm) {
	const wrapper = frm.fields_dict.filter_list.$wrapper;
	wrapper.empty();
	frappe.model.with_doctype("Customer", () => {
		frm.filter_list = new frappe.ui.FilterGroup({
			parent: wrapper,
			doctype: "Customer",
			on_change: () => {
				frm.advanced_filters = frm.filter_list
					.get_filters()
					.filter((filter) => filter[3])
					.map((filter) => filter.slice(1, 4));
				load_customers(frm);
			},
		});
	});
}

function load_customers(frm) {
	if (!frm.doc.utility_bill_structure || !frm.doc.start_date) {
		render_customers(frm, { customers: [], total: 0 });
		return;
	}
	frm.call({
		method: "get_customers",
		doc: frm.doc,
		args: { advanced_filters: frm.advanced_filters || [] },
	}).then((r) => render_customers(frm, r.message || { customers: [], total: 0 }));
}

function render_customers(frm, data) {
	frm.set_df_property("quick_filters_section", "collapsible", 0);
	frm.set_df_property("advanced_filters_section", "collapsible", 0);

	const rows = data.customers.map((row) => [
		row.customer,
		row.customer_name,
		row.territory,
		row.customer_group,
		assignments_text(row.assignments),
	]);
	const no_data_message =
		frm.doc.utility_bill_structure && frm.doc.start_date
			? __("No enabled customers match the filters.")
			: __("Select a Bill Structure and a Start Date.");

	const $wrapper = frm.get_field("customers_html").$wrapper;
	if (!frm.customers_datatable) {
		$wrapper.empty();
		frm.$customer_count = $(`<p class="text-muted small"></p>`).appendTo($wrapper);
		const $table = $(`<div class="customer-wrapper"></div>`).appendTo($wrapper);
		frm.customers_datatable = new frappe.DataTable($table.get(0), {
			columns: customer_columns(),
			data: rows,
			checkboxColumn: true,
			checkedRowStatus: false,
			serialNoColumn: false,
			dynamicRowHeight: true,
			inlineFilters: true,
			layout: "fluid",
			cellHeight: 35,
			noDataMessage: no_data_message,
			disableReorderColumn: true,
		});
	} else {
		frm.customers_datatable.rowmanager.checkMap = [];
		frm.customers_datatable.options.noDataMessage = no_data_message;
		frm.customers_datatable.refresh(rows, customer_columns());
	}
	frm.customer_names = data.customers.map((row) => row.customer);
	frm.$customer_count.text(
		data.total ? __("Showing {0} of {1}", [data.customers.length, data.total]) : "",
	);
}

function customer_columns() {
	return [
		{ id: "customer", name: "customer", content: __("Customer") },
		{ id: "customer_name", name: "customer_name", content: __("Customer Name") },
		{ id: "territory", name: "territory", content: __("Territory") },
		{ id: "customer_group", name: "customer_group", content: __("Customer Group") },
		{ id: "current_assignment", name: "current_assignment", content: __("Current Assignment") },
	].map((column) => ({
		...column,
		editable: false,
		focusable: false,
		dropdown: false,
		align: "left",
		format: (value) => frappe.utils.escape_html(value || ""),
	}));
}

function assignments_text(assignments) {
	return (assignments || [])
		.map((row) => {
			const text = `${row.name} (${row.utility_bill_structure})`;
			return row.later
				? __("Later: {0} from {1}", [text, frappe.datetime.str_to_user(row.start_date)])
				: text;
		})
		.join(", ");
}

function assign_structure(frm) {
	const missing = ["utility_bill_structure", "start_date"]
		.filter((field) => !frm.doc[field])
		.map((field) => __(frappe.meta.get_label(frm.doctype, field)));
	if (missing.length) {
		frappe.msgprint({
			title: __("Missing Fields"),
			message: __("Set {0} first.", [missing.join(", ")]),
			indicator: "red",
		});
		return;
	}

	const customers = frm.customers_datatable
		? frm.customers_datatable.rowmanager.getCheckedRows().map((index) => frm.customer_names[index])
		: [];
	if (!customers.length) {
		frappe.msgprint({ title: __("No Customers Selected"), message: __("Tick at least one customer.") });
		return;
	}

	frappe.confirm(
		__("Assign Bill Structure {0} to {1} ticked customer(s)?", [
			frappe.utils.escape_html(frm.doc.utility_bill_structure),
			customers.length,
		]),
		() =>
			frm
				.call({
					method: "bulk_assign",
					doc: frm.doc,
					args: { customers },
					freeze: true,
					freeze_message: __("Assigning Bill Structure"),
				})
				.then((r) => {
					if (!r.message) return;
					if (r.message.queued) {
						frappe.show_alert({
							message: __(
								"Assigning {0} customers in the background. The result will show when it finishes.",
								[r.message.count],
							),
							indicator: "blue",
						});
						return;
					}
					show_result(r.message);
					load_customers(frm);
				}),
	);
}

function show_result(result) {
	const { created, skipped, failed } = result;
	const escape = frappe.utils.escape_html;
	const table = (rows, heading, cell) =>
		`<table class="table table-bordered"><tr><th>${__("Customer")}</th><th>${heading}</th></tr>` +
		rows.map((row) => `<tr><td>${escape(row.customer)}</td><td>${cell(row)}</td></tr>`).join("") +
		"</table>";

	let message = `<p>${__("Created: {0}. Skipped: {1}. Failed: {2}.", [
		created.length,
		skipped.length,
		failed.length,
	])}</p>`;
	if (created.length) {
		message += table(created, __(ASSIGNMENT_DOCTYPE), (row) =>
			frappe.utils.get_form_link(ASSIGNMENT_DOCTYPE, row.assignment, true),
		);
	}
	if (skipped.length) {
		message += `<p>${__("Skipped")}</p>` + table(skipped, __("Reason"), (row) => escape(row.reason));
	}
	if (failed.length) {
		message +=
			`<p>${__("Failed")}</p>` +
			table(failed, __("Message"), (row) => escape(row.message)) +
			`<p>${__("See {0} for details.", [
				`<a href="/app/error-log?reference_doctype=${encodeURIComponent(ASSIGNMENT_DOCTYPE)}">${__("Error Log")}</a>`,
			])}</p>`;
	}

	let title = __("Success");
	let indicator = "green";
	if (!created.length) {
		title = __("Failure");
		indicator = "red";
	} else if (skipped.length || failed.length) {
		title = __("Partial Success");
		indicator = "orange";
	}
	frappe.msgprint({ title, message, indicator, is_minimizable: true });
}
