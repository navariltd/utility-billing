"""Tests for Create > Sales Order from a quotation of a Utility Service Request.

The dialog lists the request's quotations with their status, total, validity
and why one cannot be ordered. An order is mapped only from an Open or
Partially Ordered quotation to the request's customer: it takes the request
link, a delivery date and the request's Territory and Utility Property where
blank, but not the quotation's payment terms. A Lost, Expired or Cancelled
quotation is never mapped and keeps its status. The order still offers
Create > Warranty Claim once submitted. Every test rolls back.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, today

from utility_billing.utility_billing.tests import factories
from utility_billing.utility_billing.utils.request_link import warranty_claim_defaults
from utility_billing.utility_billing.utils.request_quotation import make_quotation
from utility_billing.utility_billing.utils.request_quotation_order import (
    make_sales_order_from_quotation,
    quotation_order_rows,
    request_quotations,
)

ITEM = "_Test Quotation Order Item"
STOCK_ITEM = "_Test Quotation Order Stock Item"
REQUEST_TERRITORY = "_Test Quotation Order Territory"
WORKFLOW_ACTION = "frappe.workflow.doctype.workflow_action.workflow_action"


class QuotationOrderCase(FrappeTestCase):
    def setUp(self):
        self.company = frappe.db.get_value("Company", {}, "name")
        factories.ensure_item(ITEM)
        factories.ensure_territory(REQUEST_TERRITORY)
        self.customer = factories.ensure_customer("_Test Quotation Order Customer")
        self.unit, self.other_unit = frappe.get_all("Utility Property", pluck="name", limit=2)
        self.request = self.make_request("Customer", self.customer)
        frappe.local.message_log = []

    def tearDown(self):
        frappe.db.rollback()

    def make_request(self, party_type, party, items=None):
        request = frappe.new_doc("Utility Service Request")
        request.update(
            {
                "service_request_from": party_type,
                "party_name": party,
                "company": self.company,
                "date": today(),
                "utility_property": self.unit,
                "items": items or [{"item_code": ITEM, "qty": 2, "rate": 100}],
            }
        )
        request.flags.ignore_mandatory = True
        request.flags.ignore_links = True
        request.insert(ignore_permissions=True)
        request.db_set("territory", REQUEST_TERRITORY)
        # Only the state the order route reads: submitting a request runs far more than this needs
        request.db_set("docstatus", 1)
        return request

    def quotation(self, request=None, submit=True, **values):
        quotation = frappe.get_doc("Quotation", make_quotation((request or self.request).name))
        if values:
            quotation.update(values)
            quotation.save(ignore_permissions=True)
        if submit:
            quotation.submit()
        return quotation

    def order(self, quotation, **kwargs):
        return frappe.get_doc(
            "Sales Order", make_sales_order_from_quotation(self.request.name, quotation.name, **kwargs)
        )

    def submit(self, order):
        # Through the Sales Order workflow's last step, with its emails off
        order.db_set("workflow_state", "Pending Approval (CSO)")
        order.reload()
        order.workflow_state = "Approved"
        with patch(f"{WORKFLOW_ACTION}.send_email_alert", return_value=False):
            order.submit()

    def refused(self, quotation, message):
        with self.assertRaises(frappe.ValidationError) as raised:
            make_sales_order_from_quotation(self.request.name, quotation.name)
        self.assertIn(message, str(raised.exception))


class TestList(QuotationOrderCase):
    def test_no_quotations_keeps_the_old_route(self):
        self.assertEqual(request_quotations(self.request.name), [])

    def test_each_quotation_with_its_status_and_note(self):
        draft = self.quotation(submit=False)
        open_quotation = self.quotation()
        expired = self.quotation(valid_till=add_days(today(), -1), transaction_date=add_days(today(), -5))
        cancelled = self.quotation()
        cancelled.cancel()

        listed = {row.name: row for row in request_quotations(self.request.name)}

        self.assertEqual(
            {name: (row.status, row.note) for name, row in listed.items()},
            {
                draft.name: ("Draft", "Submit the quotation first."),
                open_quotation.name: ("Open", None),
                expired.name: (
                    "Expired",
                    f"Quotation {expired.name} is Expired. Create the Sales Order from the request instead.",
                ),
                cancelled.name: (
                    "Cancelled",
                    f"Quotation {cancelled.name} is Cancelled. Create the Sales Order from the request instead.",
                ),
            },
        )
        self.assertEqual(listed[open_quotation.name].grand_total, 200)
        self.assertTrue(listed[open_quotation.name].valid_till)


class TestOrder(QuotationOrderCase):
    def test_a_draft_order_from_an_open_quotation(self):
        quotation = self.quotation()

        order = self.order(quotation)

        self.assertEqual(order.docstatus, 0)
        self.assertEqual(
            (order.customer, order.utility_service_request, order.delivery_date),
            (self.customer, self.request.name, frappe.utils.getdate(add_days(today(), 7))),
        )
        self.assertEqual(
            [(row.prevdoc_docname, row.qty, row.rate) for row in order.items], [(quotation.name, 2, 100)]
        )

    def test_blank_territory_and_unit_are_filled_from_the_request_line_by_line(self):
        quotation = self.quotation(submit=False)
        quotation.territory = None
        quotation.utility_property = None
        quotation.items[0].utility_property = None
        quotation.append("items", {"item_code": ITEM, "qty": 1, "rate": 50, "utility_property": self.other_unit})
        quotation.flags.ignore_mandatory = True
        quotation.save(ignore_permissions=True)
        # ERPNext fills a blank Territory from the customer on save; blank it as an older quotation would be
        quotation.db_set("territory", None)
        quotation.reload()
        quotation.submit()
        quotation.db_set("territory", None)

        order = self.order(quotation)

        self.assertEqual((order.territory, order.utility_property), (REQUEST_TERRITORY, self.unit))
        self.assertEqual([row.utility_property for row in order.items], [self.unit, self.other_unit])

    def test_payment_terms_are_not_carried(self):
        template = frappe.db.get_value("Payment Terms Template", {}, "name")
        if not template:
            self.skipTest("No Payment Terms Template on this site")
        quotation = self.quotation(submit=False)
        quotation.payment_terms_template = template
        quotation.save(ignore_permissions=True)
        quotation.submit()

        order = self.order(quotation)

        self.assertNotEqual(order.payment_terms_template, template)

    def test_a_partially_ordered_quotation_orders_what_is_left(self):
        quotation = self.quotation()
        first = self.order(quotation)
        first.items[0].qty = 1
        first.save(ignore_permissions=True)
        self.submit(first)
        self.assertEqual(frappe.db.get_value("Quotation", quotation.name, "status"), "Partially Ordered")

        second = self.order(quotation)

        self.assertEqual(second.items[0].qty, 1)

    def test_auto_repeat_as_in_the_request_dialog(self):
        rule = frappe.db.get_value("Billing Adjustment Rule", {}, "name")
        if not rule:
            self.skipTest("No Billing Adjustment Rule on this site")
        order = self.order(
            self.quotation(), enable_auto_repeat="1", adjustment_rule=rule, start_date=today()
        )

        repeat = frappe.db.get_value("Sales Order", order.name, "auto_repeat")
        self.assertTrue(repeat)
        self.assertEqual(frappe.db.get_value("Auto Repeat", repeat, "reference_document"), order.name)

    def test_the_warranty_claim_is_offered_once_the_order_is_submitted(self):
        order = self.order(self.quotation())
        self.assertIsNone(warranty_claim_defaults(self.request.name))

        self.submit(order)

        self.assertEqual(warranty_claim_defaults(self.request.name)["values"]["customer"], self.customer)



class TestRefused(QuotationOrderCase):
    def test_a_draft(self):
        self.refused(self.quotation(submit=False), "Submit the quotation first.")

    def test_a_lost_quotation_is_not_mapped_and_stays_lost(self):
        reason = frappe.get_doc(
            {"doctype": "Quotation Lost Reason", "order_lost_reason": "_Test Quotation Order Reason"}
        ).insert(ignore_permissions=True)
        quotation = self.quotation()
        quotation.declare_enquiry_lost([{"lost_reason": reason.name}], [])

        self.refused(quotation, "is Lost. Create the Sales Order from the request instead.")
        self.assertEqual(frappe.db.get_value("Quotation", quotation.name, "status"), "Lost")
        self.assertFalse(frappe.db.exists("Sales Order Item", {"prevdoc_docname": quotation.name}))

    def test_an_expired_and_a_cancelled_quotation(self):
        expired = self.quotation(valid_till=add_days(today(), -1), transaction_date=add_days(today(), -5))
        self.refused(expired, "is Expired.")

        cancelled = self.quotation()
        cancelled.cancel()
        self.refused(cancelled, "is Cancelled.")

    def test_a_quotation_of_another_request(self):
        other = self.quotation(self.make_request("Customer", self.customer))

        self.refused(other, f"is not from Utility Service Request {self.request.name}")

    def test_a_quotation_still_to_the_lead_does_not_convert_it(self):
        lead = frappe.get_doc(
            {"doctype": "Lead", "first_name": "_Test Quotation Order Lead", **factories.party_details()}
        ).insert(ignore_permissions=True)
        self.request = self.make_request("Lead", lead.name)
        quotation = self.quotation()

        self.refused(quotation, "is not to the request's customer")
        self.assertFalse(frappe.db.exists("Customer", {"lead_name": lead.name}))


class TestItemDialog(QuotationOrderCase):
    """The quotation's lines in the request's item dialog, matched back on the server."""

    def setUp(self):
        super().setUp()
        factories.ensure_item(STOCK_ITEM)
        frappe.db.set_value("Item", STOCK_ITEM, "is_stock_item", 1)
        self.warehouse, self.other_warehouse = frappe.get_all(
            "Warehouse", filters={"company": self.company, "is_group": 0}, pluck="name", limit=2
        )
        frappe.db.set_value("Company", self.company, "default_warehouse", None)
        self.request = self.make_request(
            "Customer",
            self.customer,
            items=[{"item_code": ITEM, "qty": 2, "rate": 100}, {"item_code": STOCK_ITEM, "qty": 4, "rate": 30}],
        )

    def rows(self, quotation):
        return quotation_order_rows(self.request.name, quotation.name)

    def item_default(self, warehouse):
        item = frappe.get_doc("Item", STOCK_ITEM)
        item.append("item_defaults", {"company": self.company, "default_warehouse": warehouse})
        item.save(ignore_permissions=True)

    def test_rows_carry_the_quotation_lines_and_total(self):
        quotation = self.quotation()

        data = self.rows(quotation)

        self.assertEqual((data["name"], data["total"]), (quotation.name, 320))
        self.assertEqual(
            [(row["item_code"], row["qty"], row["rate"], row["prevdoc_docname"], row["quotation_item"]) for row in data["rows"]],
            [(row.item_code, row.qty, row.rate, quotation.name, row.name) for row in quotation.items],
        )

    def test_a_stock_row_takes_the_item_default_warehouse_and_a_service_row_none(self):
        # No company default here: ERPNext's own item details give it to every row, service or stock
        self.item_default(self.warehouse)

        warehouses = {row["item_code"]: row["warehouse"] for row in self.rows(self.quotation())["rows"]}

        self.assertEqual(warehouses, {ITEM: None, STOCK_ITEM: self.warehouse})

    def test_else_the_company_default_warehouse(self):
        frappe.db.set_value("Company", self.company, "default_warehouse", self.other_warehouse)

        warehouses = {row["item_code"]: row["warehouse"] for row in self.rows(self.quotation())["rows"]}

        self.assertEqual(warehouses[STOCK_ITEM], self.other_warehouse)

    def test_without_a_warehouse_erpnext_refuses_the_order_on_insert(self):
        with self.assertRaises(frappe.ValidationError) as raised:
            self.order(self.quotation())
        self.assertIn(f"Source warehouse required for stock item {STOCK_ITEM}", str(raised.exception))

    def test_the_dialog_rows_with_their_edits(self):
        quotation = self.quotation()
        rows = self.rows(quotation)["rows"]
        rows[1].update({"qty": 3, "warehouse": self.warehouse, "prevdoc_docname": "_Tampered"})

        order = self.order(quotation, items=rows)

        self.assertEqual(
            [(row.item_code, row.qty, row.prevdoc_docname, row.quotation_item) for row in order.items],
            [(ITEM, 2, quotation.name, quotation.items[0].name), (STOCK_ITEM, 3, quotation.name, quotation.items[1].name)],
        )
        self.assertEqual(order.items[1].warehouse, self.warehouse)

    def test_a_deleted_row_is_not_ordered_and_the_quotation_is_partially_ordered(self):
        quotation = self.quotation()
        rows = self.rows(quotation)["rows"][:1]

        order = self.order(quotation, items=rows)
        self.assertEqual([row.item_code for row in order.items], [ITEM])
        self.submit(order)

        self.assertEqual(frappe.db.get_value("Quotation", quotation.name, "status"), "Partially Ordered")
        left = self.rows(quotation)["rows"]
        self.assertEqual([(row["item_code"], row["qty"]) for row in left], [(STOCK_ITEM, 4)])

    def test_rows_that_do_not_match_the_quotation_are_refused(self):
        quotation = self.quotation()
        cases = {
            "an added row": lambda rows: rows + [{"item_code": ITEM, "qty": 1, "rate": 100}],
            "another item": lambda rows: [{**rows[0], "item_code": STOCK_ITEM}],
            "a line of another quotation": lambda rows: [{**rows[0], "quotation_item": "_Other"}],
            "a line twice": lambda rows: [rows[0], rows[0]],
            "more than the quotation": lambda rows: [{**rows[0], "qty": 3}],
            "no quantity": lambda rows: [{**rows[0], "qty": 0}],
        }
        for label, change in cases.items():
            with self.subTest(label), self.assertRaises(frappe.ValidationError):
                make_sales_order_from_quotation(
                    self.request.name, quotation.name, items=change(self.rows(quotation)["rows"])
                )

    def test_the_dialog_property_is_the_order_header_and_rows_keep_their_unit(self):
        quotation = self.quotation(submit=False)
        quotation.items[1].utility_property = None
        quotation.save(ignore_permissions=True)
        quotation.submit()
        rows = self.rows(quotation)["rows"]
        for row in rows:
            row["warehouse"] = self.warehouse

        order = self.order(quotation, items=rows, property=self.other_unit)

        self.assertEqual(order.utility_property, self.other_unit)
        self.assertEqual([row.utility_property for row in order.items], [self.unit, self.other_unit])
