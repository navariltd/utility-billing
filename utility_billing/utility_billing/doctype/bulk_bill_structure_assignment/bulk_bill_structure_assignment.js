const RESULT_EVENT = "completed_bulk_bill_structure_assignment";
const ASSIGNMENT_DOCTYPE = "Utility Bill Structure Assignment";
const REPLACE = "Replace current assignments";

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
				"Each assignment is customer level, with no Property. Replace current assignments ends each customer's current assignment the day before the Start Date.",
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

	assign_to: load_customers,
	utility_bill_structure: load_customers,
	start_date: load_customers,
	end_date: load_customers,
	customer: load_customers,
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

	const $wrapper = frm.get_field("customers_html").$wrapper;
	if (!frm.customers_datatable) {
		$wrapper.empty();
		frm.$customer_message = $(`<p class="text-danger"></p>`).appendTo($wrapper);
		frm.$customer_count = $(`<p class="text-muted small"></p>`).appendTo($wrapper);
		const $table = $(`<div class="customer-wrapper"></div>`).appendTo($wrapper);
		frm.$customer_notes = $(`<div class="text-muted small"></div>`).appendTo($wrapper);
		frm.customers_datatable = new frappe.DataTable($table.get(0), {
			columns: customer_columns(),
			data: [],
			checkboxColumn: true,
			checkedRowStatus: false,
			serialNoColumn: false,
			dynamicRowHeight: true,
			layout: "fluid",
			cellHeight: 35,
			disableReorderColumn: true,
		});
	}

	const rows = data.customers.map((row) => [
		row.customer,
		row.customer_name,
		row.territory,
		row.customer_group,
		current_text(row.current),
	]);
	frm.customers_datatable.rowmanager.checkMap = [];
	frm.customers_datatable.options.noDataMessage = no_data_message(frm, data);
	frm.customers_datatable.refresh(rows, customer_columns());
	frm.customer_names = data.customers.map((row) => row.customer);

	frm.$customer_message.text(data.message || "");
	frm.$customer_count.text(data.total ? __("Showing {0} of {1}", [data.customers.length, data.total]) : "");
	const notes = [];
	if (data.hidden) {
		notes.push(__("{0} customers hidden because they cannot be assigned for these dates.", [data.hidden]));
	}
	if (data.replaceable) {
		notes.push(
			__("{0} customers have a current assignment. Switch Assignment Mode to Replace current assignments to replace it.", [
				data.replaceable,
			]),
		);
	}
	frm.$customer_notes.html(notes.map((note) => `<p>${frappe.utils.escape_html(note)}</p>`).join(""));
}

function no_data_message(frm, data) {
	if (data.message) return data.message;
	if (!frm.doc.utility_bill_structure || !frm.doc.start_date) {
		return __("Select a Bill Structure and a Start Date.");
	}
	return frm.doc.assign_to === REPLACE
		? __("No customers with a current assignment to replace match the filters.")
		: __("No customers without an assignment for these dates match the filters.");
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

function current_text(current) {
	if (!current) return "";
	const text = `${current.name} (${current.utility_bill_structure})`;
	const end_date = frappe.datetime.str_to_user(current.end_date);
	return current.replaced
		? __("{0}, will end on {1}", [text, end_date])
		: __("{0}, ended on {1}", [text, end_date]);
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

	frm.call({ method: "confirmation_message", doc: frm.doc, args: { count: customers.length } }).then((r) =>
		frappe.confirm(r.message, () => bulk_assign(frm, customers)),
	);
}

function bulk_assign(frm, customers) {
	frm.call({
		method: "bulk_assign",
		doc: frm.doc,
		args: { customers },
		freeze: true,
		freeze_message: __("Assigning Bill Structure"),
	}).then((r) => {
		if (!r.message) return;
		if (r.message.queued) {
			frappe.show_alert({
				message: __("Assigning {0} customers in the background. The result will show when it finishes.", [
					r.message.count,
				]),
				indicator: "blue",
			});
			return;
		}
		show_result(r.message);
		load_customers(frm);
	});
}

function show_result(result) {
	const created = result.created || [];
	const replaced = result.replaced || [];
	const skipped = result.skipped || [];
	const failed = result.failed || [];
	const escape = frappe.utils.escape_html;
	const link = (name) => frappe.utils.get_form_link(ASSIGNMENT_DOCTYPE, name, true);
	const table = (rows, headings, cells) =>
		`<table class="table table-bordered"><tr><th>${__("Customer")}</th>` +
		headings.map((heading) => `<th>${heading}</th>`).join("") +
		"</tr>" +
		rows
			.map(
				(row) =>
					`<tr><td>${escape(row.customer)}</td>` +
					cells(row)
						.map((cell) => `<td>${cell}</td>`)
						.join("") +
					"</tr>",
			)
			.join("") +
		"</table>";

	let message = `<p>${__("Created: {0}. Replaced: {1}. Skipped: {2}. Failed: {3}.", [
		created.length,
		replaced.length,
		skipped.length,
		failed.length,
	])}</p>`;
	if (created.length) {
		message += table(created, [__(ASSIGNMENT_DOCTYPE)], (row) => [link(row.assignment)]);
	}
	if (replaced.length) {
		message +=
			`<p>${__("Replaced")}</p>` +
			table(replaced, [__("New Assignment"), __("Replaced Assignment")], (row) => [
				link(row.assignment),
				link(row.replaced),
			]);
	}
	if (skipped.length) {
		message += `<p>${__("Skipped")}</p>` + table(skipped, [__("Reason")], (row) => [escape(row.reason)]);
	}
	if (failed.length) {
		message +=
			`<p>${__("Failed")}</p>` +
			table(failed, [__("Message")], (row) => [escape(row.message)]) +
			`<p>${__("See {0} for details.", [
				`<a href="/app/error-log?reference_doctype=${encodeURIComponent(ASSIGNMENT_DOCTYPE)}">${__("Error Log")}</a>`,
			])}</p>`;
	}

	const done = created.length + replaced.length;
	let title = __("Success");
	let indicator = "green";
	if (!done) {
		title = __("Failure");
		indicator = "red";
	} else if (skipped.length || failed.length) {
		title = __("Partial Success");
		indicator = "orange";
	}
	frappe.msgprint({ title, message, indicator, is_minimizable: true });
}
