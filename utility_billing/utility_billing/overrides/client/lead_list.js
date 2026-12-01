// Replaces ERPNext's list onload, whose only action is "Create Prospect": a lead
// becomes a customer only through a Utility Service Request
(() => {
	const settings = frappe.listview_settings["Lead"] || {};
	settings.onload = function () {};
	frappe.listview_settings["Lead"] = settings;
})();
