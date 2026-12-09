"""Tests for the Allow Create Contract and Sales Invoice on Request setting.

Covers the value that reaches the request form and the Contract and Sales
Invoice made from a request. Records are written with ``db_insert`` where no
hook is wanted, and rolled back after each test.
"""

import unittest

import frappe
from frappe.utils import add_days, today

from utility_billing.utility_billing.doctype.utility_service_request import utility_service_request
from utility_billing.utility_billing.doctype.utility_service_request.utility_service_request import (
	create_contract,
	create_sales_invoice_doc,
)
from utility_billing.utility_billing.overrides.server import contract as contract_hooks
from utility_billing.utility_billing.tests import factories

SETTINGS = "Utility Billing Settings"
SELLING_SETTINGS = "Selling Settings"
FIELD = "allow_create_contract_and_invoice"
ITEM = "_Test Contract Button Service"
PROPERTY = "_Test Contract Button House"
CUSTOMER = "_Test Contract Button Customer"
REQUEST = "_Test Contract Button Request"


class RequestCase(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.errors = set(frappe.get_all("Error Log", pluck="name"))
		factories.ensure_item(ITEM)
		factories.ensure_customer(CUSTOMER)
		frappe.get_doc(
			{
				"doctype": "Utility Property",
				"name": PROPERTY,
				"property_name": PROPERTY,
				"is_group": 0,
				"status": "Available",
			}
		).db_insert()

		self.company = frappe.db.get_value("Company", {}, "name")
		request = frappe.get_doc(
			{
				"doctype": "Utility Service Request",
				"name": REQUEST,
				"service_request_from": "Customer",
				"party_name": CUSTOMER,
				"customer": CUSTOMER,
				"company": self.company,
				"start_date": "2026-03-01",
				"end_date": "2031-03-01",
				"docstatus": 1,
			}
		)
		request.db_insert()
		row = request.append(
			"requested_properties",
			{
				"utility_property": PROPERTY,
				"start_date": "2026-03-01",
				"end_date": "2031-03-01",
				"is_active": 1,
			},
		)
		row.parent = REQUEST
		row.db_insert()

	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_document_cache(SETTINGS, SETTINGS)
		for name in set(frappe.get_all("Error Log", pluck="name")) - self.errors:
			frappe.db.delete("Error Log", {"name": name})

	def set_settings(self, **values):
		for fieldname, value in values.items():
			frappe.db.set_single_value(SETTINGS, fieldname, value)
		frappe.clear_document_cache(SETTINGS, SETTINGS)


class TestSettingReachesTheForm(RequestCase):
	"""The setting reaches the request form through its onload values."""

	def onload_value(self):
		request = frappe.get_doc("Utility Service Request", REQUEST)
		request.run_method("onload")
		return request.get_onload().get(FIELD)

	def test_the_setting_is_off_by_default(self):
		self.assertEqual(frappe.get_meta(SETTINGS).get_field(FIELD).default, "0")

	def test_off_reaches_the_form_as_0(self):
		self.set_settings(**{FIELD: 0})
		self.assertEqual(self.onload_value(), 0)

	def test_on_reaches_the_form_as_1(self):
		self.set_settings(**{FIELD: 1})
		self.assertEqual(self.onload_value(), 1)


class TestContractFromRequest(RequestCase):
	"""The Contract made by Create > Contract."""

	def test_contract_made_from_the_request_links_back_and_copies_the_properties(self):
		name = create_contract(REQUEST)
		contract = frappe.get_doc("Contract", name)

		self.assertEqual(contract.utility_service_request, REQUEST)
		self.assertEqual(contract.party_name, CUSTOMER)
		self.assertEqual([row.utility_property for row in contract.properties], [PROPERTY])
		self.assertEqual(contract.docstatus, 0)

	def test_contract_submit_still_needs_the_property_available(self):
		contract = frappe.get_doc("Contract", create_contract(REQUEST))
		frappe.db.set_value("Utility Property", PROPERTY, "status", "Occupied")

		with self.assertRaises(frappe.ValidationError) as raised:
			contract_hooks.before_submit(contract, "before_submit")
		self.assertIn("is not available", str(raised.exception))

		frappe.db.set_value("Utility Property", PROPERTY, "status", "Available")
		contract_hooks.before_submit(contract, "before_submit")


class TestSalesInvoiceFromRequest(RequestCase):
	"""The Sales Invoice made by Create > Sales Invoice, with Sales Order Required off."""

	def setUp(self):
		super().setUp()
		frappe.db.set_single_value(SELLING_SETTINGS, "so_required", "No")
		frappe.clear_document_cache(SELLING_SETTINGS, SELLING_SETTINGS)

	def tearDown(self):
		super().tearDown()
		frappe.clear_document_cache(SELLING_SETTINGS, SELLING_SETTINGS)

	def invoice(self):
		return create_sales_invoice_doc(
			docname=REQUEST,
			items=[{"item_code": ITEM, "qty": 1, "rate": 100}],
			posting_date=today(),
			due_date=add_days(today(), 30),
			company=self.company,
		)

	def submitted_contract(self, is_signed=0):
		frappe.get_doc(
			{
				"doctype": "Contract",
				"name": f"_Test Contract Button Contract {is_signed}",
				"party_type": "Customer",
				"party_name": CUSTOMER,
				"utility_service_request": REQUEST,
				"start_date": "2026-03-01",
				"end_date": "2031-03-01",
				"is_signed": is_signed,
				"docstatus": 1,
			}
		).db_insert()

	def test_the_method_is_whitelisted(self):
		self.assertIn(utility_service_request.create_sales_invoice_doc, frappe.whitelisted)

	def test_invoice_links_back_to_the_request(self):
		self.set_settings(require_contract_before_sales_invoice_creation=0)

		invoice = frappe.get_doc("Sales Invoice", self.invoice())

		self.assertEqual(invoice.utility_service_request, REQUEST)
		self.assertEqual(invoice.customer, CUSTOMER)
		self.assertEqual([(row.item_code, row.qty) for row in invoice.items], [(ITEM, 1)])
		self.assertEqual(invoice.docstatus, 0)

	def test_require_contract_refuses_a_request_without_a_submitted_contract(self):
		self.set_settings(require_contract_before_sales_invoice_creation=1, require_signed_contract=0)

		with self.assertRaises(frappe.ValidationError) as raised:
			self.invoice()
		self.assertIn("has no submitted Contract", str(raised.exception))

	def test_require_contract_allows_a_request_with_a_submitted_contract(self):
		self.set_settings(require_contract_before_sales_invoice_creation=1, require_signed_contract=0)
		self.submitted_contract()

		self.assertTrue(self.invoice())

	def test_require_signed_contract_needs_the_contract_signed(self):
		self.set_settings(require_contract_before_sales_invoice_creation=1, require_signed_contract=1)
		self.submitted_contract(is_signed=0)

		with self.assertRaises(frappe.ValidationError) as raised:
			self.invoice()
		self.assertIn("has no signed, submitted Contract", str(raised.exception))

		self.submitted_contract(is_signed=1)
		self.assertTrue(self.invoice())
