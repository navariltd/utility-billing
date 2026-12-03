"""Tests for the Territory and Utility Property carried onto orders and invoices.

Documents made from a request fill their blank Territory and Utility Property
from the request, header then rows; a value already set is kept. The Meter
Reading order takes the reading's property and request, fixed bills take the
assignment's property on the header, and a penalty invoice copies the original
invoice's. Every test rolls back.
"""

from unittest.mock import patch

import frappe
from frappe.model.document import Document
from frappe.tests.utils import FrappeTestCase
from frappe.utils import today

from utility_billing.utility_billing.doctype.meter_reading.meter_reading import create_sales_order
from utility_billing.utility_billing.doctype.utility_service_request.utility_service_request import (
    create_sales_invoice_doc,
    create_sales_order_doc,
)
from utility_billing.utility_billing.tests import factories
from utility_billing.utility_billing.utils import auto_repeat, fixed_billing
from utility_billing.utility_billing.utils.request_dimensions import fill_dimensions

ITEM = "_Test Request Dimensions Item"
REQUEST_TERRITORY = "_Test Request Dimensions Territory"


class RequestDimensionsCase(FrappeTestCase):
    def setUp(self):
        self.company = frappe.db.get_value("Company", {}, "name")
        factories.ensure_item(ITEM)
        factories.ensure_territory(REQUEST_TERRITORY)
        self.customer = factories.ensure_customer("_Test Request Dimensions Customer")
        self.unit, self.other_unit = frappe.get_all("Utility Property", pluck="name", limit=2)
        frappe.db.set_single_value("Utility Billing Settings", "require_contract_before_sales_invoice_creation", 0)
        # This site requires a Sales Order before an invoice; the request's invoice has none
        frappe.db.set_single_value("Selling Settings", "so_required", "No")
        self.request = self.make_request()

    def tearDown(self):
        frappe.db.rollback()

    def make_request(self):
        request = frappe.new_doc("Utility Service Request")
        request.update(
            {
                "service_request_from": "Customer",
                "party_name": self.customer,
                "company": self.company,
                "date": today(),
                "utility_property": self.unit,
            }
        )
        request.flags.ignore_mandatory = True
        request.flags.ignore_links = True
        request.insert(ignore_permissions=True)
        # A Territory unlike the customer's, so the test shows where it came from
        request.db_set("territory", REQUEST_TERRITORY)
        return request.name

    def items(self, *properties):
        return [{"item_code": ITEM, "qty": 1, "rate": 100, "utility_property": unit} for unit in properties]


class TestFromTheRequest(RequestDimensionsCase):
    def test_sales_order_header_and_blank_rows(self):
        order = frappe.get_doc("Sales Order", create_sales_order_doc(self.request, self.items(None, self.other_unit)))

        self.assertEqual((order.territory, order.utility_property), (REQUEST_TERRITORY, self.unit))
        self.assertEqual([row.utility_property for row in order.items], [self.unit, self.other_unit])

    def test_sales_order_keeps_the_dialog_property(self):
        order = frappe.get_doc(
            "Sales Order", create_sales_order_doc(self.request, self.items(None), property=self.other_unit)
        )

        self.assertEqual(order.utility_property, self.other_unit)
        self.assertEqual(order.items[0].utility_property, self.other_unit)

    def test_sales_invoice_header_and_blank_rows(self):
        invoice = frappe.get_doc(
            "Sales Invoice", create_sales_invoice_doc(self.request, self.items(None, self.other_unit))
        )

        self.assertEqual((invoice.territory, invoice.utility_property), (REQUEST_TERRITORY, self.unit))
        self.assertEqual([row.utility_property for row in invoice.items], [self.unit, self.other_unit])

    def test_a_value_already_set_is_kept(self):
        factories.ensure_territory("_Test Request Dimensions Kept")
        order = frappe.new_doc("Sales Order")
        order.territory = "_Test Request Dimensions Kept"
        order.append("items", {"item_code": ITEM, "utility_property": self.other_unit})

        fill_dimensions(order, self.request)

        self.assertEqual(
            (order.territory, order.utility_property, order.items[0].utility_property),
            ("_Test Request Dimensions Kept", self.unit, self.other_unit),
        )


class TestOtherPaths(RequestDimensionsCase):
    def test_meter_reading_order_takes_the_property_and_request(self):
        reading = frappe.new_doc("Meter Reading")
        reading.update(
            {
                "customer": self.customer,
                "company": self.company,
                "property": self.other_unit,
                "utility_service_request": self.request,
                "price_list": frappe.db.get_single_value("Selling Settings", "selling_price_list"),
            }
        )
        reading.append("rates", {"item_code": ITEM, "qty": 1, "rate": 50, "amount": 50})

        order = create_sales_order(reading)

        self.assertEqual(
            (order.utility_service_request, order.utility_property, order.territory),
            (self.request, self.other_unit, REQUEST_TERRITORY),
        )
        self.assertEqual(order.items[0].utility_property, self.other_unit)

    def test_fixed_bill_header_takes_the_assignment_property(self):
        assignment = frappe._dict(customer=self.customer, company=self.company, property=self.unit, name="_Test")
        bill = frappe.new_doc("Sales Invoice")
        bill.selling_price_list = frappe.db.get_single_value("Selling Settings", "selling_price_list")

        with patch.object(fixed_billing, "calculate_rows", return_value=[{"item": ITEM, "qty": 1, "rate": 10}]):
            fixed_billing.populate_bill(bill, assignment, None, today())

        self.assertEqual((bill.utility_property, bill.items[0].utility_property), (self.unit, self.unit))

    def test_penalty_invoice_copies_the_original_invoice(self):
        original = frappe._dict(name="_Test Original Invoice", territory=REQUEST_TERRITORY, utility_property=self.unit)
        rule = frappe._dict(submit_penalty_invoice=0)
        inserted = []
        insert = Document.insert

        def capture(doc, *args, **kwargs):
            if doc.doctype != "Sales Invoice":
                return insert(doc, *args, **kwargs)
            inserted.append(doc)
            return doc

        # The original invoice is not saved, so it takes no comment
        with patch.object(Document, "insert", capture), patch.object(auto_repeat, "add_comment"):
            auto_repeat.create_penalty_invoice(
                original, None, rule, [{"item_code": ITEM, "qty": 1, "rate": 5, "amount": 5}]
            )

        self.assertEqual(len(inserted), 1)
        penalty = inserted[0]
        self.assertEqual(
            (penalty.territory, penalty.utility_property, penalty.items[0].utility_property),
            (REQUEST_TERRITORY, self.unit, self.unit),
        )
