"""Tests for a request whose Contracts are all cancelled, in portal availability and the lease status.

Such a request holds no property, so the portal can book it again, and its
lease status is Expired rather than Reserved. A request without a Contract, or
with a draft or submitted one, reads as before.

Every test runs in a savepoint rolled back afterwards.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_months, getdate, today

from utility_billing.api.portal.booking_core import assert_bookable, get_property_doc
from utility_billing.api.portal.booking_payload import serialise_doc
from utility_billing.utility_billing.tests import lease_fixtures as fx
from utility_billing.utility_billing.utils import availability, lease_status

P1 = "_Test Cancelled Reader P1"
START = getdate(add_months(today(), -2)).replace(day=1)
END = getdate(add_months(START, 12))
CANCEL_AUTO_REPEATS = "utility_billing.utility_billing.overrides.server.contract.cancel_auto_repeats_for_property"


class CancelledReaderCase(fx.SavepointMixin, FrappeTestCase):
	def setUp(self):
		super().setUp()
		fx.use_approach("Item Price")
		fx.lease_property(P1)
		self.request = fx.make_request([(P1, START, END)], START, END)

	def cancel_contract(self):
		contract = fx.make_contract(self.request.name)
		with patch(CANCEL_AUTO_REPEATS):
			contract.cancel()

	def held(self):
		return P1 in availability.get_held_properties(None, [P1])

	def status(self):
		return lease_status.decorate_service_requests([{"name": self.request.name, "docstatus": 1}])[0]["lease_status"]


class TestAvailability(CancelledReaderCase):
	def test_only_a_cancelled_contract_frees_the_property(self):
		self.cancel_contract()

		self.assertFalse(self.held())
		self.assertTrue(availability.is_property_available(P1))
		assert_bookable(get_property_doc(P1))

	def test_no_contract_still_holds_it(self):
		self.assertTrue(self.held())
		with self.assertRaisesRegex(frappe.ValidationError, "already reserved"):
			assert_bookable(get_property_doc(P1))

	def test_a_draft_contract_still_holds_it(self):
		self.cancel_contract()
		fx.make_contract(self.request.name, submit=False)

		self.assertTrue(self.held())
		self.assertFalse(availability.is_property_available(P1))

	def test_a_submitted_contract_still_holds_it(self):
		self.cancel_contract()
		fx.make_contract(self.request.name)

		self.assertTrue(self.held())


class TestLeaseStatus(CancelledReaderCase):
	def test_only_a_cancelled_contract_is_expired(self):
		self.cancel_contract()
		self.cancel_contract()

		self.assertEqual(self.status(), lease_status.EXPIRED)
		self.assertEqual(serialise_doc(frappe.get_doc("Utility Service Request", self.request.name))[0]["lease_status"], lease_status.EXPIRED)

	def test_no_contract_is_still_reserved(self):
		self.assertEqual(self.status(), lease_status.RESERVED)
		self.assertEqual(serialise_doc(frappe.get_doc("Utility Service Request", self.request.name))[0]["lease_status"], lease_status.RESERVED)

	def test_a_draft_contract_after_a_cancelled_one_is_a_contract_draft(self):
		self.cancel_contract()
		fx.make_contract(self.request.name, submit=False)

		self.assertEqual(self.status(), lease_status.CONTRACT_DRAFT)

	def test_a_submitted_contract_after_a_cancelled_one_is_active(self):
		self.cancel_contract()
		fx.make_contract(self.request.name)

		self.assertEqual(self.status(), lease_status.ACTIVE)

	def test_a_cancelled_contract_of_another_request_changes_nothing(self):
		self.cancel_contract()
		other = fx.make_request([(fx.lease_property("_Test Cancelled Reader P2"), START, END)], START, END)

		self.assertEqual(lease_status.get_cancelled_contract_requests([self.request.name, other.name]), {self.request.name})

	def test_the_derived_status_without_a_contract(self):
		self.assertEqual(lease_status.derive_lease_status(1), lease_status.RESERVED)
		self.assertEqual(lease_status.derive_lease_status(1, contracts_cancelled=True), lease_status.EXPIRED)
		self.assertEqual(lease_status.derive_lease_status(0, contracts_cancelled=True), lease_status.DRAFT)
