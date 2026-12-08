"""Tests for Create > Quotation on a Utility Service Request.

A saved request that is not cancelled offers a draft quotation, before and
after submit; a request whose Issue Type is ticked "Quotation after BOM" only
once its BOM is complete. The quotation carries the request's party, items,
prices, Territory and Utility Property. A Lead request's quotations follow the
lead to its customer when the request is submitted. Every test rolls back.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import today

from utility_billing.utility_billing.tests import factories
from utility_billing.utility_billing.utils import request_quotation
from utility_billing.utility_billing.utils.request_quotation import make_quotation, quotation_offered

ITEM = "_Test Request Quotation Item"
RAW = "_Test Request Quotation Raw"
REQUEST_TYPE = "_Test Request Quotation Type"
REQUEST_TERRITORY = "_Test Request Quotation Territory"
WORKFLOW_ACTION = "frappe.workflow.doctype.workflow_action.workflow_action"


class RequestQuotationCase(FrappeTestCase):
    def setUp(self):
        self.company = frappe.db.get_value("Company", {}, "name")
        for item_code in (ITEM, RAW):
            factories.ensure_item(item_code)
        factories.ensure_territory(REQUEST_TERRITORY)
        self.customer = factories.ensure_customer("_Test Request Quotation Customer")
        self.unit = frappe.get_all("Utility Property", pluck="name", limit=1)[0]
        self.price_list = frappe.db.get_single_value("Selling Settings", "selling_price_list")
        self.issue_type = frappe.get_doc({"doctype": "Issue Type", "name": REQUEST_TYPE}).insert(
            ignore_permissions=True, set_name=REQUEST_TYPE
        )
        frappe.local.message_log = []

    def tearDown(self):
        frappe.db.rollback()

    def after_bom(self, ticked=1):
        frappe.db.set_value("Issue Type", REQUEST_TYPE, "quotation_after_bom", ticked)

    def request(self, party_type="Customer", party=None, **values):
        request = frappe.new_doc("Utility Service Request")
        request.update(
            {
                "service_request_from": party_type,
                "party_name": party or self.customer,
                "request_type": REQUEST_TYPE,
                "company": self.company,
                "date": today(),
                "price_list": self.price_list,
                "utility_property": self.unit,
                "items": [{"item_code": ITEM, "qty": 3, "rate": 250}],
                **values,
            }
        )
        request.flags.ignore_mandatory = True
        request.flags.ignore_links = True
        request.insert(ignore_permissions=True)
        request.db_set("territory", REQUEST_TERRITORY)
        return request

    def lead(self, name="_Test Request Quotation Lead"):
        return frappe.get_doc({"doctype": "Lead", "first_name": name, **factories.party_details()}).insert(
            ignore_permissions=True
        )

    def complete_bom(self, request):
        bom = frappe.new_doc("BOM")
        bom.update({"item": ITEM, "company": self.company, "quantity": 1, "utility_service_request": request.name})
        bom.append("items", {"item_code": RAW, "qty": 1, "rate": 10})
        bom.insert(ignore_permissions=True)
        bom.submit()


class TestOffered(RequestQuotationCase):
    def test_not_offered_on_a_new_request(self):
        self.assertFalse(quotation_offered(frappe.new_doc("Utility Service Request")))

    def test_offered_before_and_after_submit_when_the_type_is_not_ticked(self):
        request = self.request()
        self.assertTrue(quotation_offered(request))

        request.db_set("docstatus", 1)
        self.assertTrue(quotation_offered(request))

    def test_not_offered_on_a_cancelled_request(self):
        request = self.request()
        request.db_set("docstatus", 2)

        self.assertFalse(quotation_offered(request))
        self.assertRaises(frappe.ValidationError, make_quotation, request.name)

    def test_a_ticked_type_waits_for_the_bom(self):
        self.after_bom()
        request = self.request()

        self.assertFalse(quotation_offered(request))
        with self.assertRaises(frappe.ValidationError) as raised:
            make_quotation(request.name)
        self.assertIn("Complete the BOM", str(raised.exception))

        self.complete_bom(request)

        # make_quotation reads the BOM again, as the form does on refresh
        self.assertTrue(make_quotation(request.name))
        request.reload()
        self.assertEqual(request.request_status, "BOM Completed")
        self.assertTrue(quotation_offered(request))


class TestQuotation(RequestQuotationCase):
    def test_a_draft_quotation_with_what_the_request_carries(self):
        request = self.request()

        quotation = frappe.get_doc("Quotation", make_quotation(request.name))

        self.assertEqual(quotation.docstatus, 0)
        self.assertEqual(
            (
                quotation.quotation_to,
                quotation.party_name,
                quotation.company,
                quotation.selling_price_list,
                quotation.territory,
                quotation.utility_property,
                quotation.utility_service_request,
            ),
            ("Customer", self.customer, self.company, self.price_list, REQUEST_TERRITORY, self.unit, request.name),
        )
        self.assertEqual(
            [(row.item_code, row.qty, row.rate, row.utility_property) for row in quotation.items],
            [(ITEM, 3, 250, self.unit)],
        )

    def test_the_request_rate_above_zero_else_the_price_list(self):
        frappe.get_doc(
            {"doctype": "Item Price", "item_code": ITEM, "price_list": self.price_list, "price_list_rate": 999}
        ).insert(ignore_permissions=True)
        priced = self.request()
        unpriced = self.request(items=[{"item_code": ITEM, "qty": 1, "rate": 0}])

        rates = [frappe.get_doc("Quotation", make_quotation(r.name)).items[0].rate for r in (priced, unpriced)]

        self.assertEqual(rates, [250, 999])

    def test_without_a_request_price_list_the_customer_group_list_prices_it(self):
        group_list = factories.ensure_price_list("_Test Request Quotation Group List")
        for price_list, rate in ((self.price_list, 60000), (group_list, 3000)):
            frappe.get_doc(
                {"doctype": "Item Price", "item_code": ITEM, "price_list": price_list, "price_list_rate": rate}
            ).insert(ignore_permissions=True)
        group = frappe.get_doc(
            {
                "doctype": "Customer Group",
                "customer_group_name": "_Test Request Quotation Group",
                "parent_customer_group": frappe.db.get_value("Customer Group", {"is_group": 1}, "name"),
                "default_price_list": group_list,
            }
        ).insert(ignore_permissions=True)
        frappe.db.set_value("Customer", self.customer, {"customer_group": group.name, "default_price_list": None})

        request = self.request(price_list=None, items=[{"item_code": ITEM, "qty": 1, "rate": 0}])
        self.assertFalse(request.price_list)
        quotation = frappe.get_doc("Quotation", make_quotation(request.name))

        self.assertEqual((quotation.selling_price_list, quotation.items[0].rate), (group_list, 3000))

    def test_the_request_price_list_wins(self):
        request = self.request()

        quotation = frappe.get_doc("Quotation", make_quotation(request.name))

        self.assertEqual(quotation.selling_price_list, self.price_list)

    def test_several_quotations_per_request(self):
        request = self.request()

        first, second = make_quotation(request.name), make_quotation(request.name)

        self.assertNotEqual(first, second)
        self.assertEqual(
            set(frappe.get_all("Quotation", {"utility_service_request": request.name}, pluck="name")),
            {first, second},
        )

    def test_a_lead_request_quotes_the_lead(self):
        lead = self.lead()
        request = self.request("Lead", lead.name)

        quotation = frappe.get_doc("Quotation", make_quotation(request.name))

        self.assertEqual((quotation.quotation_to, quotation.party_name), ("Lead", lead.name))


class TestLeadConversion(RequestQuotationCase):
    """The request is approved and submitted; make_customer converts its lead on submit."""

    def setUp(self):
        super().setUp()
        frappe.db.set_single_value(
            "Utility Billing Settings", "create_customer_from_utility_service_request_on_submit", 1
        )
        self.lead_doc = self.lead()
        self.lead_request = self.request("Lead", self.lead_doc.name)
        self.quotation = frappe.get_doc("Quotation", make_quotation(self.lead_request.name))
        self.quotation.submit()

    def approve(self):
        request = frappe.get_doc("Utility Service Request", self.lead_request.name)
        request.db_set("workflow_state", "Pending Approval (MD)")
        request.reload()
        request.workflow_state = "Approved"
        request.flags.ignore_mandatory = True
        request.flags.ignore_links = True
        # No workflow emails: this site holds real staff addresses
        with patch(f"{WORKFLOW_ACTION}.send_email_alert", return_value=False):
            request.submit()
        request.reload()
        return request

    def party(self):
        return frappe.db.get_value("Quotation", self.quotation.name, ["quotation_to", "party_name"])

    def test_erpnext_moves_the_quotation_to_the_customer(self):
        request = self.approve()

        self.assertTrue(request.customer)
        self.assertEqual(self.party(), ("Customer", request.customer))

    def test_moved_for_a_user_who_cannot_write_the_quotation(self):
        with patch.object(frappe, "has_permission", self.no_quotation_write(frappe.has_permission)):
            request = self.approve()

        self.assertEqual(self.party(), ("Customer", request.customer))

    def test_without_the_app_the_quotation_would_stay_on_the_lead(self):
        # Shows the case the app covers: ERPNext skips a quotation the user cannot write
        with (
            patch.object(frappe, "has_permission", self.no_quotation_write(frappe.has_permission)),
            patch.object(request_quotation.frappe.db, "set_value", self.skip_quotations(frappe.db.set_value)),
        ):
            self.approve()

        self.assertEqual(self.party(), ("Lead", self.lead_doc.name))

    @staticmethod
    def no_quotation_write(has_permission):
        def check(doctype=None, ptype="read", *args, **kwargs):
            if doctype == "Quotation" and ptype == "write":
                return False
            return has_permission(doctype, ptype, *args, **kwargs)

        return check

    @staticmethod
    def skip_quotations(set_value):
        def update(doctype, *args, **kwargs):
            if doctype == "Quotation":
                return None
            return set_value(doctype, *args, **kwargs)

        return update
