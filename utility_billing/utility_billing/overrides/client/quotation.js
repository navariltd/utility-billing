// A quotation made from a Utility Service Request gets its Sales Order from the
// request, and keeps its party and request link. The server refuses the same.

frappe.ui.form.on("Quotation", {
	setup(frm) {
		// Hides the "+" for Sales Order in Connections
		frm.can_make_methods = frm.can_make_methods || {};
		frm.can_make_methods["Sales Order"] = () => !frm.doc.utility_service_request;
	},

	refresh(frm) {
		const from_request = !!frm.doc.utility_service_request;
		["quotation_to", "party_name", "utility_service_request"].forEach((field) =>
			frm.set_df_property(field, "read_only", from_request || field === "utility_service_request" ? 1 : 0),
		);
	},
});

// ERPNext adds the buttons in its controller's refresh, which runs after the
// frappe.ui.form.on handlers; custom_refresh runs after the controller's refresh
cur_frm.cscript.custom_refresh = function () {
	const frm = this.frm || cur_frm;
	if (frm.doc.utility_service_request) {
		frm.remove_custom_button(__("Sales Order"), __("Create"));
	}
};
