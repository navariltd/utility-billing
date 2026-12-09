"""Tests for the Utility Service Request link on Warranty Claims and Meter Readings.

A request picked by hand must belong to the document's customer. A reading
takes its request from its meters' Closed claims only when they all point to
one request, and its meters must be on Closed claims of its customer. A Closed
claim offers a Bill Structure Assignment while none covers today. Existing
records pass these checks. Needs the link columns, which a migrate adds.
"""

from unittest import skipUnless

import frappe
from frappe.tests.utils import FrappeTestCase

from utility_billing.utility_billing.tests import factories
from utility_billing.utility_billing.utils.request_link import (
    assignment_offered,
    bill_structure_assignment_defaults,
    check_meters_of_customer,
    check_request_customer,
    claim_covering_assignment,
    make_bill_structure_assignment,
    request_from_claims,
    warranty_claim_defaults,
)

METER_ITEM = "_Test Request Link Meter"


def has_link_columns() -> bool:
    return all(frappe.db.has_column(dt, "utility_service_request") for dt in ("Warranty Claim", "Meter Reading"))


@skipUnless(has_link_columns(), "needs the link fields, which a migrate adds")
class RequestLinkCase(FrappeTestCase):
    def setUp(self):
        self.company = frappe.db.get_value("Company", {}, "name")
        self.customer = self.make_customer("_Test Request Link Customer")
        self.other = self.make_customer("_Test Request Link Other")
        if not frappe.db.exists("Item", METER_ITEM):
            frappe.get_doc(
                {
                    "doctype": "Item",
                    "item_code": METER_ITEM,
                    "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
                    "stock_uom": "Nos",
                    "has_serial_no": 1,
                }
            ).insert(ignore_permissions=True)
        self.request = self.make_request(self.customer)
        self.second = self.make_request(self.customer)
        self.foreign = self.make_request(self.other)

    def tearDown(self):
        frappe.db.rollback()

    def make_customer(self, name):
        return frappe.get_doc(
            {"doctype": "Customer", "customer_name": name, "customer_type": "Individual", **factories.party_details()}
        ).insert(
            ignore_permissions=True
        ).name

    def make_request(self, customer):
        request = frappe.new_doc("Utility Service Request")
        request.update({"service_request_from": "Customer", "party_name": customer, "company": self.company})
        request.flags.ignore_mandatory = True
        request.flags.ignore_links = True
        return request.insert(ignore_permissions=True).name

    def claim(self, serial, request=None, customer=None, status="Closed"):
        if not frappe.db.exists("Serial No", serial):
            frappe.get_doc(
                {"doctype": "Serial No", "serial_no": serial, "item_code": METER_ITEM, "company": self.company}
            ).insert(ignore_permissions=True)
        return frappe.get_doc(
            {
                "doctype": "Warranty Claim",
                "customer": customer or self.customer,
                "complaint": "test",
                "serial_no": serial,
                "item_code": METER_ITEM,
                "company": self.company,
                "status": status,
                "utility_service_request": request,
            }
        ).insert(ignore_permissions=True)

    def reading(self, *meters, request=None):
        """An unsaved reading of the customer with one row per meter."""
        doc = frappe.get_doc(
            {"doctype": "Meter Reading", "customer": self.customer, "utility_service_request": request, "items": []}
        )
        for meter in meters:
            doc.append("items", {"item_code": "Water", "meter_number": meter})
        return doc


class TestWarrantyClaim(RequestLinkCase):
    def test_a_request_of_the_same_customer_is_accepted(self):
        self.assertEqual(self.claim("_TRL-M1", self.request).utility_service_request, self.request)

    def test_a_request_of_another_customer_is_refused(self):
        with self.assertRaises(frappe.ValidationError):
            self.claim("_TRL-M1", self.foreign)

    def test_a_claim_without_a_request_saves_as_before(self):
        self.assertIsNone(self.claim("_TRL-M1").utility_service_request)


class TestMeterReading(RequestLinkCase):
    def test_the_request_is_taken_when_all_claims_agree(self):
        self.claim("_TRL-M1", self.request)
        self.claim("_TRL-M2", self.request)

        self.assertEqual(request_from_claims(self.reading("_TRL-M1", "_TRL-M2")), self.request)

    def test_blank_when_the_claims_point_to_different_requests(self):
        self.claim("_TRL-M1", self.request)
        self.claim("_TRL-M2", self.second)

        self.assertIsNone(request_from_claims(self.reading("_TRL-M1", "_TRL-M2")))

    def test_blank_when_any_claim_has_no_request(self):
        self.claim("_TRL-M1", self.request)
        self.claim("_TRL-M2")

        self.assertIsNone(request_from_claims(self.reading("_TRL-M1", "_TRL-M2")))

    def test_blank_when_a_row_has_no_meter(self):
        self.claim("_TRL-M1", self.request)

        self.assertIsNone(request_from_claims(self.reading("_TRL-M1", None)))

    def test_a_request_of_the_same_customer_may_be_picked(self):
        check_request_customer(self.reading(request=self.second))

    def test_a_request_of_another_customer_is_refused(self):
        with self.assertRaises(frappe.ValidationError):
            check_request_customer(self.reading(request=self.foreign))

    def test_a_meter_of_another_customer_is_refused(self):
        self.claim("_TRL-M1", customer=self.other)

        with self.assertRaises(frappe.ValidationError):
            check_meters_of_customer(self.reading("_TRL-M1"))

    def test_a_meter_on_an_open_claim_is_refused(self):
        self.claim("_TRL-M1", status="Open")

        with self.assertRaises(frappe.ValidationError):
            check_meters_of_customer(self.reading("_TRL-M1"))

    def test_rows_without_a_meter_are_left_as_before(self):
        check_meters_of_customer(self.reading(None))


class TestCreateWarrantyClaim(RequestLinkCase):
    """Create > Warranty Claim: shown for a submitted request with a customer and a submitted Sales Order."""

    def submitted(self, request):
        # Only the state the button reads: submitting a request runs far more than this needs
        frappe.get_doc("Utility Service Request", request).db_set("docstatus", 1)
        return request

    def order(self, request, docstatus=1):
        order = frappe.new_doc("Sales Order")
        order.update({"customer": self.customer, "company": self.company, "utility_service_request": request})
        order.name = frappe.generate_hash(length=10)
        order.docstatus = docstatus
        order.db_insert()

    def properties(self, request, header=None, rows=()):
        doc = frappe.get_doc("Utility Service Request", request)
        if header:
            doc.db_set("utility_property", header)
        for name in rows:
            row = doc.append("requested_properties", {"utility_property": name})
            row.db_insert()

    def test_not_offered_for_a_draft_request(self):
        self.order(self.request)

        self.assertIsNone(warranty_claim_defaults(self.request))

    def test_not_offered_without_a_submitted_sales_order(self):
        self.submitted(self.request)
        self.order(self.request, docstatus=0)

        self.assertIsNone(warranty_claim_defaults(self.request))

    def test_offered_with_a_submitted_sales_order(self):
        self.order(self.submitted(self.request))

        defaults = warranty_claim_defaults(self.request)

        self.assertEqual(defaults["claims"], [])
        self.assertEqual(
            defaults["values"],
            {
                "customer": self.customer,
                "utility_property": None,
                "utility_service_request": self.request,
                "complaint_date": frappe.utils.today(),
            },
        )

    def test_the_property_comes_from_the_request_or_its_one_row(self):
        names = frappe.get_all("Utility Property", pluck="name", limit=2)
        self.order(self.submitted(self.request))
        self.order(self.submitted(self.second))
        self.properties(self.request, header=names[0])
        self.properties(self.second, rows=names[:1])

        self.assertEqual(warranty_claim_defaults(self.request)["values"]["utility_property"], names[0])
        self.assertEqual(warranty_claim_defaults(self.second)["values"]["utility_property"], names[0])

    def test_the_requests_own_property_comes_before_its_one_row(self):
        names = frappe.get_all("Utility Property", pluck="name", limit=2)
        self.order(self.submitted(self.request))
        self.properties(self.request, header=names[0], rows=names[1:])

        self.assertEqual(warranty_claim_defaults(self.request)["values"]["utility_property"], names[0])

    def test_no_property_with_several_property_rows(self):
        names = frappe.get_all("Utility Property", pluck="name", limit=2)
        self.order(self.submitted(self.request))
        self.properties(self.request, rows=names)

        self.assertIsNone(warranty_claim_defaults(self.request)["values"]["utility_property"])

    def test_existing_claims_are_listed_and_cancelled_ones_left_out(self):
        self.order(self.submitted(self.request))
        first = self.claim("_TRL-M1", self.request).name
        self.claim("_TRL-M2", self.request, status="Cancelled")

        self.assertEqual(warranty_claim_defaults(self.request)["claims"], [first])


class TestCreateBillStructureAssignment(RequestLinkCase):
    """Create > Bill Structure Assignment: on every saved, Closed claim with a customer and a serial number.

    The assignment already covering today, if any, is reported so the form can name it.
    """

    def assignment(self, start, end=None, utility_property=None, docstatus=1):
        # Only the state the check reads: submitting an assignment needs a structure and runs far more
        doc = frappe.new_doc("Utility Bill Structure Assignment")
        doc.update(
            {
                "customer": self.customer,
                "company": self.company,
                "property": utility_property,
                "utility_bill_structure": "_Test Structure",
                "start_date": start,
                "end_date": end,
                "docstatus": docstatus,
            }
        )
        doc.name = frappe.generate_hash(length=10)
        doc.db_insert()
        return doc.name

    def test_offered_on_a_saved_closed_claim_and_prefilled_unsaved(self):
        claim = self.claim("_TRL-M1")
        self.assertTrue(assignment_offered(claim))

        assignment = make_bill_structure_assignment(claim.name)

        self.assertTrue(assignment.is_new())
        self.assertEqual(
            (assignment.customer, assignment.company, assignment.property), (self.customer, self.company, None)
        )

    def test_the_claims_property_is_carried(self):
        unit = frappe.get_all("Utility Property", pluck="name", limit=1)[0]
        claim = self.claim("_TRL-M1")
        claim.db_set("utility_property", unit)

        self.assertEqual(make_bill_structure_assignment(claim.name).property, unit)

    def test_not_offered_on_an_open_or_unsaved_claim(self):
        self.assertFalse(assignment_offered(self.claim("_TRL-M1", status="Open")))
        self.assertFalse(assignment_offered(frappe.new_doc("Warranty Claim")))

    def test_not_offered_and_refused_without_a_serial_number(self):
        claim = self.claim("_TRL-M1")
        claim.db_set("serial_no", None)
        claim.reload()

        self.assertFalse(assignment_offered(claim))
        with self.assertRaises(frappe.ValidationError) as raised:
            make_bill_structure_assignment(claim.name)
        self.assertIn("Choose the Serial No first.", str(raised.exception))

    def test_the_saved_status_counts(self):
        claim = self.claim("_TRL-M1", status="Open")
        claim.status = "Closed"

        self.assertFalse(assignment_offered(claim))
        with self.assertRaises(frappe.ValidationError):
            make_bill_structure_assignment(claim.name)

    def test_offered_while_an_assignment_covers_today_and_it_is_reported(self):
        today = frappe.utils.today()
        covering = self.assignment(frappe.utils.add_days(today, -10), today)
        claim = self.claim("_TRL-M1")

        self.assertTrue(assignment_offered(claim))
        self.assertEqual(claim_covering_assignment(claim.name), covering)
        assignment = make_bill_structure_assignment(claim.name)
        self.assertTrue(assignment.is_new())
        self.assertEqual((assignment.customer, assignment.company), (self.customer, self.company))

    def test_none_reported_when_no_assignment_covers_today_in_its_scope(self):
        today = frappe.utils.today()
        unit = frappe.get_all("Utility Property", pluck="name", limit=1)[0]
        self.assignment(frappe.utils.add_days(today, -30), frappe.utils.add_days(today, -1))
        self.assignment(frappe.utils.add_days(today, 1))
        on_unit = self.assignment(today, utility_property=unit)
        self.assignment(today, docstatus=0)
        claim = self.claim("_TRL-M1")

        self.assertTrue(assignment_offered(claim))
        self.assertIsNone(claim_covering_assignment(claim.name))

        claim.db_set("utility_property", unit)
        self.assertEqual(claim_covering_assignment(claim.name), on_unit)

    def test_the_saved_claim_is_reported_on(self):
        today = frappe.utils.today()
        self.assignment(today)
        claim = self.claim("_TRL-M1", customer=self.other)

        self.assertIsNone(claim_covering_assignment(claim.name))


class TestRequestCreatesBillStructureAssignment(RequestLinkCase):
    """Create > Bill Structure Assignment on a request: under the same condition as Create > Warranty Claim."""

    submitted = TestCreateWarrantyClaim.submitted
    order = TestCreateWarrantyClaim.order
    properties = TestCreateWarrantyClaim.properties
    assignment = TestCreateBillStructureAssignment.assignment

    def test_not_offered_for_a_draft_request(self):
        self.order(self.request)

        self.assertIsNone(bill_structure_assignment_defaults(self.request))
        self.assertIsNone(warranty_claim_defaults(self.request))

    def test_not_offered_without_a_submitted_sales_order(self):
        self.submitted(self.request)
        self.assertIsNone(bill_structure_assignment_defaults(self.request))

        self.order(self.request, docstatus=0)
        self.assertIsNone(bill_structure_assignment_defaults(self.request))
        self.assertIsNone(warranty_claim_defaults(self.request))

    def test_offered_with_a_submitted_sales_order_and_prefilled(self):
        unit = frappe.get_all("Utility Property", pluck="name", limit=1)[0]
        self.order(self.submitted(self.request))
        self.properties(self.request, header=unit)

        defaults = bill_structure_assignment_defaults(self.request)

        self.assertIsNotNone(warranty_claim_defaults(self.request))
        self.assertEqual(
            defaults,
            {
                "claims": [],
                "covering": None,
                "values": {
                    "customer": self.customer,
                    "company": self.company,
                    "property": unit,
                    "utility_service_request": self.request,
                },
            },
        )

    def test_the_assignment_covering_today_is_reported(self):
        today = frappe.utils.today()
        self.order(self.submitted(self.request))
        covering = self.assignment(frappe.utils.add_days(today, -10))

        self.assertEqual(bill_structure_assignment_defaults(self.request)["covering"], covering)

    def test_no_claim_warning_until_a_claim_that_is_not_cancelled(self):
        self.order(self.submitted(self.request))
        self.claim("_TRL-M2", self.request, status="Cancelled")
        self.assertEqual(bill_structure_assignment_defaults(self.request)["claims"], [])

        first = self.claim("_TRL-M1", self.request).name
        self.assertEqual(bill_structure_assignment_defaults(self.request)["claims"], [first])

    def test_the_assignment_is_in_the_requests_connections(self):
        from frappe.desk.notifications import get_open_count

        name = self.assignment(frappe.utils.today())
        frappe.db.set_value("Utility Bill Structure Assignment", name, "utility_service_request", self.request)
        items = [i for group in frappe.get_meta("Utility Service Request").get_dashboard_data().transactions for i in group["items"]]

        self.assertIn("Utility Bill Structure Assignment", items)
        found = get_open_count("Utility Service Request", self.request, ["Utility Bill Structure Assignment"])
        self.assertEqual([d["count"] for d in found["count"]["external_links_found"]], [1])

    def test_a_request_of_another_customer_is_refused_on_the_assignment(self):
        assignment = frappe.get_doc(
            {
                "doctype": "Utility Bill Structure Assignment",
                "customer": self.customer,
                "company": self.company,
                "utility_service_request": self.foreign,
                "start_date": frappe.utils.today(),
            }
        )

        with self.assertRaises(frappe.ValidationError) as raised:
            assignment.validate()
        self.assertIn("does not belong to customer", str(raised.exception))


class TestExistingRecords(FrappeTestCase):
    """Existing records pass the checks, except readings whose claim local testing took away.

    A reading is skipped only when each of its meters that has no Closed claim
    of the reading's customer lost it in one of two ways: the customer's claim
    on the meter was reopened by a disconnection (Disconnection Request set),
    or that customer's Closed claim on the meter was deleted (a Deleted
    Document holds it). Any other reading is checked as before.
    """

    def deleted_closed_claims(self) -> set[tuple[str, str]]:
        """Return (customer, serial) of every deleted Closed claim."""
        found = set()
        for data in frappe.get_all(
            "Deleted Document", filters={"deleted_doctype": "Warranty Claim", "restored": 0}, pluck="data"
        ):
            claim = frappe.parse_json(data)
            if claim.get("status") == "Closed":
                found.add((claim.get("customer"), claim.get("serial_no")))
        return found

    def lost_claim_reason(self, reading, deleted) -> str | None:
        """Return why the reading's meters have no Closed claim, or ``None`` when that is not explained."""
        reasons = []
        for row in reading.items:
            if not row.meter_number or frappe.db.exists(
                "Warranty Claim", {"customer": reading.customer, "serial_no": row.meter_number, "status": "Closed"}
            ):
                continue
            reopened = frappe.get_all(
                "Warranty Claim",
                filters={
                    "customer": reading.customer,
                    "serial_no": row.meter_number,
                    "disconnection_request": ("is", "set"),
                },
                pluck="name",
            )
            if reopened:
                reasons.append(f"meter {row.meter_number}: claim {', '.join(reopened)} reopened by a disconnection")
            elif (reading.customer, row.meter_number) in deleted:
                reasons.append(f"meter {row.meter_number}: the customer's Closed claim was deleted")
            else:
                return None
        return "; ".join(reasons) or None

    def test_existing_readings_and_claims_pass_the_new_checks(self):
        deleted = self.deleted_closed_claims()
        for name in frappe.get_all("Meter Reading", filters={"docstatus": ("<", 2)}, pluck="name"):
            doc = frappe.get_doc("Meter Reading", name)
            with self.subTest(reading=name):
                # The request check does not depend on claims, so it runs for every reading
                check_request_customer(doc)
                reason = self.lost_claim_reason(doc, deleted)
                if reason:
                    self.skipTest(f"{name}: {reason}")
                check_meters_of_customer(doc)
        for name in frappe.get_all("Warranty Claim", pluck="name"):
            with self.subTest(claim=name):
                check_request_customer(frappe.get_doc("Warranty Claim", name))
