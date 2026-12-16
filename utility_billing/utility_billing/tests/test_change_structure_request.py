"""Tests for the Utility Service Request on the assignment made by Change Bill Structure.

The replacement takes the request of the assignment it replaces. A request
that was cancelled or moved to another customer stops the change, because the
current assignment no longer saves. Every test rolls back.
"""

import frappe
from frappe.utils import add_days, add_months, get_first_day, getdate

from utility_billing.utility_billing.tests import factories
from utility_billing.utility_billing.tests.test_fixed_order_source import (
	STRUCTURE_ITEM,
	FixedOrderCase,
	fiscal_year,
)

PROPERTY = "_Test Change Structure Property"
OTHER_CUSTOMER = "_Test Change Structure Other Customer"


class TestChangeStructureRequest(FixedOrderCase):
	def setUp(self):
		super().setUp()
		structure = frappe.get_doc(
			{
				"doctype": "Utility Bill Structure",
				"fiscal_year": fiscal_year(self.date),
				"company": self.company,
				"metered_billing": 0,
				"items": [{"item": STRUCTURE_ITEM, "amount": 700}],
			}
		).insert(ignore_permissions=True, set_name="_Test Change Structure New")
		structure.submit()
		self.new_structure = structure.name
		self.effective = get_first_day(add_months(self.date, 1))

	def request(self, **values):
		request = frappe.new_doc("Utility Service Request")
		request.update(
			{"service_request_from": "Customer", "party_name": self.customer, "company": self.company, **values}
		)
		request.flags.ignore_mandatory = True
		request.flags.ignore_links = True
		return request.insert(ignore_permissions=True)

	def change(self, current):
		replacement = frappe.get_doc(current.doctype, current.change_structure(self.new_structure, self.effective))
		current.reload()
		self.assertEqual(replacement.docstatus, 1)
		self.assertEqual(replacement.previous_assignment, current.name)
		self.assertEqual(getdate(current.end_date), getdate(add_days(self.effective, -1)))
		return replacement

	def test_the_request_is_carried_over(self):
		request = self.request()
		current = self.assignment(utility_service_request=request.name)

		self.assertEqual(self.change(current).utility_service_request, request.name)

	def test_the_request_is_carried_over_with_the_property(self):
		factories.ensure_property(PROPERTY)
		request = self.request(utility_property=PROPERTY)
		current = self.assignment(property=PROPERTY, utility_service_request=request.name)

		replacement = self.change(current)

		self.assertEqual((replacement.property, replacement.utility_service_request), (PROPERTY, request.name))

	def test_none_without_one(self):
		self.assertFalse(self.change(self.assignment()).utility_service_request)

	def refused(self, current, error, message):
		with self.assertRaisesRegex(error, message):
			current.change_structure(self.new_structure, self.effective)
		self.assertFalse(frappe.db.exists(current.doctype, {"previous_assignment": current.name}))
		self.assertFalse(frappe.db.get_value(current.doctype, current.name, "end_date"))

	def test_a_cancelled_request_stops_the_change(self):
		request = self.request()
		current = self.assignment(utility_service_request=request.name)
		frappe.db.set_value("Utility Service Request", request.name, "docstatus", 2)

		self.refused(current, frappe.CancelledLinkError, "Cannot link cancelled document")

	def test_a_request_moved_to_another_customer_stops_the_change(self):
		request = self.request()
		current = self.assignment(utility_service_request=request.name)
		other = factories.ensure_customer(OTHER_CUSTOMER)
		frappe.db.set_value("Utility Service Request", request.name, "customer", other)

		self.refused(current, frappe.ValidationError, "does not belong to customer")

	def test_a_request_of_another_customer_is_still_refused_on_the_form(self):
		other = factories.ensure_customer(OTHER_CUSTOMER)
		request = self.request(party_name=other)

		with self.assertRaisesRegex(frappe.ValidationError, "does not belong to customer"):
			self.assignment(utility_service_request=request.name)
