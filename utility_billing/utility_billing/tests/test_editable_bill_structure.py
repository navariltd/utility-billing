"""Tests for the Utility Bill Structure on a Utility Service Request, editable by default.

The app leaves the field editable, also after submit. A site can lock it again
with Customize Form (Read Only). Saving a request fills its items from the
structure only when it has none, takes the structure's cost center and project
only where they are blank, and touches no Bill Structure Assignment.
"""

import json

import frappe
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.tests.utils import FrappeTestCase

from utility_billing.utility_billing.tests import factories

USR = "Utility Service Request"
FIELD = "utility_bill_structure"
ITEM = "_Test Editable Structure Item"
OTHER_ITEM = "_Test Editable Structure Other"
STRUCTURES = ("_Test Editable Structure A", "_Test Editable Structure B")


class TestFieldDefinition(FrappeTestCase):
	def test_the_app_leaves_it_editable_also_after_submit(self):
		path = frappe.get_app_path("utility_billing", "utility_billing", "doctype", "utility_service_request", "utility_service_request.json")
		with open(path) as file:
			field = next(df for df in json.load(file)["fields"] if df["fieldname"] == FIELD)

		self.assertFalse(field.get("read_only"))
		self.assertEqual(field.get("allow_on_submit"), 1)

	def test_customize_form_decides_on_a_site(self):
		frappe.db.savepoint("editable_structure")
		try:
			for value in (1, 0):
				with self.subTest(read_only=value):
					make_property_setter(USR, FIELD, "read_only", value, "Check", validate_fields_for_doctype=False)
					frappe.clear_cache(doctype=USR)

					self.assertEqual(frappe.get_meta(USR).get_field(FIELD).read_only, value)
		finally:
			frappe.db.rollback(save_point="editable_structure")
			frappe.clear_cache(doctype=USR)


class TestEditing(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.company = frappe.db.get_value("Company", {}, "name")
		for item_code in (ITEM, OTHER_ITEM):
			factories.ensure_item(item_code)
		self.customer = factories.ensure_customer("_Test Editable Structure Customer")
		fiscal_year = frappe.db.get_value(
			"Fiscal Year", {"year_start_date": ("<=", "2026-12-02"), "year_end_date": (">=", "2026-12-02")}
		)
		for name in STRUCTURES:
			frappe.get_doc(
				{
					"doctype": "Utility Bill Structure",
					"fiscal_year": fiscal_year,
					"company": self.company,
					"items": [{"item": ITEM, "amount": 100}],
				}
			).insert(ignore_permissions=True, set_name=name)

		self.cost_centers = frappe.get_all(
			"Cost Center", filters={"company": self.company, "is_group": 0}, pluck="name", limit=2
		)

	def tearDown(self):
		frappe.db.rollback()

	def structure_cost_center(self, name, cost_center):
		frappe.db.set_value("Utility Bill Structure", name, "cost_center", cost_center)

	def request(self, *item_codes, **values):
		request = frappe.new_doc(USR)
		request.update(
			{
				"service_request_from": "Customer",
				"party_name": self.customer,
				"company": self.company,
				"date": "2026-12-02",
				"items": [{"item_code": item_code, "qty": 1} for item_code in item_codes],
				**values,
			}
		)
		request.flags.ignore_mandatory = True
		request.flags.ignore_links = True
		return request.insert(ignore_permissions=True)

	def items(self, request):
		return [row.item_code for row in request.items]

	def test_setting_it_on_a_draft_without_items_fills_them(self):
		request = self.request()

		request.utility_bill_structure = STRUCTURES[0]
		request.save(ignore_permissions=True)

		self.assertEqual(self.items(request), [ITEM])

	def test_changing_it_on_a_draft_keeps_the_items(self):
		request = self.request(OTHER_ITEM, utility_bill_structure=STRUCTURES[0])

		request.utility_bill_structure = STRUCTURES[1]
		request.save(ignore_permissions=True)

		self.assertEqual(self.items(request), [OTHER_ITEM])

	def test_it_can_be_set_and_cleared_on_a_submitted_request(self):
		request = self.request(OTHER_ITEM)
		request.db_set("docstatus", 1)
		assignments = frappe.db.count("Utility Bill Structure Assignment")

		for value in (STRUCTURES[0], STRUCTURES[1], None):
			with self.subTest(structure=value):
				request.reload()
				request.utility_bill_structure = value
				request.save(ignore_permissions=True)

				self.assertEqual(frappe.db.get_value(USR, request.name, FIELD), value)
				self.assertEqual(self.items(request), [OTHER_ITEM])

		self.assertEqual(frappe.db.count("Utility Bill Structure Assignment"), assignments)

	def test_a_blank_cost_center_is_taken_from_the_structure(self):
		self.structure_cost_center(STRUCTURES[0], self.cost_centers[0])
		request = self.request()

		request.utility_bill_structure = STRUCTURES[0]
		request.save(ignore_permissions=True)

		self.assertEqual(request.cost_center, self.cost_centers[0])

	def test_a_cost_center_already_set_is_kept(self):
		self.structure_cost_center(STRUCTURES[0], self.cost_centers[0])
		request = self.request(cost_center=self.cost_centers[1])

		request.utility_bill_structure = STRUCTURES[0]
		request.save(ignore_permissions=True)

		self.assertEqual((request.cost_center, self.items(request)), (self.cost_centers[1], [ITEM]))

	def test_a_structure_without_a_cost_center_leaves_the_request_one(self):
		self.structure_cost_center(STRUCTURES[0], None)
		request = self.request(cost_center=self.cost_centers[1])

		request.utility_bill_structure = STRUCTURES[0]
		request.save(ignore_permissions=True)

		self.assertEqual(request.cost_center, self.cost_centers[1])

	def test_a_request_with_items_keeps_its_cost_center_too(self):
		self.structure_cost_center(STRUCTURES[0], self.cost_centers[0])
		request = self.request(OTHER_ITEM)

		request.utility_bill_structure = STRUCTURES[0]
		request.save(ignore_permissions=True)

		self.assertEqual((request.cost_center, self.items(request)), (None, [OTHER_ITEM]))
