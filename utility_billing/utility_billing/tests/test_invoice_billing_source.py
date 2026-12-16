"""Tests for Billing Source on Sales Invoices.

An invoice is Fixed Billing when the fixed billing job makes it, or when it is
made from Sales Orders that are all Fixed Billing. Every other invoice is
blank, and a saved value never changes. Every test rolls back.
"""

from unittest.mock import patch

import frappe
from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return
from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice
from frappe.client import insert as rest_insert
from frappe.utils import add_months

from utility_billing.utility_billing.patches import set_invoice_billing_source
from utility_billing.utility_billing.tests.test_fixed_order_source import (
	EXTRA_ITEM,
	PRICE_LIST,
	FixedOrderCase,
)
from utility_billing.utility_billing.utils.fixed_billing import FIXED_SOURCE, create_bill, start_billing


class InvoiceCase(FixedOrderCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_value("Customer", self.customer, "so_required", 1)

	def fixed_order(self):
		order = self.first_order()
		order.submit()
		return order

	def normal_order(self):
		order = self.manual_order()
		order.submit()
		return order

	def invoice_from(self, *orders, **values):
		invoice = None
		for order in orders:
			invoice = make_sales_invoice(order.name, target_doc=invoice)
		invoice.update(values)
		return invoice.insert(ignore_permissions=True)

	def fixed_invoice(self):
		result = start_billing(self.assignment(), self.date, "Sales Invoice")
		return frappe.get_doc("Sales Invoice", result["name"])

	def manual_invoice(self, **values):
		invoice = frappe.new_doc("Sales Invoice")
		invoice.update(
			{
				"customer": self.customer,
				"company": self.company,
				"posting_date": self.date,
				"due_date": self.date,
				"set_posting_time": 1,
				"selling_price_list": PRICE_LIST,
				"items": [{"item_code": EXTRA_ITEM, "qty": 1, "rate": 10}],
				**values,
			}
		)
		return invoice.insert(ignore_permissions=True)


class TestInvoiceBillingSource(InvoiceCase):
	def test_an_invoice_made_by_fixed_billing_is_fixed_billing(self):
		self.assertEqual(self.fixed_invoice().billing_source, FIXED_SOURCE)

	def test_an_invoice_from_a_fixed_order_is_fixed_billing(self):
		order = self.fixed_order()

		invoice = self.invoice_from(order)

		self.assertEqual(invoice.billing_source, FIXED_SOURCE)
		self.assertEqual({row.sales_order for row in invoice.items}, {order.name})

	def test_a_line_added_to_an_invoice_from_a_fixed_order_keeps_it(self):
		invoice = make_sales_invoice(self.fixed_order().name)
		invoice.append("items", {"item_code": EXTRA_ITEM, "qty": 1, "rate": 30})

		self.assertEqual(invoice.insert(ignore_permissions=True).billing_source, FIXED_SOURCE)

	def test_an_invoice_from_a_normal_order_is_blank_even_when_sent_with_it(self):
		invoice = self.invoice_from(self.normal_order(), billing_source=FIXED_SOURCE)

		self.assertFalse(invoice.billing_source)

	def test_a_manual_invoice_is_blank_even_when_sent_with_it(self):
		self.assertFalse(self.manual_invoice(billing_source=FIXED_SOURCE).billing_source)

	def test_a_rest_insert_is_blank(self):
		invoice = rest_insert(
			{
				"doctype": "Sales Invoice",
				"customer": self.customer,
				"company": self.company,
				"posting_date": str(self.date),
				"due_date": str(self.date),
				"set_posting_time": 1,
				"selling_price_list": PRICE_LIST,
				"billing_source": FIXED_SOURCE,
				"items": [{"item_code": EXTRA_ITEM, "qty": 1, "rate": 10}],
			}
		)

		self.assertFalse(frappe.db.get_value("Sales Invoice", invoice["name"], "billing_source"))

	def test_a_saved_value_does_not_change(self):
		fixed = self.invoice_from(self.fixed_order())
		fixed.billing_source = None
		fixed.save(ignore_permissions=True)
		fixed.submit()
		self.assertEqual(frappe.db.get_value("Sales Invoice", fixed.name, "billing_source"), FIXED_SOURCE)

		manual = self.manual_invoice()
		manual.billing_source = FIXED_SOURCE
		manual.save(ignore_permissions=True)
		self.assertFalse(frappe.db.get_value("Sales Invoice", manual.name, "billing_source"))


class TestCopies(InvoiceCase):
	def cancelled(self, invoice):
		invoice.submit()
		invoice.cancel()
		return invoice

	def duplicate(self, invoice):
		copy = frappe.copy_doc(invoice, ignore_no_copy=False)
		copy.docstatus = 0
		copy.billing_source = FIXED_SOURCE
		return copy.insert(ignore_permissions=True)

	def amend(self, invoice):
		copy = frappe.copy_doc(invoice)
		copy.docstatus = 0
		copy.amended_from = invoice.name
		copy.set("workflow_state", None)
		return copy.insert(ignore_permissions=True)

	def test_duplicate_and_amend_of_an_invoice_from_a_fixed_order_lose_it(self):
		order = self.fixed_order()
		original = self.cancelled(self.invoice_from(order))

		amended = self.amend(original)
		self.assertEqual(amended.items[0].sales_order, order.name)
		self.assertFalse(amended.billing_source)
		amended.delete()

		with self.assertRaisesRegex(frappe.ValidationError, "already have a bill for this month"):
			self.duplicate(original)

		order.reload()
		order.cancel()
		duplicate = self.duplicate(original)
		self.assertFalse([row.sales_order for row in duplicate.items if row.sales_order])
		self.assertFalse(duplicate.billing_source)

	def test_duplicate_and_amend_of_an_invoice_made_by_fixed_billing_lose_it(self):
		original = self.cancelled(self.fixed_invoice())

		duplicate = self.duplicate(original)
		self.assertFalse(duplicate.billing_source)
		duplicate.delete()

		self.assertFalse(self.amend(original).billing_source)

	def test_a_return_of_a_fixed_invoice_is_blank(self):
		invoice = self.invoice_from(self.fixed_order())
		invoice.submit()

		credit_note = make_sales_return(invoice.name)
		credit_note.insert(ignore_permissions=True)

		self.assertEqual(credit_note.items[0].sales_order, invoice.items[0].sales_order)
		self.assertFalse(credit_note.billing_source)


class TestMixedOrders(InvoiceCase):
	def test_a_normal_order_after_a_fixed_one_saves_blank(self):
		fixed, normal = self.fixed_order(), self.normal_order()

		invoice = self.invoice_from(fixed, normal)

		self.assertEqual({row.sales_order for row in invoice.items}, {fixed.name, normal.name})
		self.assertFalse(invoice.fixed_utility_bill)
		self.assertFalse(invoice.billing_source)

	def test_a_fixed_order_after_a_normal_one_is_refused(self):
		normal, fixed = self.normal_order(), self.fixed_order()

		with self.assertRaisesRegex(frappe.ValidationError, "must come from one Sales Order"):
			self.invoice_from(normal, fixed)


class TestInvoicePatch(InvoiceCase):
	def test_it_marks_invoices_made_by_fixed_billing_and_can_run_twice(self):
		assignment = self.assignment()
		direct = create_bill(assignment, self.date, "Sales Invoice")
		order = create_bill(assignment, add_months(self.date, 1), "Sales Order")
		order.submit()
		from_order = self.invoice_from(order)
		from_order.submit()
		credit_note = make_sales_return(from_order.name).insert(ignore_permissions=True)
		manual = self.manual_invoice()
		normal = self.invoice_from(self.normal_order())
		for name in (direct.name, from_order.name):
			frappe.db.set_value("Sales Invoice", name, "billing_source", None)

		with patch.object(set_invoice_billing_source, "sync_customizations_for_doctype"):
			set_invoice_billing_source.execute()
			set_invoice_billing_source.execute()

		sources = {
			name: frappe.db.get_value("Sales Invoice", name, "billing_source")
			for name in (direct.name, from_order.name, credit_note.name, manual.name, normal.name)
		}
		self.assertEqual(
			sources,
			{
				direct.name: FIXED_SOURCE,
				from_order.name: FIXED_SOURCE,
				credit_note.name: None,
				manual.name: None,
				normal.name: None,
			},
		)
