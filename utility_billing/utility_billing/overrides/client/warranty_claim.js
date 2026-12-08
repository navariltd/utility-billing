frappe.ui.form.on("Warranty Claim", {
	refresh: function (frm) {
		set_serial_no_query(frm);
		set_request_query(frm);
		set_assignment_button(frm);
	},

	after_save: function (frm) {
		set_assignment_button(frm);
	},

	status: function (frm) {
		set_assignment_button(frm);
	},

	item_code: function (frm) {
		frm.set_value("serial_no", "");
		set_serial_no_query(frm);
	},

	company: function (frm) {
		frm.set_value("serial_no", "");
		set_serial_no_query(frm);
	},
});

async function set_serial_no_query(frm) {
	const closed_claims = await frappe.db.get_list("Warranty Claim", {
		filters: {
			status: "Closed",
			docstatus: ["<", 2],
			name: ["!=", frm.doc.name],
		},
		fields: ["serial_no"],
		limit_page_length: 0,
	});

	const closed_serials = [
		...new Set(closed_claims.map((claim) => claim.serial_no).filter(Boolean)),
	];

	console.log("Closed serials:", closed_serials);

	let filters = {
		status: "Active",
	};

	if (frm.doc.item_code) {
		filters.item_code = frm.doc.item_code;
	}

	if (frm.doc.company) {
		filters.company = frm.doc.company;
	}

	if (closed_serials.length) {
		filters.name = ["not in", closed_serials];
	}

	console.log("Serial number filters:", filters);

	frm.set_query("serial_no", function () {
		return {
			filters: filters,
		};
	});
}

// The customer's requests, limited to the claim's property when one is set
function set_request_query(frm) {
	frm.set_query("utility_service_request", () => ({
		query: "utility_billing.utility_billing.utils.request_link.customer_request_query",
		filters: { customer: frm.doc.customer, utility_property: frm.doc.utility_property },
	}));
}

/**
 * Create > Bill Structure Assignment, the step after a claim is Closed.
 *
 * Shown for a saved Closed claim with a customer and a serial number, also
 * while the form has unsaved changes; clicking then asks to save first. When an assignment already
 * covers today for the customer, company and property, it is named and the user
 * is asked before another opens. The server checks again.
 */
function set_assignment_button(frm) {
	const label = __("Bill Structure Assignment");
	frm.remove_custom_button(label, __("Create"));

	if (frm.is_new() || frm.doc.status !== "Closed" || !frm.doc.customer || !frm.doc.serial_no) return;

	frm.add_custom_button(label, () => new_bill_structure_assignment(frm), __("Create"));
}

async function new_bill_structure_assignment(frm) {
	if (frm.is_dirty()) {
		frappe.msgprint(__("Save the Warranty Claim first."));
		return;
	}

	const covering = (
		await frappe.call({
			method: "utility_billing.utility_billing.utils.request_link.claim_covering_assignment",
			args: { source_name: frm.doc.name },
		})
	).message;
	const open = () =>
		frappe.model.open_mapped_doc({
			method: "utility_billing.utility_billing.utils.request_link.make_bill_structure_assignment",
			frm: frm,
		});
	if (!covering) {
		open();
		return;
	}

	frappe.confirm(
		__("Customer {0} already has Bill Structure Assignment {1} covering today. Create another?", [
			frappe.utils.escape_html(frm.doc.customer),
			frappe.utils.get_form_link("Utility Bill Structure Assignment", covering, true),
		]),
		open,
	);
}
