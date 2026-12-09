"""Tests for a request whose Contracts are all cancelled, in the overlapping lease check.

Records are written with ``db_insert`` so no hook runs, and rolled back after
each test.
"""

import unittest

import frappe

from utility_billing.utility_billing.overrides.server import contract as contract_hooks
from utility_billing.utility_billing.utils.lease_overlap import (
	get_submitted_leases,
	validate_no_overlapping_leases,
)

PROPERTY = "_Test Lease Cancel House"
OLD_REQUEST = "_Test Lease Cancel Old Request"
NEW_REQUEST = "_Test Lease Cancel New Request"


def new_request():
	return frappe._dict(
		name=NEW_REQUEST,
		start_date="2026-08-01",
		end_date="2028-08-01",
		requested_properties=[
			frappe._dict(
				idx=1,
				utility_property=PROPERTY,
				start_date="2026-08-01",
				end_date="2028-08-01",
				is_active=1,
			)
		],
	)


class TestCancelledContractReleasesRequest(unittest.TestCase):
	"""A request holds its property unless every one of its Contracts is cancelled."""

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.get_doc(
			{
				"doctype": "Utility Property",
				"name": PROPERTY,
				"property_name": PROPERTY,
				"is_group": 0,
				"status": "Available",
			}
		).db_insert()

		request = frappe.get_doc(
			{
				"doctype": "Utility Service Request",
				"name": OLD_REQUEST,
				"customer": "_Test Lease Cancel Customer",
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
		row.parent = OLD_REQUEST
		row.db_insert()

	def tearDown(self):
		frappe.db.rollback()

	def contract(self, docstatus, suffix):
		contract = frappe.get_doc(
			{
				"doctype": "Contract",
				"name": f"_Test Lease Cancel Contract {suffix}",
				"party_type": "Customer",
				"party_name": "_Test Lease Cancel Customer",
				"utility_service_request": OLD_REQUEST,
				"start_date": "2026-03-01",
				"end_date": "2031-03-01",
				"docstatus": docstatus,
			}
		)
		contract.db_insert()
		return contract

	def assert_blocked(self):
		self.assertEqual([lease.service_request for lease in get_submitted_leases(PROPERTY)], [OLD_REQUEST])
		with self.assertRaises(frappe.ValidationError) as raised:
			validate_no_overlapping_leases(new_request())
		self.assertIn("cannot be leased twice", str(raised.exception))

	def test_only_a_cancelled_contract_lets_a_new_request_through(self):
		self.contract(2, "A")

		self.assertEqual(get_submitted_leases(PROPERTY), [])
		validate_no_overlapping_leases(new_request())

	def test_several_cancelled_contracts_let_a_new_request_through(self):
		self.contract(2, "A")
		self.contract(2, "B")

		validate_no_overlapping_leases(new_request())

	def test_no_contract_still_blocks(self):
		self.assert_blocked()

	def test_cancelled_and_draft_contract_still_blocks(self):
		self.contract(2, "A")
		self.contract(0, "B")

		self.assert_blocked()

	def test_cancelled_and_submitted_contract_still_blocks(self):
		self.contract(2, "A")
		self.contract(1, "B")

		self.assert_blocked()

	def test_cancelled_contract_of_another_request_does_not_release_this_one(self):
		other = self.contract(2, "A")
		frappe.db.set_value("Contract", other.name, "utility_service_request", "_Test Lease Cancel Other")

		self.assert_blocked()

	def test_occupied_property_passes_the_overlap_check_but_not_contract_submit(self):
		self.contract(2, "A")
		frappe.db.set_value("Utility Property", PROPERTY, "status", "Occupied")

		validate_no_overlapping_leases(new_request())

		contract = frappe._dict(properties=[frappe._dict(utility_property=PROPERTY, is_active=1)])
		with self.assertRaises(frappe.ValidationError) as raised:
			contract_hooks.before_submit(contract, "before_submit")
		self.assertIn("is not available", str(raised.exception))
		self.assertIn("Occupied", str(raised.exception))
