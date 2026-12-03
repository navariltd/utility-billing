"""Tests for the request's own Utility Property.

It sits on the Details tab under the party fields, is optional, offers units
only and shows only its label. The pre-fills that read it are tested in
test_request_link, test_site_survey and test_disconnection.
"""

import frappe
from frappe.tests.utils import FrappeTestCase


class TestRequestProperty(FrappeTestCase):
    def setUp(self):
        self.meta = frappe.get_meta("Utility Service Request")

    def test_one_field_under_the_party_fields(self):
        fields = [df.fieldname for df in self.meta.fields]

        self.assertEqual(fields.count("utility_property"), 1)
        start = fields.index("service_request_from")
        self.assertEqual(
            fields[start : start + 5],
            ["service_request_from", "party_name", "customer_name", "lead_name", "utility_property"],
        )

    def test_optional_with_units_only_and_no_description(self):
        field = self.meta.get_field("utility_property")

        self.assertFalse(field.reqd)
        self.assertEqual(frappe.parse_json(field.link_filters), [["Utility Property", "is_group", "=", 0]])
        self.assertFalse(field.description)
