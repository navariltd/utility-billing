"""Tests for Bulk Bill Structure Assignment.

Each ticked customer gets a submitted, customer level assignment through the
normal insert and submit. A customer whose assignment would be replaced or
would overlap is skipped, and no existing assignment ever changes. Every test
rolls back.
"""

from unittest import TestCase
from unittest.mock import patch

import frappe

from utility_billing.utility_billing.doctype.bulk_bill_structure_assignment import (
	bulk_bill_structure_assignment as bulk,
)
from utility_billing.utility_billing.doctype.utility_bill_structure_assignment import (
	utility_bill_structure_assignment as assignment_module,
)
from utility_billing.utility_billing.tests import factories

TOOL = "Bulk Bill Structure Assignment"
ASSIGNMENT = "Utility Bill Structure Assignment"
ITEM = "_Test Bulk Assign Item"
TERRITORY = "_Test Bulk Assign Territory"
OVERLAP_MESSAGE = "An assignment already covers this customer and property during this period."
START = "2031-03-01"


class BulkAssignmentCase(TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.company = frappe.db.get_value("Company", {}, "name")
		factories.ensure_item(ITEM)
		factories.ensure_territory(TERRITORY)
		self.structure = self.make_structure("_Test Bulk Structure", self.company)
		self.customers = [self.make_customer(f"_Test Bulk Assign Customer {n}") for n in (1, 2, 3)]
		frappe.local.message_log = []
		self.logged_before = set(self.assignment_error_logs())

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		# Error Log is not transactional, so the rollback leaves its rows
		new_logs = set(self.assignment_error_logs()) - self.logged_before
		if new_logs:
			frappe.db.delete("Error Log", {"name": ("in", list(new_logs))})

	@staticmethod
	def assignment_error_logs():
		return frappe.get_all("Error Log", filters={"reference_doctype": ASSIGNMENT}, pluck="name")

	def make_structure(self, name, company):
		structure = frappe.get_doc(
			{
				"doctype": "Utility Bill Structure",
				"name": name,
				"company": company,
				"fiscal_year": frappe.db.get_value("Fiscal Year", {}, "name"),
				"start_date": "2031-01-01",
				"end_date": "2031-12-31",
				"items": [{"item": ITEM, "amount": 100}],
			}
		).insert(ignore_permissions=True)
		structure.submit()
		return structure.name

	def make_customer(self, name):
		customer = frappe.new_doc("Customer")
		customer.update(
			{"customer_name": name, "customer_type": "Individual", **factories.party_details(), "territory": TERRITORY}
		)
		customer.insert(ignore_permissions=True, set_name=name)
		return customer.name

	def make_assignment(self, customer, start_date, end_date=None, company=None, structure=None):
		assignment = frappe.get_doc(
			{
				"doctype": ASSIGNMENT,
				"customer": customer,
				"company": company or self.company,
				"utility_bill_structure": structure or self.structure,
				"start_date": start_date,
				"end_date": end_date,
			}
		).insert(ignore_permissions=True)
		assignment.submit()
		return assignment

	def tool(self, **values):
		tool = frappe.get_doc(TOOL)
		tool.update(
			{
				"utility_bill_structure": self.structure,
				"start_date": START,
				"end_date": None,
				"territory": TERRITORY,
				"customer_group": None,
				"customer_type": None,
				**values,
			}
		)
		return tool

	def assignments_of(self, customer):
		return frappe.get_all(
			ASSIGNMENT,
			filters={"customer": customer},
			fields=["name", "docstatus", "start_date", "end_date", "property", "previous_assignment"],
			order_by="start_date asc",
		)

	def error_logs(self):
		return frappe.db.count("Error Log")


class TestCreate(BulkAssignmentCase):
	def test_creates_and_submits_a_customer_level_assignment(self):
		result = self.tool(end_date="2031-12-31").bulk_assign(self.customers[:2])

		self.assertEqual((len(result["created"]), result["skipped"], result["failed"]), (2, [], []))
		for row in result["created"]:
			doc = frappe.get_doc(ASSIGNMENT, row["assignment"])
			self.assertEqual(
				(doc.docstatus, doc.customer, doc.company, doc.utility_bill_structure, str(doc.start_date), str(doc.end_date)),
				(1, row["customer"], self.company, self.structure, START, "2031-12-31"),
			)
			self.assertFalse(doc.property)
			self.assertFalse(doc.previous_assignment)

	def test_a_customer_whose_assignment_ended_before_the_start_date_is_assigned(self):
		customer = self.customers[0]
		ended = self.make_assignment(customer, "2031-01-01", "2031-02-28")

		row = next(r for r in self.tool().get_customers([])["customers"] if r["customer"] == customer)
		self.assertEqual(row["assignments"], [])
		result = self.tool().bulk_assign([customer])

		self.assertEqual(len(result["created"]), 1)
		self.assertFalse(frappe.db.get_value(ASSIGNMENT, result["created"][0]["assignment"], "previous_assignment"))
		self.assertEqual(str(frappe.db.get_value(ASSIGNMENT, ended.name, "end_date")), "2031-02-28")

	def test_a_structure_from_another_company(self):
		other_company = frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": "_Test Bulk Other Company",
				"abbr": "_TBOC",
				"default_currency": frappe.db.get_value("Company", self.company, "default_currency"),
				"country": frappe.db.get_value("Company", self.company, "country"),
				"chart_of_accounts": frappe.db.get_value("Company", self.company, "chart_of_accounts"),
				"create_chart_of_accounts_based_on": "Standard Template",
			}
		).insert(ignore_permissions=True)
		other_structure = self.make_structure("_Test Bulk Other Structure", other_company.name)
		customer = self.customers[0]
		current = self.make_assignment(customer, "2031-01-01")

		tool = self.tool(utility_bill_structure=other_structure)
		row = next(r for r in tool.get_customers([])["customers"] if r["customer"] == customer)
		self.assertEqual(row["assignments"], [])
		result = tool.bulk_assign([customer])

		created = frappe.get_doc(ASSIGNMENT, result["created"][0]["assignment"])
		self.assertEqual((created.company, created.utility_bill_structure), (other_company.name, other_structure))
		self.assertIsNone(frappe.db.get_value(ASSIGNMENT, current.name, "end_date"))

	def test_failure_is_reported_and_logged(self):
		logs = self.error_logs()

		result = self.tool().bulk_assign(["_Test Bulk Missing Customer"])

		self.assertEqual((result["created"], result["skipped"]), ([], []))
		self.assertEqual(result["failed"][0]["customer"], "_Test Bulk Missing Customer")
		self.assertEqual(self.error_logs(), logs + 1)
		self.assertEqual(frappe.local.message_log, [])

	def test_more_than_thirty_customers_run_in_the_background(self):
		names = [f"_Test Bulk Queued {n}" for n in range(31)]
		with patch.object(bulk.frappe, "enqueue") as enqueue:
			result = self.tool().bulk_assign(names)

		self.assertEqual(result, {"queued": True, "count": 31})
		self.assertEqual(enqueue.call_args.kwargs["customers"], names)
		self.assertTrue(enqueue.call_args.kwargs["notify"])


class TestSkip(BulkAssignmentCase):
	def test_the_replacement_case_is_skipped_and_nothing_is_closed(self):
		customer = self.customers[0]
		current = self.make_assignment(customer, "2031-01-01")
		logs = self.error_logs()

		result = self.tool().bulk_assign([customer])

		self.assertEqual((result["created"], result["failed"]), ([], []))
		self.assertEqual(result["skipped"][0]["customer"], customer)
		self.assertIn(current.name, result["skipped"][0]["reason"])
		self.assertIsNone(frappe.db.get_value(ASSIGNMENT, current.name, "end_date"))
		self.assertEqual([a.name for a in self.assignments_of(customer)], [current.name])
		self.assertEqual(self.error_logs(), logs)

	def test_a_later_assignment_is_skipped_with_validates_message(self):
		customer = self.customers[0]
		later = self.make_assignment(customer, "2031-06-01")
		logs = self.error_logs()

		row = next(r for r in self.tool().get_customers([])["customers"] if r["customer"] == customer)
		self.assertEqual([(a["name"], a["later"]) for a in row["assignments"]], [(later.name, True)])
		result = self.tool().bulk_assign([customer])

		self.assertEqual(result["skipped"], [{"customer": customer, "reason": OVERLAP_MESSAGE}])
		self.assertEqual([a.name for a in self.assignments_of(customer)], [later.name])
		self.assertEqual(self.error_logs(), logs)
		self.assertEqual(frappe.local.message_log, [])

	def test_no_existing_assignment_is_ever_replaced(self):
		cases = {
			"open ended earlier": ("2031-01-01", None),
			"ending after the start date": ("2031-01-01", "2031-04-30"),
			"same start date": (START, None),
			"later": ("2031-06-01", "2031-08-31"),
		}
		customers = [self.make_customer(f"_Test Bulk Replace {n}") for n in range(len(cases))]
		existing = {
			customer: self.make_assignment(customer, start, end)
			for customer, (start, end) in zip(customers, cases.values(), strict=True)
		}

		result = self.tool().bulk_assign(customers)

		self.assertEqual((result["created"], result["failed"]), ([], []))
		self.assertEqual(sorted(r["customer"] for r in result["skipped"]), sorted(customers))
		for (case, (_start, end)), customer in zip(cases.items(), customers, strict=True):
			with self.subTest(case=case):
				rows = self.assignments_of(customer)
				self.assertEqual([r.name for r in rows], [existing[customer].name])
				self.assertEqual(str(rows[0].end_date) if rows[0].end_date else None, end)
		self.assertFalse(frappe.db.exists(ASSIGNMENT, {"previous_assignment": ("in", [a.name for a in existing.values()])}))

	def test_the_current_assignment_column(self):
		covering, later = self.customers[0], self.customers[1]
		current = self.make_assignment(covering, "2031-01-01", "2031-04-30")
		upcoming = self.make_assignment(later, "2031-06-01")

		rows = {r["customer"]: r["assignments"] for r in self.tool().get_customers([])["customers"]}

		self.assertEqual(
			[(a["name"], a["utility_bill_structure"], a["later"]) for a in rows[covering]],
			[(current.name, self.structure, False)],
		)
		self.assertEqual([(a["name"], a["later"]) for a in rows[later]], [(upcoming.name, True)])
		self.assertEqual(rows[self.customers[2]], [])


class TestHeader(BulkAssignmentCase):
	def test_a_start_date_outside_the_structure_period_is_refused(self):
		for start, words in (("2030-12-31", "starts on"), ("2032-01-01", "ends on")):
			with self.subTest(start=start), self.assertRaises(frappe.ValidationError) as raised:
				self.tool(start_date=start).bulk_assign(self.customers[:1])
			self.assertIn(words, str(raised.exception))
		self.assertEqual(self.assignments_of(self.customers[0]), [])

	def test_a_user_without_the_role_is_refused(self):
		tool = self.tool()
		self.assertFalse({"Utility Manager", "System Manager"} & set(frappe.get_roles("Guest")))

		frappe.set_user("Guest")
		self.assertRaises(frappe.PermissionError, tool.bulk_assign, self.customers[:1])
		self.assertRaises(frappe.PermissionError, tool.get_customers, [])
		frappe.set_user("Administrator")

		self.assertEqual(self.assignments_of(self.customers[0]), [])

	def test_the_table_returns_at_most_the_row_limit(self):
		self.assertEqual(bulk.ROW_LIMIT, 500)
		with patch.object(bulk, "ROW_LIMIT", 2):
			data = self.tool().get_customers([])

		self.assertEqual((len(data["customers"]), data["total"]), (2, 3))

	def test_quick_and_advanced_filters(self):
		data = self.tool().get_customers([["name", "=", self.customers[1]]])
		self.assertEqual([r["customer"] for r in data["customers"]], [self.customers[1]])

		frappe.db.set_value("Customer", self.customers[2], "disabled", 1)
		data = self.tool().get_customers([])
		self.assertEqual(sorted(r["customer"] for r in data["customers"]), sorted(self.customers[:2]))

		self.assertRaises(frappe.ValidationError, self.tool().get_customers, [["no_such_field", "=", 1]])


class TestSharedOverlap(BulkAssignmentCase):
	def test_validate_and_the_tool_use_the_same_function(self):
		self.assertIs(bulk.overlapping_assignments, assignment_module.overlapping_assignments)
		real = assignment_module.overlapping_assignments

		with patch.object(assignment_module, "overlapping_assignments", wraps=real) as in_validate:
			self.make_assignment(self.customers[0], "2031-01-01", "2031-01-31")
		self.assertTrue(in_validate.called)

		with patch.object(bulk, "overlapping_assignments", wraps=real) as in_tool:
			self.tool().bulk_assign([self.customers[1]])
		in_tool.assert_called_once_with(self.customers[1], self.company, None, START, None)

	def test_blank_property_matches_only_blank(self):
		customer = self.customers[0]
		self.make_assignment(customer, "2031-01-01")
		overlaps = assignment_module.overlapping_assignments

		self.assertEqual(len(overlaps(customer, self.company, None, START)), 1)
		self.assertEqual(len(overlaps(customer, self.company, "", START)), 1)
		self.assertEqual(overlaps(customer, self.company, "_Test Bulk Unit", START), [])
