"""The name of the party shown on a Utility Service Request.

Customer Name shows the customer's name on a Customer request, as soon as the
party is chosen; Lead Name shows the lead's name on a Lead request.
"""

import frappe


def set_request_party_names(doc, method=None) -> None:
    """Fill Customer Name or Lead Name from the request's party.

    Args:
        doc: ``Utility Service Request`` document.
    """
    if not doc.party_name:
        return

    if doc.service_request_from == "Customer":
        doc.customer_name = frappe.db.get_value("Customer", doc.party_name, "customer_name")
        doc.lead_name = None
    elif doc.service_request_from == "Lead":
        lead = frappe.db.get_value("Lead", doc.party_name, ["lead_name", "company_name"], as_dict=True) or {}
        doc.lead_name = lead.get("lead_name") or lead.get("company_name")
