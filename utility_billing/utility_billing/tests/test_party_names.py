"""Tests for the party names shown on the app's documents.

A Customer request shows Customer Name, a Lead request Lead Name. The
request's Utility Bill Structure is read only and still fills an empty Items
table. Issue, Bill Structure Assignment and Meter Reading fetch the customer's
name, and Issue the lead's.
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from utility_billing.utility_billing.tests import factories

STRUCTURE_ITEM = "_Test Party Names Item"


class PartyNamesCase(FrappeTestCase):
    def setUp(self):
        self.company = frappe.db.get_value("Company", {}, "name")
        self.customer = frappe.get_doc(
            {
                "doctype": "Customer",
                "customer_name": "_Test Party Names Customer",
                "customer_type": "Individual",
                **factories.party_details(),
            }
        ).insert(ignore_permissions=True)
        self.lead = frappe.get_doc(
            {"doctype": "Lead", "first_name": "_Test Party Names Lead", **factories.party_details()}
        ).insert(ignore_permissions=True)

    def tearDown(self):
        frappe.db.rollback()

    def request(self, party_type, party, **values):
        request = frappe.new_doc("Utility Service Request")
        request.update(
            {
                "service_request_from": party_type,
                "party_name": party,
                "request_type": "New Connection",
                "company": self.company,
                "date": "2026-12-01",
                **values,
            }
        )
        request.flags.ignore_mandatory = True
        request.flags.ignore_links = True
        return request.insert(ignore_permissions=True)

    def structure(self):
        factories.ensure_item(STRUCTURE_ITEM)
        fiscal_year = frappe.db.get_value(
            "Fiscal Year", {"year_start_date": ("<=", "2026-12-01"), "year_end_date": (">=", "2026-12-01")}
        )
        return frappe.get_doc(
            {
                "doctype": "Utility Bill Structure",
                "name": "_Test Party Names Structure",
                "fiscal_year": fiscal_year,
                "company": self.company,
                "items": [{"item": STRUCTURE_ITEM, "amount": 250}],
            }
        ).insert(ignore_permissions=True)

    def fetched(self, doctype, **values):
        """Return a new document with its links checked, which fetches as a save does."""
        doc = frappe.new_doc(doctype)
        doc.update(values)
        doc.get_invalid_links()
        return doc


class TestRequestNames(PartyNamesCase):
    def test_a_customer_request_shows_the_customer_name(self):
        request = self.request("Customer", self.customer.name)

        self.assertEqual((request.customer_name, request.lead_name), ("_Test Party Names Customer", None))

    def test_a_lead_request_shows_the_lead_name(self):
        request = self.request("Lead", self.lead.name)

        self.assertEqual(request.lead_name, "_Test Party Names Lead")
        self.assertFalse(request.customer_name)

    def test_changing_to_a_customer_clears_the_lead_name(self):
        request = self.request("Lead", self.lead.name)
        request.update({"service_request_from": "Customer", "party_name": self.customer.name})

        request.save(ignore_permissions=True)

        self.assertEqual((request.customer_name, request.lead_name), ("_Test Party Names Customer", None))

    def test_each_name_shows_only_for_its_party_type(self):
        meta = frappe.get_meta("Utility Service Request")

        self.assertEqual(meta.get_field("customer_name").depends_on, "eval:doc.service_request_from=='Customer'")
        self.assertEqual(meta.get_field("lead_name").depends_on, "eval:doc.service_request_from=='Lead'")
        self.assertTrue(meta.get_field("lead_name").read_only)


class TestReadOnlyStructure(PartyNamesCase):
    def test_the_structure_is_read_only_and_still_fills_the_items(self):
        self.assertTrue(frappe.get_meta("Utility Service Request").get_field("utility_bill_structure").read_only)
        structure = self.structure()

        request = self.request("Customer", self.customer.name, utility_bill_structure=structure.name)
        self.assertEqual([(row.item_code, row.rate) for row in request.items], [(STRUCTURE_ITEM, 250)])

        # An old request whose Items were emptied is filled again on save
        request.set("items", [])
        request.save(ignore_permissions=True)
        self.assertEqual([row.item_code for row in request.items], [STRUCTURE_ITEM])


class TestNamesElsewhere(PartyNamesCase):
    def test_issue_fetches_the_customer_and_lead_names(self):
        issue = self.fetched("Issue", subject="_Test", customer=self.customer.name, lead=self.lead.name)

        self.assertEqual((issue.customer_name, issue.lead_name), ("_Test Party Names Customer", "_Test Party Names Lead"))
        self.assertTrue(frappe.get_meta("Issue").get_field("lead_name").read_only)

    def test_assignment_and_reading_fetch_the_customer_name(self):
        for doctype in ("Utility Bill Structure Assignment", "Meter Reading"):
            with self.subTest(doctype=doctype):
                doc = self.fetched(doctype, customer=self.customer.name)
                self.assertEqual(doc.customer_name, "_Test Party Names Customer")
                self.assertTrue(frappe.get_meta(doctype).get_field("customer_name").read_only)

    def test_contract_already_fills_its_party_name(self):
        contract = frappe.new_doc("Contract")
        contract.update({"party_type": "Customer", "party_name": self.customer.name})

        contract.set_missing_values()

        self.assertEqual(contract.party_full_name, "_Test Party Names Customer")
