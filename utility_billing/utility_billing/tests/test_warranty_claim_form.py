"""Tests for the Warranty Claim form.

ERPNext's "Check Serial No" warning that a meter is still in stock is dropped,
since meters are installed without a stock delivery; its warning for a meter
delivered to another customer stays. Item Code, Item Name and Description sit
under Issue Date, and the property offers units only.
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from utility_billing.utility_billing.overrides.server.warranty_claim import drop_meter_in_stock_warning
from utility_billing.utility_billing.tests import factories

ITEM = "_Test Claim Form Meter"
TITLE = "Check Serial No"


class TestInStockWarning(FrappeTestCase):
    def setUp(self):
        self.company = frappe.db.get_value("Company", {}, "name")
        self.warehouse = frappe.db.get_value("Warehouse", {"is_group": 0}, "name")
        self.customer = self.make_customer("_Test Claim Form Customer")
        if not frappe.db.exists("Item", ITEM):
            frappe.get_doc(
                {
                    "doctype": "Item",
                    "item_code": ITEM,
                    "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
                    "stock_uom": "Nos",
                    "has_serial_no": 1,
                }
            ).insert(ignore_permissions=True)
        frappe.local.message_log = []

    def tearDown(self):
        frappe.local.message_log = []
        frappe.db.rollback()

    def make_customer(self, name):
        return frappe.get_doc(
            {"doctype": "Customer", "customer_name": name, "customer_type": "Individual", **factories.party_details()}
        ).insert(ignore_permissions=True).name

    def serial(self, name, warehouse=None, customer=None):
        frappe.get_doc(
            {
                "doctype": "Serial No",
                "name": name,
                "serial_no": name,
                "item_code": ITEM,
                "company": self.company,
                "warehouse": warehouse,
                "customer": customer,
            }
        ).db_insert()
        return name

    def claim(self, serial_no):
        claim = frappe.get_doc(
            {
                "doctype": "Warranty Claim",
                "customer": self.customer,
                "serial_no": serial_no,
                "status": "Open",
                "complaint": "_Test claim form",
                "company": self.company,
                "complaint_date": "2026-12-01",
            }
        )
        claim.flags.ignore_links = True
        return claim.insert(ignore_permissions=True)

    def titles(self):
        return [message.get("title") for message in frappe.local.message_log]

    def test_a_meter_in_stock_gives_no_warning_on_save(self):
        self.claim(self.serial("_TCF-STOCK", warehouse=self.warehouse))

        self.assertNotIn(TITLE, self.titles())

    def test_a_meter_of_another_customer_still_warns(self):
        other = self.make_customer("_Test Claim Form Other")

        self.claim(self.serial("_TCF-OTHER", customer=other))

        self.assertIn(TITLE, self.titles())

    def test_only_the_in_stock_message_is_taken_out(self):
        claim = self.claim(self.serial("_TCF-ONLY", warehouse=self.warehouse))
        frappe.msgprint("_Test other message", title=TITLE)
        frappe.msgprint("_Test unrelated message")
        # ERPNext's own message, as its validate adds it
        frappe.msgprint(claim.get_serial_no_ownership_warning(), title=TITLE, indicator="orange")

        drop_meter_in_stock_warning(claim)

        self.assertEqual(
            [message.get("message") for message in frappe.local.message_log],
            ["_Test other message", "_Test unrelated message"],
        )


class TestLayout(FrappeTestCase):
    def test_the_item_fields_sit_under_issue_date(self):
        fields = [df.fieldname for df in frappe.get_meta("Warranty Claim").fields]

        start = fields.index("complaint_date")
        self.assertEqual(fields[start : start + 4], ["complaint_date", "item_code", "item_name", "description"])
        self.assertLess(fields.index("description"), fields.index("column_break0"))

    def test_the_property_offers_units_only(self):
        field = frappe.get_meta("Warranty Claim").get_field("utility_property")

        self.assertEqual(frappe.parse_json(field.link_filters), [["Utility Property", "is_group", "=", 0]])
