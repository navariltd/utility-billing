// Copyright (c) 2024, Navari and contributors
// For license information, please see license.txt

frappe.ui.form.on("Utility Billing Settings", {
	refresh(frm) {
		frm.fields_dict["default_parent_cost_centers"].grid.get_field(
			"parent_cost_center"
		).get_query = function (doc, cdt, cdn) {
			const row = locals[cdt][cdn];

			return {
				filters: {
					is_group: 1,
					company: row.company || undefined,
				},
			};
		};
		setup_utility_branding_fields(frm);
	},

	generate_demo_data(frm) {
		frappe.call({
			method: "frappe.client.get_value",
			args: {
				doctype: "Company",
				filters: { name: "Utility and Rental (Demo)" },
				fieldname: "name",
			},
			callback: function (r) {
				if (r.message && r.message.name) {
					frappe.msgprint({
						title: __("Demo Exists"),
						message: __("Demo setup already exists. Cannot generate data again."),
						indicator: "red",
					});
				} else {
					proceed_with_generate();
				}
			},
		});

		function proceed_with_generate() {
			frappe.confirm(
				__(
					"Are you sure you want to generate utility billing and property management demo data?"
				),
				() => {
					frappe.call({
						method: "utility_billing.setup.demo.setup_demo_data",
						freeze: true,
						freeze_message: __(
							"Generating utility billing and property management demo data..."
						),
						callback: function (r) {
							frappe.show_alert({
								message: __(
									"Utility billing and property management demo data successfully generated"
								),
								indicator: "green",
							});
						},
					});
				}
			);
		}
	},

	clear_demo_data(frm) {
		frappe.call({
			method: "frappe.client.get_value",
			args: {
				doctype: "Company",
				filters: { name: "Utility and Rental (Demo)" },
				fieldname: "name",
			},
			callback: function (r) {
				if (!r.message || !r.message.name) {
					frappe.msgprint({
						title: __("Demo Setup Not Found"),
						message: __("Demo data does not exist. Nothing to clear."),
						indicator: "orange",
					});
				} else {
					proceed_with_clear();
				}
			},
		});

		function proceed_with_clear() {
			frappe.confirm(
				__(
					"Are you sure you want to clear all utility billing and property management demo data?"
				),
				() => {
					frappe.call({
						method: "utility_billing.setup.demo.clear_demo_data",
						freeze: true,
						freeze_message: __(
							"Clearing utility billing and property management demo data..."
						),
						callback: function (r) {
							frappe.show_alert({
								message: __(
									"Utility billing and property management demo data successfully cleared"
								),
								indicator: "green",
							});
						},
					});
				}
			);
		}
	},
});

function setup_utility_branding_fields(frm) {
	const is_admin =
		frappe.session.user === "Administrator" || frappe.user.has_role("System Manager");
	if (!is_admin) {
		return;
	}

	for (const fieldname of ["app_logo", "app_favicon"]) {
		const field = frm.get_field(fieldname);
		if (field && !field._utility_branding_upload_wrapped) {
			field._utility_branding_upload_wrapped = true;
			const orig_set_upload_options = field.set_upload_options.bind(field);
			field.set_upload_options = function () {
				orig_set_upload_options();
				this.upload_options.make_attachments_public = 1;
				this.upload_options.allow_web_link = false;
				this.upload_options.allow_toggle_private = false;
				this.upload_options.allow_take_photo = false;
				this.upload_options.restrictions = Object.assign(
					{},
					this.upload_options.restrictions,
					{
						allowed_file_types: ["image/png", "image/jpeg", "image/webp"],
						max_file_size: 2 * 1024 * 1024,
					}
				);
			};
		}
	}

	frm.remove_custom_button(__("Restore Default Branding"));
	frm.add_custom_button(__("Restore Default Branding"), () => {
		frm.set_value("app_title", "");
		frm.set_value("app_logo", "");
		frm.set_value("app_favicon", "");
	});
}
