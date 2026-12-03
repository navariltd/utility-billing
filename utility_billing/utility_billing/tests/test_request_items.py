"""Tests for the items a Utility Service Request may hold, by its Utility Request Type.

An Issue Type that lists items limits the request's Items picker to them and
refuses a row added with another item on save. One that lists none leaves both
open. Property rows, Bill Structure items, rows saved earlier and rows of the
request being amended are kept.
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from utility_billing.utility_billing.tests import factories
from utility_billing.utility_billing.utils.request_items import request_item_query

REQUEST_TYPE = "_Test Request Items Type"
LISTED = "_Test Request Items Listed"
OTHER = "_Test Request Items Other"
STRUCTURE_ITEM = "_Test Request Items Structure"


class RequestItemsCase(FrappeTestCase):
    def setUp(self):
        self.company = frappe.db.get_value("Company", {}, "name")
        for item_code in (LISTED, OTHER, STRUCTURE_ITEM):
            factories.ensure_item(item_code)
            frappe.db.set_value("Item", item_code, "is_utility_item", 1)
        self.customer = factories.ensure_customer("_Test Request Items Customer")
        self.issue_type = frappe.get_doc({"doctype": "Issue Type", "name": REQUEST_TYPE}).insert(
            ignore_permissions=True, set_name=REQUEST_TYPE
        )

    def tearDown(self):
        frappe.db.rollback()

    def list_items(self, *item_codes):
        self.issue_type.reload()
        self.issue_type.set("utility_items", [{"item_code": item_code} for item_code in item_codes])
        self.issue_type.save(ignore_permissions=True)

    def request(self, *item_codes, **values):
        request = frappe.new_doc("Utility Service Request")
        request.update(
            {
                "service_request_from": "Customer",
                "party_name": self.customer,
                "request_type": REQUEST_TYPE,
                "company": self.company,
                "date": "2026-12-02",
                "items": [{"item_code": item_code, "qty": 1} for item_code in item_codes],
                **values,
            }
        )
        request.flags.ignore_mandatory = True
        request.flags.ignore_links = True
        return request.insert(ignore_permissions=True)

    def search(self, txt="_Test Request Items"):
        return [row[0] for row in request_item_query("Item", txt, "name", 0, 50, {"request_type": REQUEST_TYPE})]


class TestPicker(RequestItemsCase):
    def test_any_utility_item_when_the_type_lists_none(self):
        self.assertEqual(set(self.search()), {LISTED, OTHER, STRUCTURE_ITEM})

    def test_only_the_listed_items_when_the_type_lists_some(self):
        self.list_items(LISTED)

        self.assertEqual(self.search(), [LISTED])

    def test_items_that_are_not_utility_sales_items_are_left_out(self):
        self.list_items(LISTED, OTHER)
        frappe.db.set_value("Item", OTHER, "is_utility_item", 0)

        self.assertEqual(self.search(), [LISTED])


class TestSave(RequestItemsCase):
    def test_any_item_when_the_type_lists_none(self):
        self.assertEqual([row.item_code for row in self.request(OTHER).items], [OTHER])

    def test_a_listed_item_is_accepted_and_another_refused(self):
        self.list_items(LISTED)

        self.assertEqual([row.item_code for row in self.request(LISTED).items], [LISTED])
        with self.assertRaises(frappe.ValidationError) as raised:
            self.request(LISTED, OTHER)
        self.assertIn(OTHER, str(raised.exception))

    def test_fewer_items_than_the_list(self):
        self.list_items(LISTED, OTHER)

        self.assertEqual([row.item_code for row in self.request(LISTED).items], [LISTED])

    def test_a_property_row_is_kept(self):
        self.list_items(LISTED)
        unit = frappe.get_all("Utility Property", pluck="name", limit=1)[0]

        request = self.request(LISTED)
        request.append("items", {"item_code": OTHER, "qty": 1, "utility_property": unit})
        request.save(ignore_permissions=True)

        self.assertEqual([row.item_code for row in request.items], [LISTED, OTHER])

    def test_the_bill_structure_items_are_kept(self):
        self.list_items(LISTED)
        fiscal_year = frappe.db.get_value(
            "Fiscal Year", {"year_start_date": ("<=", "2026-12-02"), "year_end_date": (">=", "2026-12-02")}
        )
        structure = frappe.get_doc(
            {
                "doctype": "Utility Bill Structure",
                "fiscal_year": fiscal_year,
                "company": self.company,
                "items": [{"item": STRUCTURE_ITEM, "amount": 100}],
            }
        ).insert(ignore_permissions=True, set_name="_Test Request Items Structure")

        request = self.request(utility_bill_structure=structure.name)

        self.assertEqual([row.item_code for row in request.items], [STRUCTURE_ITEM])

    def test_an_existing_request_saves_and_only_added_rows_are_checked(self):
        request = self.request(OTHER)
        self.list_items(LISTED)

        request.remarks = "_Test edited"
        request.save(ignore_permissions=True)

        request.append("items", {"item_code": OTHER, "qty": 1})
        request.save(ignore_permissions=True)
        request.append("items", {"item_code": STRUCTURE_ITEM, "qty": 1})
        self.assertRaises(frappe.ValidationError, request.save, ignore_permissions=True)

    def test_an_amendment_keeps_the_rows_of_the_request_it_amends(self):
        original = self.request(OTHER)
        # Only the state an amendment needs: submitting and cancelling a request runs far more
        original.db_set("docstatus", 2)
        self.list_items(LISTED)

        amended = self.request(OTHER, amended_from=original.name)

        self.assertEqual([row.item_code for row in amended.items], [OTHER])
