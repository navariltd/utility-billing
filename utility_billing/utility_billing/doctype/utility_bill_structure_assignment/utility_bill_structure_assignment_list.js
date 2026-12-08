frappe.listview_settings["Utility Bill Structure Assignment"] = {
	onload(listview) {
		if (!frappe.model.can_write("Bulk Bill Structure Assignment")) return;
		listview.page.add_inner_button(__("Bulk Assign"), () =>
			frappe.set_route("Form", "Bulk Bill Structure Assignment"),
		);
	},
};
