// A lead becomes a customer only through a Utility Service Request, so the Lead
// form offers no other way to convert it.
const LEAD_CREATE_BUTTONS = ["Customer", "Opportunity", "Quotation", "Prospect"];

frappe.ui.form.on("Lead", {
	setup(frm) {
		// Hides the "+" for these in Connections
		frm.can_make_methods = frm.can_make_methods || {};
		LEAD_CREATE_BUTTONS.forEach((doctype) => {
			frm.can_make_methods[doctype] = () => false;
		});
	},
});

// ERPNext adds the buttons in its controller's refresh, which runs after the
// frappe.ui.form.on handlers; custom_refresh runs after the controller's refresh
cur_frm.cscript.custom_refresh = function () {
	const frm = this.frm || cur_frm;
	LEAD_CREATE_BUTTONS.forEach((label) => frm.remove_custom_button(__(label), __("Create")));
	frm.remove_custom_button(__("Add to Prospect"), __("Action"));
};
