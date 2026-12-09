"""Tests for Bulk Bill Structure Assignment.

Each ticked customer gets a submitted, customer level assignment through the
normal insert and submit. Create new assignments never changes an existing one.
Replace current assignments replaces only an earlier, open ended assignment,
which submit ends the day before. Any other overlap is refused. Every test
rolls back.
"""

from unittest import TestCase
from unittest.mock import patch

import frappe
from frappe.utils import formatdate

from utility_billing.utility_billing.doctype.bulk_bill_structure_assignment import (
	bulk_bill_structure_assignment as bulk,
)
from utility_billing.utility_billing.doctype.utility_bill_structure_assignment import (
	utility_bill_structure_assignment as assignment_module,
)
from utility_billing.utility_billing.tests import factories
from utility_billing.utility_billing.utils.structure_billing import assignment_for_date

TOOL = "Bulk Bill Structure Assignment"
ASSIGNMENT = "Utility Bill Structure Assignment"
ITEM = "_Test Bulk Assign Item"
TERRITORY = "_Test Bulk Assign Territory"
OVERLAP_MESSAGE = "An assignment already covers this customer and property during this period."
START = "2031-03-01"
DAY_BEFORE = "2031-02-28"
FIRST_OF_MONTH_MESSAGE = "For recurring fixed billing, change structures on the first day of a month."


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
				"assign_to": bulk.NEW,
				"customer": None,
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

	def listed(self, **values):
		data = self.tool(**values).get_customers([])
		return {row["customer"]: row["current"] for row in data["customers"]}, data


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
		ended = self.make_assignment(customer, "2031-01-01", DAY_BEFORE)

		listed, _data = self.listed()
		self.assertEqual(
			(listed[customer]["name"], str(listed[customer]["end_date"]), listed[customer]["replaced"]),
			(ended.name, DAY_BEFORE, False),
		)
		self.assertNotIn(customer, self.listed(assign_to=bulk.REPLACE)[0])
		result = self.tool().bulk_assign([customer])

		self.assertEqual(len(result["created"]), 1)
		self.assertFalse(frappe.db.get_value(ASSIGNMENT, result["created"][0]["assignment"], "previous_assignment"))
		self.assertEqual(str(frappe.db.get_value(ASSIGNMENT, ended.name, "end_date")), DAY_BEFORE)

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

		listed, _data = self.listed(utility_bill_structure=other_structure)
		self.assertIsNone(listed[customer])
		result = self.tool(utility_bill_structure=other_structure).bulk_assign([customer])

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
		self.assertIn("switch Assignment Mode to Replace current assignments", result["skipped"][0]["reason"])
		self.assertIn("handled on the Bill Structure Assignment form", result["skipped"][0]["reason"])
		self.assertNotIn("Change Bill Structure", result["skipped"][0]["reason"])
		self.assertIsNone(frappe.db.get_value(ASSIGNMENT, current.name, "end_date"))
		self.assertEqual([a.name for a in self.assignments_of(customer)], [current.name])
		self.assertEqual(self.error_logs(), logs)

	def test_a_later_assignment_is_skipped_with_validates_message(self):
		customer = self.customers[0]
		later = self.make_assignment(customer, "2031-06-01")
		logs = self.error_logs()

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

	def test_new_mode_hides_a_customer_with_an_overlapping_assignment(self):
		replaceable, blocked, free = self.customers
		self.make_assignment(replaceable, "2031-01-01")
		self.make_assignment(blocked, "2031-01-01", "2031-04-30")

		listed, data = self.listed()

		self.assertEqual(listed, {free: None})
		self.assertEqual((data["total"], data["hidden"], data["replaceable"]), (1, 1, 1))


class TestReplace(BulkAssignmentCase):
	def test_replace_mode_lists_only_the_replacement_case(self):
		current = self.make_assignment(self.customers[0], "2031-01-01")
		self.make_assignment(self.customers[1], "2031-06-01")
		self.make_assignment(self.customers[2], "2031-01-01", "2031-04-30")
		self.make_customer("_Test Bulk Assign Customer 4")

		listed, data = self.listed(assign_to=bulk.REPLACE)

		self.assertEqual(list(listed), [self.customers[0]])
		row = listed[self.customers[0]]
		self.assertEqual(
			(row["name"], row["utility_bill_structure"], str(row["end_date"]), row["replaced"]),
			(current.name, self.structure, DAY_BEFORE, True),
		)
		self.assertEqual((data["total"], data["hidden"]), (1, 2))

	def test_replace_mode_ends_the_old_assignment_the_day_before(self):
		customer = self.customers[0]
		old = self.make_assignment(customer, "2031-01-01")

		result = self.tool(assign_to=bulk.REPLACE).bulk_assign([customer])

		self.assertEqual((result["created"], result["skipped"], result["failed"]), ([], [], []))
		new_name = result["replaced"][0]["assignment"]
		self.assertEqual(result["replaced"], [{"customer": customer, "assignment": new_name, "replaced": old.name}])
		new = frappe.get_doc(ASSIGNMENT, new_name)
		self.assertEqual((new.docstatus, new.previous_assignment, str(new.start_date)), (1, old.name, START))
		self.assertEqual(str(frappe.db.get_value(ASSIGNMENT, old.name, "end_date")), DAY_BEFORE)
		self.assertEqual(assignment_for_date(customer, self.company, DAY_BEFORE)["name"], old.name)
		self.assertEqual(assignment_for_date(customer, self.company, START)["name"], new_name)

	def test_replace_mode_refuses_a_later_assignment_and_one_ending_in_the_future(self):
		later = self.make_assignment(self.customers[0], "2031-06-01")
		ending = self.make_assignment(self.customers[1], "2031-01-01", "2031-04-30")
		logs = self.error_logs()

		result = self.tool(assign_to=bulk.REPLACE).bulk_assign(self.customers[:2])

		self.assertEqual((result["created"], result["replaced"], result["failed"]), ([], [], []))
		self.assertEqual(
			result["skipped"],
			[{"customer": c, "reason": OVERLAP_MESSAGE} for c in self.customers[:2]],
		)
		self.assertIsNone(frappe.db.get_value(ASSIGNMENT, later.name, "end_date"))
		self.assertEqual(str(frappe.db.get_value(ASSIGNMENT, ending.name, "end_date")), "2031-04-30")
		self.assertEqual(self.error_logs(), logs)

	def test_replace_mode_skips_a_customer_with_nothing_to_replace(self):
		result = self.tool(assign_to=bulk.REPLACE).bulk_assign(self.customers[:1])

		self.assertEqual((result["created"], result["replaced"]), ([], []))
		self.assertIn("no current assignment to replace", result["skipped"][0]["reason"])
		self.assertEqual(self.assignments_of(self.customers[0]), [])

	def test_the_first_of_month_rule_is_reported_per_customer(self):
		scheduled, plain = self.customers[:2]
		scheduled_old = self.make_assignment(scheduled, "2031-01-01")
		plain_old = self.make_assignment(plain, "2031-01-01")
		schedule = frappe.get_doc(
			{
				"doctype": "Auto Repeat",
				"name": "_Test Bulk Schedule",
				"reference_doctype": "Sales Invoice",
				"reference_document": "_Test Bulk Invoice",
				"frequency": "Monthly",
				"start_date": "2031-01-01",
			}
		)
		schedule.db_insert()
		frappe.db.set_value(ASSIGNMENT, scheduled_old.name, "billing_auto_repeat", schedule.name)

		result = self.tool(assign_to=bulk.REPLACE, start_date="2031-03-15").bulk_assign([scheduled, plain])

		self.assertEqual(result["skipped"], [{"customer": scheduled, "reason": FIRST_OF_MONTH_MESSAGE}])
		self.assertEqual([r["replaced"] for r in result["replaced"]], [plain_old.name])
		self.assertIsNone(frappe.db.get_value(ASSIGNMENT, scheduled_old.name, "end_date"))
		self.assertEqual([a.name for a in self.assignments_of(scheduled)], [scheduled_old.name])
		self.assertEqual(str(frappe.db.get_value(ASSIGNMENT, plain_old.name, "end_date")), "2031-03-14")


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
		self.assertEqual(data["total"], 1)

		data = self.tool(customer=self.customers[2]).get_customers([])
		self.assertEqual(([r["customer"] for r in data["customers"]], data["total"]), ([self.customers[2]], 1))

		data = self.tool(territory=None, customer_type="Partnership").get_customers([["name", "in", self.customers]])
		self.assertEqual(data["customers"], [])

		frappe.db.set_value("Customer", self.customers[2], "disabled", 1)
		data = self.tool().get_customers([])
		self.assertEqual(sorted(r["customer"] for r in data["customers"]), sorted(self.customers[:2]))

		self.assertRaises(frappe.ValidationError, self.tool().get_customers, [["no_such_field", "=", 1]])


	def test_a_structure_without_a_company_loads_no_table(self):
		structure = self.make_structure("_Test Bulk No Company Structure", None)
		frappe.db.set_value("Utility Bill Structure", structure, "company", None)

		data = self.tool(utility_bill_structure=structure).get_customers([])

		self.assertEqual((data["customers"], data["message"]), ([], bulk.no_company_message()))
		with self.assertRaises(frappe.ValidationError) as raised:
			self.tool(utility_bill_structure=structure).bulk_assign(self.customers[:1])
		self.assertEqual(str(raised.exception), bulk.no_company_message())

	def test_the_confirmation_names_mode_structure_date_and_count(self):
		new = self.tool().confirmation_message(3)
		replace = self.tool(assign_to=bulk.REPLACE).confirmation_message(2)

		for message, mode, count in ((new, bulk.NEW, 3), (replace, bulk.REPLACE, 2)):
			with self.subTest(mode=mode):
				self.assertIn(mode, message)
				self.assertIn(self.structure, message)
				self.assertIn(formatdate(START), message)
				self.assertIn(f"for {count} customers", message)
		self.assertIn(f"will end on {formatdate(DAY_BEFORE)}", replace)
		self.assertNotIn("will end on", new)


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

		self.assertIs(bulk.period_overlaps, assignment_module.period_overlaps)
		with patch.object(bulk, "period_overlaps", wraps=assignment_module.period_overlaps) as in_table:
			self.tool().get_customers([])
		self.assertTrue(in_table.called)

	def test_blank_property_matches_only_blank(self):
		customer = self.customers[0]
		self.make_assignment(customer, "2031-01-01")
		overlaps = assignment_module.overlapping_assignments

		self.assertEqual(len(overlaps(customer, self.company, None, START)), 1)
		self.assertEqual(len(overlaps(customer, self.company, "", START)), 1)
		self.assertEqual(overlaps(customer, self.company, "_Test Bulk Unit", START), [])
