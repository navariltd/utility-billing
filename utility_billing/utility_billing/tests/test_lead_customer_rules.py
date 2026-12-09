"""Tests for the Customer and Lead rules of the Utility Service Request.

Territory and NRC/Passport No are required on Customer and Lead, on every save.
A request is made for a Customer or a Lead only, and takes its Territory and
NRC/Passport No from its party. Converting the lead fills the new customer's
from the lead, else from the request, and is refused when both lack them.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from utility_billing.utility_billing.doctype.utility_service_request.utility_service_request import make_customer
from utility_billing.utility_billing.tests import factories
from utility_billing.utility_billing.utils import disconnection
from utility_billing.utility_billing.utils.request_party import get_party_values, lead_customer

NRC = "nrc_or_passport_no"
OTHER_TERRITORY = "_Test Utility Territory Two"


class PartyCase(FrappeTestCase):
    def setUp(self):
        self.company = frappe.db.get_value("Company", {}, "name")
        self.territory = factories.ensure_territory()
        factories.ensure_territory(OTHER_TERRITORY)
        frappe.local.message_log = []

    def tearDown(self):
        frappe.db.rollback()

    def customer(self, name="_Test Rules Customer", **values):
        doc = {"doctype": "Customer", "customer_name": name, "customer_type": "Individual", **factories.party_details()}
        doc.update(values)
        return frappe.get_doc(doc).insert(ignore_permissions=True)

    def lead(self, name="_Test Rules Lead", **values):
        doc = {"doctype": "Lead", "first_name": name, **factories.party_details()}
        doc.update(values)
        return frappe.get_doc(doc).insert(ignore_permissions=True)

    def blank_lead(self, **blank):
        """A lead saved before the fields were required, with them blank."""
        lead = self.lead()
        frappe.db.set_value("Lead", lead.name, blank)
        return lead.name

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


class TestRequiredFields(PartyCase):
    def test_a_new_customer_is_refused_without_each_field(self):
        for field in ("territory", NRC):
            with self.subTest(field=field), self.assertRaises(frappe.MandatoryError):
                self.customer(**{field: None})

    def test_a_new_lead_is_refused_without_each_field(self):
        for field in ("territory", NRC):
            with self.subTest(field=field), self.assertRaises(frappe.MandatoryError):
                self.lead(**{field: None})

    def test_an_existing_customer_with_a_blank_field_is_refused_on_save(self):
        for field in ("territory", NRC):
            with self.subTest(field=field):
                customer = self.customer(f"_Test Rules Existing {field}")
                frappe.db.set_value("Customer", customer.name, field, None)
                customer.reload()
                customer.customer_details = "_Test edited"
                self.assertRaises(frappe.MandatoryError, customer.save)


class TestConversion(PartyCase):
    def test_the_leads_fields_reach_the_new_customer(self):
        lead = self.lead(territory=OTHER_TERRITORY, **{NRC: "_LEAD-NRC"})
        request = self.request("Lead", lead.name)

        customer = frappe.get_doc("Customer", make_customer(request.name))

        self.assertEqual((customer.territory, customer.get(NRC), customer.lead_name), (OTHER_TERRITORY, "_LEAD-NRC", lead.name))
        self.assertEqual(frappe.db.get_value("Lead", lead.name, "status"), "Converted")

    def test_an_old_lead_converts_once_its_fields_are_filled(self):
        lead = self.blank_lead(territory=None, **{NRC: None})
        request = self.request("Lead", lead)

        with self.assertRaises(frappe.ValidationError) as raised:
            make_customer(request.name)

        message = str(raised.exception)
        for part in ("Territory", "NRC/Passport No", lead, "on the lead, or on this request"):
            self.assertIn(part, message)
        self.assertFalse(frappe.db.exists("Customer", {"lead_name": lead}))

        frappe.db.set_value("Lead", lead, {"territory": self.territory, NRC: "_FILLED-NRC"})
        customer = frappe.get_doc("Customer", make_customer(request.name))
        self.assertEqual((customer.territory, customer.get(NRC)), (self.territory, "_FILLED-NRC"))

    def test_the_requests_fields_stand_in_for_the_leads(self):
        lead = self.blank_lead(**{NRC: None})
        request = self.request("Lead", lead, nrcpassport_no="_REQUEST-NRC")

        customer = frappe.get_doc("Customer", make_customer(request.name))

        self.assertEqual((customer.territory, customer.get(NRC)), (self.territory, "_REQUEST-NRC"))

    def test_the_message_names_only_the_missing_field(self):
        lead = self.blank_lead(territory=None)
        request = self.request("Lead", lead)

        with self.assertRaises(frappe.ValidationError) as raised:
            make_customer(request.name)

        self.assertIn("Territory", str(raised.exception))
        self.assertNotIn("NRC/Passport No", str(raised.exception))


class TestPartyType(PartyCase):
    def test_prospect_and_crm_deal_are_refused_on_a_new_request(self):
        for party_type in ("Prospect", "CRM Deal"):
            with self.subTest(party_type=party_type), self.assertRaises(frappe.ValidationError) as raised:
                self.request(party_type, "_Test Party")
            self.assertIn("Customer or a Lead", str(raised.exception))

    def test_an_old_request_still_saves(self):
        request = self.request("Customer", self.customer().name)
        frappe.db.set_value("Utility Service Request", request.name, "service_request_from", "Prospect")
        request = frappe.get_doc("Utility Service Request", request.name)
        request.flags.ignore_mandatory = True
        request.flags.ignore_links = True

        request.save(ignore_permissions=True)

        request.service_request_from = "CRM Deal"
        self.assertRaises(frappe.ValidationError, request.save, ignore_permissions=True)


class TestRequestFill(PartyCase):
    def test_filled_from_a_customer_over_what_was_typed(self):
        customer = self.customer(territory=OTHER_TERRITORY, **{NRC: "_CUSTOMER-NRC"})

        request = self.request("Customer", customer.name, territory=self.territory, nrcpassport_no="_TYPED")

        self.assertEqual((request.territory, request.nrcpassport_no), (OTHER_TERRITORY, "_CUSTOMER-NRC"))
        self.assertEqual(get_party_values("Customer", customer.name), {"territory": OTHER_TERRITORY, "nrcpassport_no": "_CUSTOMER-NRC"})

    def test_filled_from_a_lead(self):
        lead = self.lead(territory=OTHER_TERRITORY, **{NRC: "_LEAD-NRC"})

        request = self.request("Lead", lead.name)

        self.assertEqual((request.territory, request.nrcpassport_no), (OTHER_TERRITORY, "_LEAD-NRC"))

    def test_a_blank_party_value_keeps_what_staff_typed(self):
        lead = self.blank_lead(**{NRC: None})

        request = self.request("Lead", lead, nrcpassport_no="_TYPED")

        self.assertEqual((request.territory, request.nrcpassport_no), (self.territory, "_TYPED"))
        self.assertEqual(get_party_values("Lead", lead)["nrcpassport_no"], None)


class TestUnaffected(PartyCase):
    def test_the_status_is_still_written_for_a_customer_with_blank_fields(self):
        if not disconnection.has_status_field():
            self.skipTest("Customer has no custom_status field on this site")
        customer = self.customer()
        frappe.db.set_value("Customer", customer.name, {"territory": None, NRC: None})

        self.assertTrue(disconnection.set_disconnected(customer.name, "_Test Request"))

        self.assertEqual(frappe.db.get_value("Customer", customer.name, "custom_status"), "Disconnected")

    def test_the_status_hook_still_refuses_disconnected_by_hand(self):
        if not disconnection.has_status_field():
            self.skipTest("Customer has no custom_status field on this site")
        customer = self.customer()
        customer.custom_status = "Disconnected"

        with patch.object(disconnection, "disconnection_request_type", return_value="Disconnection"):
            with self.assertRaises(frappe.ValidationError) as raised:
                customer.save(ignore_permissions=True)

        self.assertIn("cannot be set to Disconnected by hand", str(raised.exception))


class TestLeadCustomerShown(PartyCase):
    """The customer a request's lead became, shown on the request and in its Connections."""

    def test_the_customer_set_at_conversion(self):
        request = self.request("Lead", self.lead().name)
        self.assertIsNone(lead_customer(request.name))

        customer = make_customer(request.name)

        self.assertEqual(frappe.db.get_value("Utility Service Request", request.name, "customer"), customer)
        self.assertEqual(lead_customer(request.name), customer)

    def test_a_customer_found_through_the_lead(self):
        lead = self.lead()
        request = self.request("Lead", lead.name)
        converted = self.customer("_Test Rules Lead Customer", lead_name=lead.name)

        self.assertFalse(frappe.db.get_value("Utility Service Request", request.name, "customer"))
        self.assertEqual(lead_customer(request.name), converted.name)

    def test_nothing_for_a_customer_request(self):
        customer = self.customer()
        self.assertIsNone(lead_customer(self.request("Customer", customer.name).name))

    def test_details_show_the_customer_the_lead_became(self):
        lead = self.lead()
        request = self.request("Lead", lead.name)
        details = frappe.get_doc("Utility Service Request", request.name).as_dict()
        self.assertIsNone(details.lead_customer)
        self.assertIsNone(details.lead_customer_name)

        converted = self.customer("_Test Rules Lead Customer", lead_name=lead.name)
        details = frappe.get_doc("Utility Service Request", request.name).as_dict()

        self.assertEqual(details.lead_customer, converted.name)
        self.assertEqual(details.lead_customer_name, converted.customer_name)
        self.assertFalse(frappe.db.has_column("Utility Service Request", "lead_customer"))

    def test_details_show_nothing_for_a_customer_request(self):
        customer = self.customer()
        details = frappe.get_doc("Utility Service Request", self.request("Customer", customer.name).name).as_dict()

        self.assertIsNone(details.lead_customer)
        self.assertIsNone(details.lead_customer_name)

    def test_customer_is_in_the_connections_through_the_requests_customer(self):
        from frappe.desk.notifications import get_open_count

        request = self.request("Lead", self.lead().name)
        customer = make_customer(request.name)
        data = frappe.get_meta("Utility Service Request").get_dashboard_data()

        self.assertEqual(data.internal_links.get("Customer"), "customer")
        self.assertIn("Customer", [item for group in data.transactions for item in group["items"]])
        found = get_open_count("Utility Service Request", request.name, ["Customer"])["count"]["internal_links_found"]
        self.assertEqual([(d["doctype"], d["count"], d["names"]) for d in found], [("Customer", 1, [customer])])
