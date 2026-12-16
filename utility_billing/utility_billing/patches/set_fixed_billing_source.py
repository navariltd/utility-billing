"""Mark the fixed utility bills made before Billing Source and the fixed bill line marker existed."""

import json
import os

import frappe
from frappe.modules.utils import sync_customizations_for_doctype
from frappe.query_builder.functions import IfNull

CUSTOMIZATIONS = ("sales_order.json", "sales_order_item.json", "sales_invoice_item.json")
FIXED_SOURCE = "Fixed Billing"


def execute():
	folder = frappe.get_app_path("utility_billing", "utility_billing", "custom")
	for filename in CUSTOMIZATIONS:
		with open(os.path.join(folder, filename)) as file:
			sync_customizations_for_doctype(json.load(file), folder, filename)

	order = frappe.qb.DocType("Sales Order")
	(
		frappe.qb.update(order)
		.set(order.billing_source, FIXED_SOURCE)
		.where(order.fixed_utility_bill == 1)
		.where(IfNull(order.bill_structure_assignment, "") != "")
		.where(IfNull(order.billing_source, "") != FIXED_SOURCE)
	).run()

	for doctype in ("Sales Order", "Sales Invoice"):
		bill = frappe.qb.DocType(doctype)
		line = frappe.qb.DocType(f"{doctype} Item")
		fixed_bills = (
			frappe.qb.from_(bill)
			.select(bill.name)
			.where(bill.fixed_utility_bill == 1)
			.where(IfNull(bill.bill_structure_assignment, "") != "")
		)
		(
			frappe.qb.update(line)
			.set(line.fixed_bill_line, 1)
			.where(line.parenttype == doctype)
			.where(line.parent.isin(fixed_bills))
			.where(IfNull(line.fixed_bill_line, 0) == 0)
		).run()
