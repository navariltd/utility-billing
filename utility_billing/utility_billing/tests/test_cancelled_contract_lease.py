"""Tests for a request whose Contracts are all cancelled.

Such a request holds no property: it does not block an overlapping request, the
daily Item Price job does not bill it, and release_ended_leases does not count
its lease. A request without a Contract, or with a draft or submitted one,
behaves as before.

Every test runs in a savepoint rolled back afterwards.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, add_months, getdate, today

from utility_billing.utility_billing.tests import lease_fixtures as fx
from utility_billing.utility_billing.utils import auto_repeat
from utility_billing.utility_billing.utils.lease_overlap import (
	cancelled_contract_requests,
	get_submitted_leases,
	validate_no_overlapping_leases,
)
from utility_billing.utility_billing.utils.property_status import release_ended_leases

P1 = "_Test Cancelled Contract P1"
START = getdate(add_months(today(), -2)).replace(day=1)
END = getdate(add_months(START, 12))
CANCEL_AUTO_REPEATS = "utility_billing.utility_billing.overrides.server.contract.cancel_auto_repeats_for_property"


class CancelledContractCase(fx.SavepointMixin, FrappeTestCase):
	def setUp(self):
		super().setUp()
		fx.use_approach("Item Price")
		fx.lease_property(P1)
		self.errors = set(frappe.get_all("Error Log", pluck="name"))

	def tearDown(self):
		super().tearDown()
		for name in set(frappe.get_all("Error Log", pluck="name")) - self.errors:
			frappe.db.delete("Error Log", {"name": name})

	def lease(self, start=START, end=END, billing=False):
		return fx.make_request([(P1, start, end)], start, end, billing=billing)

	def cancelled_contract(self, request):
		contract = fx.make_contract(request.name)
		with patch(CANCEL_AUTO_REPEATS):
			contract.cancel()

		return contract


class TestOverlappingLeases(CancelledContractCase):
	def new_request(self):
		return fx.make_request([(P1, START, END)], START, END, submit=False)

	def assert_blocked(self, request):
		self.assertEqual([lease.service_request for lease in get_submitted_leases(P1)], [request.name])
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be leased twice"):
			validate_no_overlapping_leases(self.new_request())

	def test_only_a_cancelled_contract_lets_a_new_request_through(self):
		request = self.lease()
		self.cancelled_contract(request)

		self.assertEqual(get_submitted_leases(P1), [])
		self.assertEqual(fx.make_request([(P1, START, END)], START, END).docstatus, 1)

	def test_several_cancelled_contracts_let_a_new_request_through(self):
		request = self.lease()
		self.cancelled_contract(request)
		self.cancelled_contract(request)

		validate_no_overlapping_leases(self.new_request())

	def test_no_contract_still_blocks(self):
		self.assert_blocked(self.lease())

	def test_a_draft_contract_still_blocks(self):
		request = self.lease()
		self.cancelled_contract(request)
		fx.make_contract(request.name, submit=False)

		self.assert_blocked(request)

	def test_a_submitted_contract_still_blocks(self):
		request = self.lease()
		self.cancelled_contract(request)
		fx.make_contract(request.name)

		self.assert_blocked(request)

	def test_a_cancelled_contract_of_another_request_does_not_free_this_one(self):
		request = self.lease()
		other = self.cancelled_contract(request)
		frappe.db.set_value("Contract", other.name, "utility_service_request", "_Test Cancelled Contract Other")

		self.assertNotIn(request.name, cancelled_contract_requests().run(pluck=True))
		self.assert_blocked(request)

	def test_an_occupied_property_passes_the_overlap_check_but_not_contract_submit(self):
		self.cancelled_contract(self.lease())
		frappe.db.set_value("Utility Property", P1, "status", "Occupied")

		request = fx.make_request([(P1, START, END)], START, END)

		with self.assertRaisesRegex(frappe.ValidationError, "is not available. Current status: Occupied"):
			fx.make_contract(request.name)


class TestDailyBilling(CancelledContractCase):
	def drafts(self, request):
		day = add_months(START, 1)
		with patch.object(auto_repeat, "today", return_value=day):
			auto_repeat.create_item_price_sales_invoices()

		return frappe.get_all(
			"Sales Invoice",
			filters={"remarks": ("like", f"%AUTO-BILLING:{request.name}:%"), "posting_date": day},
			pluck="name",
		)

	def test_a_request_whose_contracts_are_all_cancelled_is_not_billed(self):
		request = self.lease(billing=True)
		self.cancelled_contract(request)
		self.cancelled_contract(request)

		self.assertEqual(self.drafts(request), [])

	def test_a_request_without_a_contract_is_billed(self):
		self.assertEqual(len(self.drafts(self.lease(billing=True))), 1)

	def test_a_request_with_a_draft_contract_is_billed(self):
		request = self.lease(billing=True)
		self.cancelled_contract(request)
		fx.make_contract(request.name, submit=False)

		self.assertEqual(len(self.drafts(request)), 1)

	def test_a_request_with_a_submitted_contract_is_billed(self):
		request = self.lease(billing=True)
		self.cancelled_contract(request)
		fx.make_contract(request.name)

		self.assertEqual(len(self.drafts(request)), 1)


class TestReleaseEndedLeases(CancelledContractCase):
	"""P1 is held, its earlier lease has ended and a later one runs on."""

	def setUp(self):
		super().setUp()
		ended_start = getdate(add_months(START, -12))
		self.lease(ended_start, add_days(START, -1))
		self.current = self.lease()

	def hold(self):
		frappe.db.set_value("Utility Property", P1, "status", "Occupied")

	def test_a_lease_whose_contracts_are_all_cancelled_does_not_keep_the_property(self):
		self.cancelled_contract(self.current)
		self.hold()

		self.assertIn(P1, release_ended_leases())
		self.assertEqual(fx.property_status(P1), "Available")

	def test_a_lease_without_a_contract_still_keeps_the_property(self):
		self.hold()

		self.assertNotIn(P1, release_ended_leases())
		self.assertEqual(fx.property_status(P1), "Occupied")

	def test_a_lease_with_a_submitted_contract_still_keeps_the_property(self):
		self.cancelled_contract(self.current)
		fx.make_contract(self.current.name)
		self.hold()

		self.assertNotIn(P1, release_ended_leases())
		self.assertEqual(fx.property_status(P1), "Occupied")
