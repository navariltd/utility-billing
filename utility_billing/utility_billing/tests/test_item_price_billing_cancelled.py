"""Tests for the daily Item Price billing job and requests whose Contracts are all cancelled.

Records are written with ``db_insert`` so no hook runs, and rolled back after
each test, Error Log rows included.
"""

import unittest

import frappe
from frappe.utils import getdate, today

from utility_billing.utility_billing.tests import factories
from utility_billing.utility_billing.utils.auto_repeat import create_item_price_sales_invoices

SETTINGS = "Utility Billing Settings"
ITEM = "_Test Cancelled Billing Rent"
PROPERTY = "_Test Cancelled Billing House"
CUSTOMER = "_Test Cancelled Billing Customer"
REQUEST = "_Test Cancelled Billing Request"


class TestBillingJobSkipsCancelledContracts(unittest.TestCase):
	"""The job bills a request unless every one of its Contracts is cancelled."""

	def setUp(self):
		frappe.set_user("Administrator")
		self.errors = set(frappe.get_all("Error Log", pluck="name"))
		factories.ensure_item(ITEM)
		factories.ensure_customer(CUSTOMER)
		factories.ensure_property(PROPERTY)

		request = frappe.get_doc(
			{
				"doctype": "Utility Service Request",
				"name": REQUEST,
				"service_request_from": "Customer",
				"party_name": CUSTOMER,
				"customer": CUSTOMER,
				"company": frappe.db.get_value("Company", {}, "name"),
				"start_date": "2026-01-01",
				"docstatus": 1,
			}
		)
		request.db_insert()
		for fieldname, values in (
			(
				"requested_properties",
				{
					"utility_property": PROPERTY,
					"item_code": ITEM,
					"start_date": "2026-01-01",
					"is_active": 1,
					"enable_auto_billing": 1,
					"rent_billing_approach": "Item Price",
					"billing_date_type": "Specific Day of Month",
					"billing_day_of_month": getdate(today()).day,
				},
			),
			("items", {"item_code": ITEM, "utility_property": PROPERTY, "qty": 1}),
		):
			row = request.append(fieldname, values)
			row.parent = REQUEST
			row.docstatus = 1
			row.db_insert()

	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_document_cache(SETTINGS, SETTINGS)
		for name in set(frappe.get_all("Error Log", pluck="name")) - self.errors:
			frappe.db.delete("Error Log", {"name": name})

	def contract(self, docstatus, suffix):
		frappe.get_doc(
			{
				"doctype": "Contract",
				"name": f"_Test Cancelled Billing Contract {suffix}",
				"party_type": "Customer",
				"party_name": CUSTOMER,
				"utility_service_request": REQUEST,
				"docstatus": docstatus,
			}
		).db_insert()

	def invoices(self):
		create_item_price_sales_invoices()
		return frappe.get_all(
			"Sales Invoice",
			filters={"remarks": ("like", f"%AUTO-BILLING:{REQUEST}:%")},
			pluck="customer",
		)

	def test_request_whose_contracts_are_all_cancelled_is_not_billed(self):
		self.contract(2, "A")
		self.contract(2, "B")

		self.assertEqual(self.invoices(), [])

	def test_request_with_a_submitted_contract_is_billed(self):
		self.contract(2, "A")
		self.contract(1, "B")

		self.assertEqual(self.invoices(), [CUSTOMER])

	def test_request_with_a_draft_contract_is_billed(self):
		self.contract(2, "A")
		self.contract(0, "B")

		self.assertEqual(self.invoices(), [CUSTOMER])

	def test_request_without_a_contract_is_billed_as_before_whatever_require_contract(self):
		for required in (0, 1):
			with self.subTest(require_contract=required):
				frappe.db.set_single_value(
					SETTINGS, "require_contract_before_sales_invoice_creation", required
				)
				frappe.clear_document_cache(SETTINGS, SETTINGS)
				frappe.db.savepoint("billing_job")

				self.assertEqual(self.invoices(), [CUSTOMER])
				frappe.db.rollback(save_point="billing_job")
