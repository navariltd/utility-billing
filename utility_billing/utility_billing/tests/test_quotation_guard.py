"""Tests for the guard on a Quotation made from a Utility Service Request.

Its party and request link do not change once saved, and ERPNext's routes from
it are refused: Create > Sales Order and Get Items From > Quotation on an order
or invoice, and the lead conversion they run. Items, quantities, rates,
validity, terms, Lost and Cancel stay as ERPNext has them, and a quotation
without a request is not touched. Every test rolls back.
"""

import json

import frappe
from frappe.model.mapper import make_mapped_doc, map_docs
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, today

from utility_billing.utility_billing.tests import factories
from utility_billing.utility_billing.utils.request_quotation import make_quotation

ITEM = "_Test Quotation Guard Item"
ERPNEXT = "erpnext.selling.doctype.quotation.quotation"
REFUSED = "Create the Sales Order from Utility Service Request"


class QuotationGuardCase(FrappeTestCase):
    def setUp(self):
        self.company = frappe.db.get_value("Company", {}, "name")
        factories.ensure_item(ITEM)
        self.customer = factories.ensure_customer("_Test Quotation Guard Customer")
        self.other_customer = factories.ensure_customer("_Test Quotation Guard Other")
        self.request = self.make_request("Customer", self.customer)
        frappe.local.message_log = []

    def tearDown(self):
        frappe.db.rollback()

    def make_request(self, party_type, party):
        request = frappe.new_doc("Utility Service Request")
        request.update(
            {
                "service_request_from": party_type,
                "party_name": party,
                "company": self.company,
                "date": today(),
                "items": [{"item_code": ITEM, "qty": 2, "rate": 100}],
            }
        )
        request.flags.ignore_mandatory = True
        request.flags.ignore_links = True
        return request.insert(ignore_permissions=True)

    def quotation(self, request=None, submit=False):
        quotation = frappe.get_doc("Quotation", make_quotation((request or self.request).name))
        if submit:
            quotation.submit()
        return quotation

    def plain_quotation(self):
        return frappe.get_doc(
            {
                "doctype": "Quotation",
                "quotation_to": "Customer",
                "party_name": self.customer,
                "company": self.company,
                "items": [{"item_code": ITEM, "qty": 1, "rate": 100}],
            }
        ).insert(ignore_permissions=True)


class TestFixedFields(QuotationGuardCase):
    def test_the_party_and_request_cannot_change(self):
        other_request = self.make_request("Customer", self.customer)
        lead = frappe.get_doc(
            {"doctype": "Lead", "first_name": "_Test Quotation Guard Other Lead", **factories.party_details()}
        ).insert(ignore_permissions=True)
        # Quotation To alone fails Frappe's own link check first, so it changes with a Lead
        changes = {
            "party_name": {"party_name": self.other_customer},
            "quotation_to": {"quotation_to": "Lead", "party_name": lead.name},
            "utility_service_request": {"utility_service_request": other_request.name},
        }
        for field, values in changes.items():
            with self.subTest(field=field):
                quotation = self.quotation()
                quotation.update(values)
                with self.assertRaises(frappe.ValidationError) as raised:
                    quotation.save(ignore_permissions=True)
                self.assertIn("cannot change on a Quotation made from", str(raised.exception))

    def test_the_request_link_cannot_be_cleared(self):
        quotation = self.quotation()
        quotation.utility_service_request = None

        self.assertRaises(frappe.ValidationError, quotation.save, ignore_permissions=True)

    def test_items_rates_validity_and_terms_stay_editable(self):
        quotation = self.quotation()
        quotation.items[0].qty = 5
        quotation.items[0].rate = 120
        quotation.append("items", {"item_code": ITEM, "qty": 1, "rate": 10})
        quotation.valid_till = add_days(today(), 60)
        quotation.terms = "_Test terms"

        quotation.save(ignore_permissions=True)

        self.assertEqual(quotation.grand_total, 610)

    def test_lost_and_cancel_stay_allowed(self):
        reason = frappe.get_doc(
            {"doctype": "Quotation Lost Reason", "order_lost_reason": "_Test Quotation Guard Reason"}
        ).insert(ignore_permissions=True)
        lost = self.quotation(submit=True)
        lost.declare_enquiry_lost([{"lost_reason": reason.name}], [])
        self.assertEqual(frappe.db.get_value("Quotation", lost.name, "status"), "Lost")

        cancelled = self.quotation(submit=True)
        cancelled.cancel()
        self.assertEqual(cancelled.docstatus, 2)

    def test_ordered_by_hand_is_still_refused_by_erpnext(self):
        quotation = self.quotation(submit=True)
        quotation.status = "Ordered"

        self.assertRaises(frappe.UpdateAfterSubmitError, quotation.save, ignore_permissions=True)

    def test_a_quotation_without_a_request_may_change_its_party(self):
        quotation = self.plain_quotation()
        quotation.party_name = self.other_customer

        quotation.save(ignore_permissions=True)


class TestRoutesRefused(QuotationGuardCase):
    def test_the_overrides_are_registered(self):
        for method in ("make_sales_order", "make_sales_invoice"):
            with self.subTest(method=method):
                self.assertEqual(
                    frappe.override_whitelisted_method(f"{ERPNEXT}.{method}"),
                    f"utility_billing.utility_billing.overrides.server.quotation.{method}",
                )

    def test_create_sales_order_and_invoice_on_the_quotation_form(self):
        quotation = self.quotation(submit=True)
        for method in ("make_sales_order", "make_sales_invoice"):
            with self.subTest(method=method), self.assertRaises(frappe.ValidationError) as raised:
                make_mapped_doc(f"{ERPNEXT}.{method}", quotation.name)
            self.assertIn(f"{REFUSED} {self.request.name}.", str(raised.exception))

    def test_get_items_from_quotation_on_the_order_and_invoice(self):
        quotation = self.quotation(submit=True)
        for method, doctype in (("make_sales_order", "Sales Order"), ("make_sales_invoice", "Sales Invoice")):
            with self.subTest(method=method), self.assertRaises(frappe.ValidationError) as raised:
                map_docs(
                    f"{ERPNEXT}.{method}",
                    json.dumps([quotation.name]),
                    json.dumps({"doctype": doctype, "company": self.company}),
                )
            self.assertIn(REFUSED, str(raised.exception))

    def test_the_lead_is_not_converted(self):
        lead = frappe.get_doc(
            {"doctype": "Lead", "first_name": "_Test Quotation Guard Lead", **factories.party_details()}
        ).insert(ignore_permissions=True)
        quotation = self.quotation(self.make_request("Lead", lead.name), submit=True)
        self.assertEqual(quotation.quotation_to, "Lead")

        self.assertRaises(frappe.ValidationError, make_mapped_doc, f"{ERPNEXT}.make_sales_order", quotation.name)

        self.assertFalse(frappe.db.exists("Customer", {"lead_name": lead.name}))
        self.assertNotEqual(frappe.db.get_value("Lead", lead.name, "status"), "Converted")

    def test_a_quotation_without_a_request_still_maps(self):
        quotation = self.plain_quotation()
        quotation.submit()

        order = make_mapped_doc(f"{ERPNEXT}.make_sales_order", quotation.name)

        self.assertEqual(order.items[0].prevdoc_docname, quotation.name)
