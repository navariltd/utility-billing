"""Tests for Billing Source on Sales Orders, the lines of fixed orders and the Meter Readings table.

Only the fixed billing job marks an order Fixed Billing; every other way of
making an order leaves it blank, and a saved value never changes. A fixed
order recalculates its structure lines on every save and submit and keeps the
lines a user adds, for its own month only. The Meter Readings table has one
row per reading line. Every test rolls back.
"""

from unittest.mock import patch

import frappe
from frappe.client import insert as rest_insert
from frappe.model.workflow import is_transition_condition_satisfied
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_months, get_first_day, getdate, nowdate, today

from utility_billing.utility_billing.doctype.meter_reading.meter_reading import create_sales_order
from utility_billing.utility_billing.doctype.utility_service_request.utility_service_request import (
	create_sales_order_doc,
)
from utility_billing.utility_billing.patches import set_fixed_billing_source
from utility_billing.utility_billing.tests import factories
from utility_billing.utility_billing.tests.test_request_quotation_order import QuotationOrderCase
from utility_billing.utility_billing.utils.fixed_billing import FIXED_SOURCE, start_billing
from utility_billing.utility_billing.utils.utils import sync_meter_readings

CUSTOMER = "_Test Fixed Order Customer"
PRICE_LIST = "_Test Fixed Order Price List"
STRUCTURE_ITEM = "_Test Fixed Order Rent"
EXTRA_ITEM = "_Test Fixed Order Extra"
METERED_ITEM = "_Test Fixed Order Water"
SEND = 'doc.billing_source != "Fixed Billing"'
FIXED = 'doc.billing_source == "Fixed Billing"'


def company() -> str:
	return frappe.db.get_value("Company", {}, "name")


def fiscal_year(date) -> str:
	name = frappe.db.get_value(
		"Fiscal Year", {"year_start_date": ("<=", date), "year_end_date": (">=", date)}, "name"
	)
	if name:
		return name

	year = getdate(date).year
	return (
		frappe.get_doc(
			{
				"doctype": "Fiscal Year",
				"year": f"_Test {year}",
				"year_start_date": f"{year}-01-01",
				"year_end_date": f"{year}-12-31",
				"companies": [{"company": company()}],
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def lines(order):
	return [(row.item_code, row.rate, row.fixed_bill_line) for row in order.items]


class FixedOrderCase(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.company = company()
		self.date = getdate(today())
		currency = frappe.get_cached_value("Company", self.company, "default_currency")
		factories.ensure_price_list(PRICE_LIST)
		frappe.db.set_value("Price List", PRICE_LIST, "currency", currency)
		self.customer = factories.ensure_customer(CUSTOMER)
		frappe.db.set_value("Customer", self.customer, "default_price_list", PRICE_LIST)
		for item_code in (STRUCTURE_ITEM, EXTRA_ITEM):
			factories.ensure_item(item_code)
		fiscal_year(add_months(self.date, 1))
		structure = frappe.get_doc(
			{
				"doctype": "Utility Bill Structure",
				"fiscal_year": fiscal_year(self.date),
				"company": self.company,
				"metered_billing": 0,
				"items": [{"item": STRUCTURE_ITEM, "amount": 500}],
			}
		).insert(ignore_permissions=True, set_name="_Test Fixed Order Structure")
		structure.submit()
		self.structure = structure.name

	def tearDown(self):
		frappe.db.rollback()

	def assignment(self, **values):
		assignment = frappe.get_doc(
			{
				"doctype": "Utility Bill Structure Assignment",
				"customer": self.customer,
				"company": self.company,
				"utility_bill_structure": self.structure,
				"start_date": get_first_day(self.date),
				**values,
			}
		).insert(ignore_permissions=True)
		assignment.submit()
		return assignment

	def first_order(self, assignment=None):
		assignment = assignment or self.assignment()
		result = start_billing(assignment, self.date, "Sales Order")
		self.repeat = result["auto_repeat"]
		return frappe.get_doc("Sales Order", result["name"])

	def recurring_order(self):
		repeat = frappe.get_doc("Auto Repeat", self.repeat)
		repeat.next_schedule_date = add_months(self.date, 1)
		return repeat.make_new_document()

	def manual_order(self, **values):
		order = frappe.new_doc("Sales Order")
		order.update(
			{
				"customer": self.customer,
				"company": self.company,
				"transaction_date": self.date,
				"delivery_date": self.date,
				"selling_price_list": PRICE_LIST,
				"items": [{"item_code": EXTRA_ITEM, "qty": 1, "rate": 10, "delivery_date": self.date}],
				**values,
			}
		)
		return order.insert(ignore_permissions=True)

	def add_line(self, order, item_code, rate, qty=1):
		order.append("items", {"item_code": item_code, "qty": qty, "rate": rate, "delivery_date": self.date})


class TestBillingSource(FixedOrderCase):
	def test_the_first_and_the_recurring_order_are_fixed_billing(self):
		first = self.first_order()
		recurring = self.recurring_order()

		for order in (first, recurring):
			self.assertEqual((order.billing_source, order.docstatus), (FIXED_SOURCE, 0))
		self.assertEqual(recurring.auto_repeat, self.repeat)

	def test_a_manual_order_is_blank_even_when_sent_with_it(self):
		self.assertFalse(self.manual_order(billing_source=FIXED_SOURCE).billing_source)

	def test_a_rest_insert_is_blank(self):
		order = rest_insert(
			{
				"doctype": "Sales Order",
				"customer": self.customer,
				"company": self.company,
				"transaction_date": str(self.date),
				"delivery_date": str(self.date),
				"selling_price_list": PRICE_LIST,
				"billing_source": FIXED_SOURCE,
				"items": [{"item_code": EXTRA_ITEM, "qty": 1, "rate": 10, "delivery_date": str(self.date)}],
			}
		)

		self.assertFalse(frappe.db.get_value("Sales Order", order["name"], "billing_source"))

	def test_a_request_order_is_blank(self):
		request = frappe.new_doc("Utility Service Request")
		request.update({"service_request_from": "Customer", "party_name": self.customer, "company": self.company})
		request.append("items", {"item_code": EXTRA_ITEM, "qty": 1, "rate": 10})
		request.flags.ignore_mandatory = True
		request.flags.ignore_links = True
		request.insert(ignore_permissions=True)

		name = create_sales_order_doc(request.name, [{"item_code": EXTRA_ITEM, "qty": 1, "rate": 10}])

		self.assertFalse(frappe.db.get_value("Sales Order", name, "billing_source"))

	def test_duplicate_and_amend_lose_it(self):
		original = self.first_order()
		original.submit()
		original.cancel()

		duplicate = frappe.copy_doc(original, ignore_no_copy=False)
		duplicate.docstatus = 0
		self.assertFalse(duplicate.billing_source)
		duplicate.billing_source = FIXED_SOURCE
		duplicate.insert(ignore_permissions=True)
		self.assertFalse(duplicate.billing_source)
		self.assertTrue(duplicate.fixed_utility_bill)
		duplicate.delete()

		amended = frappe.copy_doc(original, ignore_no_copy=False)
		amended.docstatus = 0
		amended.amended_from = original.name
		amended.billing_source = FIXED_SOURCE
		amended.insert(ignore_permissions=True)
		self.assertFalse(amended.billing_source)

	def test_a_saved_value_does_not_change(self):
		fixed = self.first_order()
		fixed.billing_source = None
		fixed.save(ignore_permissions=True)

		manual = self.manual_order()
		manual.billing_source = FIXED_SOURCE
		manual.save(ignore_permissions=True)

		self.assertEqual(frappe.db.get_value("Sales Order", fixed.name, "billing_source"), FIXED_SOURCE)
		self.assertFalse(frappe.db.get_value("Sales Order", manual.name, "billing_source"))


class TestQuotationOrder(QuotationOrderCase):
	def test_a_quotation_order_is_blank(self):
		self.assertFalse(self.order(self.quotation()).billing_source)


class TestRequestLink(FixedOrderCase):
	def request(self):
		request = frappe.new_doc("Utility Service Request")
		request.update({"service_request_from": "Customer", "party_name": self.customer, "company": self.company})
		request.flags.ignore_mandatory = True
		request.flags.ignore_links = True
		return request.insert(ignore_permissions=True)

	def test_the_assignment_request_is_copied_to_the_order(self):
		request = self.request()

		order = self.first_order(self.assignment(utility_service_request=request.name))

		self.assertEqual(order.utility_service_request, request.name)

	def test_none_without_one(self):
		self.assertFalse(self.first_order().utility_service_request)

	def test_a_fixed_invoice_does_not_take_it(self):
		request = self.request()
		assignment = self.assignment(utility_service_request=request.name)
		frappe.db.set_value("Customer", self.customer, "so_required", 1)

		result = start_billing(assignment, self.date, "Sales Invoice")

		self.assertFalse(frappe.db.get_value("Sales Invoice", result["name"], "utility_service_request"))


class TestFixedOrderLines(FixedOrderCase):
	def test_added_lines_survive_save_and_submit_while_structure_lines_are_recalculated(self):
		order = self.first_order()
		order.items[0].rate = 1
		self.add_line(order, EXTRA_ITEM, 30, qty=2)
		self.add_line(order, STRUCTURE_ITEM, 99)

		order.save(ignore_permissions=True)
		expected = [(STRUCTURE_ITEM, 500, 1), (EXTRA_ITEM, 30, 0), (STRUCTURE_ITEM, 99, 0)]
		self.assertEqual(lines(order), expected)

		order.submit()
		self.assertEqual(lines(frappe.get_doc("Sales Order", order.name)), expected)
		self.assertEqual(order.net_total, 500 + 60 + 99)

	def test_a_line_marked_by_hand_is_rebuilt_not_kept(self):
		order = self.first_order()
		self.add_line(order, EXTRA_ITEM, 30)
		order.items[-1].fixed_bill_line = 1

		order.save(ignore_permissions=True)

		self.assertEqual(lines(order), [(STRUCTURE_ITEM, 500, 1)])

	def test_the_next_month_has_only_the_structure_lines(self):
		order = self.first_order()
		self.add_line(order, EXTRA_ITEM, 30)
		order.save(ignore_permissions=True)
		order.submit()

		recurring = self.recurring_order()

		self.assertEqual(lines(recurring), [(STRUCTURE_ITEM, 500, 1)])
		self.assertEqual(getdate(recurring.utility_billing_date), getdate(add_months(self.date, 1)))


class TestPatch(FixedOrderCase):
	def test_it_marks_fixed_orders_and_their_lines_and_can_run_twice(self):
		fixed = self.first_order()
		frappe.db.set_value("Sales Order", fixed.name, "billing_source", None)
		frappe.db.set_value("Sales Order Item", {"parent": fixed.name}, "fixed_bill_line", 0)
		manual = self.manual_order()

		with patch.object(set_fixed_billing_source, "sync_customizations_for_doctype"):
			set_fixed_billing_source.execute()
			set_fixed_billing_source.execute()

		self.assertEqual(frappe.db.get_value("Sales Order", fixed.name, "billing_source"), FIXED_SOURCE)
		self.assertEqual(
			frappe.get_all("Sales Order Item", filters={"parent": fixed.name}, pluck="fixed_bill_line"), [1]
		)
		self.assertFalse(frappe.db.get_value("Sales Order", manual.name, "billing_source"))
		self.assertEqual(
			frappe.get_all("Sales Order Item", filters={"parent": manual.name}, pluck="fixed_bill_line"), [0]
		)


class TestWorkflowConditions(FixedOrderCase):
	def workflow(self):
		return frappe.get_doc(
			{
				"doctype": "Workflow",
				"workflow_name": "_Test Fixed Order Approval",
				"document_type": "Sales Order",
				"workflow_state_field": "workflow_state",
				"transitions": [
					{"state": "Draft", "action": "Send for Approval", "next_state": "Pending Approval", "allowed": "Sales User", "condition": SEND},
					{"state": "Draft", "action": "Submit Fixed Bill", "next_state": "Approved", "allowed": "Sales User", "condition": FIXED},
				],
			}
		)

	def actions(self, order):
		return [
			transition.action
			for transition in self.workflow().transitions
			if is_transition_condition_satisfied(transition, order)
		]

	def test_a_fixed_order_skips_approval(self):
		self.assertEqual(self.actions(self.first_order()), ["Submit Fixed Bill"])

	def test_every_other_order_is_sent_for_approval(self):
		self.assertEqual(self.actions(self.manual_order()), ["Send for Approval"])


class TestMeterReadingsTable(FixedOrderCase):
	def setUp(self):
		super().setUp()
		factories.ensure_item(METERED_ITEM)
		self.serial = frappe.db.get_value("Serial No", {}, "name")

	def reading(self, meter_numbers):
		reading = frappe.get_doc(
			{
				"doctype": "Meter Reading",
				"name": frappe.generate_hash(length=10),
				"customer": self.customer,
				"company": self.company,
				"date": nowdate(),
				"price_list": PRICE_LIST,
				"currency": frappe.get_cached_value("Company", self.company, "default_currency"),
				"docstatus": 1,
			}
		)
		reading.db_insert()
		for index, meter_number in enumerate(meter_numbers):
			line = reading.append(
				"items",
				{
					"item_code": METERED_ITEM,
					"meter_number": meter_number,
					"current_reading": 10 * (index + 1),
					"previous_reading": 0,
					"consumption": 10 * (index + 1),
					"qty": 1,
				},
			)
			line.db_insert()
		for line in reading.items:
			reading.append("rates", {"item_code": METERED_ITEM, "qty": line.consumption, "rate": 2, "amount": 2 * line.consumption, "meter_reading_item": line.name})
		return reading

	def order_for(self, reading):
		order = frappe.new_doc("Sales Order")
		order.append("items", {"item_code": METERED_ITEM, "qty": 1, "rate": 1, "meter_reading": reading.name})
		return order

	def rows(self, order):
		return [(row.meter_reading_item, row.meter_number, row.consumption) for row in order.meter_readings]

	def test_lines_without_a_meter_number_keep_their_rows(self):
		reading = self.reading([None, None])
		order = self.order_for(reading)

		sync_meter_readings(order)

		self.assertEqual(self.rows(order), [(line.name, None, line.consumption) for line in reading.items])

	def test_two_lines_on_one_meter_keep_two_rows(self):
		reading = self.reading([self.serial, self.serial])
		order = self.order_for(reading)

		sync_meter_readings(order)

		self.assertEqual(len(order.meter_readings), 2)
		self.assertEqual({row.meter_number for row in order.meter_readings}, {self.serial})

	def test_rows_it_did_not_build_are_kept_and_its_own_stale_rows_removed(self):
		reading = self.reading([None])
		order = self.order_for(reading)
		order.append("meter_readings", {"item_code": EXTRA_ITEM, "consumption": 5})
		order.append("meter_readings", {"item_code": METERED_ITEM, "meter_reading": reading.name, "meter_reading_item": "gone"})

		sync_meter_readings(order)
		sync_meter_readings(order)

		self.assertEqual(
			[(row.item_code, row.meter_reading_item) for row in order.meter_readings],
			[(EXTRA_ITEM, None), (METERED_ITEM, reading.items[0].name)],
		)

	def test_a_row_added_without_its_line_is_adopted_not_doubled(self):
		reading = self.reading([None])
		order = self.order_for(reading)
		order.append("meter_readings", {"item_code": METERED_ITEM, "meter_reading": reading.name})

		sync_meter_readings(order)

		self.assertEqual(self.rows(order), [(reading.items[0].name, None, reading.items[0].consumption)])

	def test_the_order_from_a_reading_without_meter_numbers_has_its_rows_and_no_source(self):
		reading = self.reading([None, None])

		order = create_sales_order(reading)

		self.assertEqual(len(order.meter_readings), 2)
		self.assertFalse(order.billing_source)
