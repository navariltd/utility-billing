"""Mark the Sales Invoices made by fixed billing before Billing Source existed on Sales Invoice."""

import json
import os

import frappe
from frappe.modules.utils import sync_customizations_for_doctype
from frappe.query_builder.functions import IfNull

CUSTOMIZATION = "sales_invoice.json"
FIXED_SOURCE = "Fixed Billing"


def execute():
	folder = frappe.get_app_path("utility_billing", "utility_billing", "custom")
	with open(os.path.join(folder, CUSTOMIZATION)) as file:
		sync_customizations_for_doctype(json.load(file), folder, CUSTOMIZATION)

	invoice = frappe.qb.DocType("Sales Invoice")
	(
		frappe.qb.update(invoice)
		.set(invoice.billing_source, FIXED_SOURCE)
		.where(invoice.fixed_utility_bill == 1)
		.where(IfNull(invoice.bill_structure_assignment, "") != "")
		.where(invoice.is_return == 0)
		.where(IfNull(invoice.billing_source, "") != FIXED_SOURCE)
	).run()
