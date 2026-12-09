"""The party of a Utility Service Request: a Customer or a Lead.

A request is made for a Customer or a Lead. Its Territory and NRC/Passport No
come from the party when the party has them; otherwise staff fill them on the
request, and converting the lead uses them. A lead becomes a customer only
through the request's make_customer.
"""

import frappe
from frappe import _

REQUEST_DOCTYPE = "Utility Service Request"
PARTY_TYPES = ("Customer", "Lead")
NRC_FIELD = "nrc_or_passport_no"

# Party field -> request field
PARTY_FIELDS = {"territory": "territory", NRC_FIELD: "nrcpassport_no"}


def validate_party_type(doc) -> None:
    """Refuse a Service Request From other than Customer or Lead.

    Only for a new request or a changed Service Request From, so older
    requests still save.
    """
    if not (doc.is_new() or doc.has_value_changed("service_request_from")):
        return
    if doc.service_request_from not in PARTY_TYPES:
        frappe.throw(
            _("A Utility Service Request can only be made for a Customer or a Lead, not a {0}.").format(
                _(doc.service_request_from)
            ),
            title=_("Customer or Lead Only"),
        )


def party_values(doctype: str | None, name: str | None) -> dict:
    """Return the party's Territory and NRC/Passport No, blank when the party lacks them."""
    if doctype not in PARTY_TYPES or not name:
        return {}

    fields = [field for field in PARTY_FIELDS if frappe.get_meta(doctype).has_field(field)]
    return frappe.db.get_value(doctype, name, fields, as_dict=True) or {}


def fill_from_party(doc) -> None:
    """Fill the request's Territory and NRC/Passport No from its party when it has them."""
    values = party_values(doc.service_request_from, doc.party_name)
    for party_field, request_field in PARTY_FIELDS.items():
        if values.get(party_field):
            doc.set(request_field, values[party_field])


@frappe.whitelist()
def get_party_values(service_request_from: str, party_name: str) -> dict:
    """Return the party's Territory and NRC/Passport No for the request form.

    Returns:
        ``{"territory": ..., "nrcpassport_no": ...}`` in the request's field names.
    """
    if service_request_from not in PARTY_TYPES:
        return {}
    frappe.has_permission(service_request_from, "read", party_name, throw=True)

    values = party_values(service_request_from, party_name)
    return {request_field: values.get(party_field) for party_field, request_field in PARTY_FIELDS.items()}


def customer_from_lead(request):
    """Create the customer of a request's lead, the lead's ERPNext conversion with the request's fallbacks.

    The lead's Territory and NRC/Passport No reach the customer through the
    ERPNext mapper; a value the lead lacks is taken from the request.

    Args:
        request: ``Utility Service Request`` document for a Lead.

    Returns:
        The new ``Customer``.
    """
    from erpnext.crm.doctype.lead.lead import _make_customer

    customer = _make_customer(request.party_name, ignore_permissions=True)
    missing = []
    for party_field, request_field in PARTY_FIELDS.items():
        if not customer.get(party_field):
            customer.set(party_field, request.get(request_field))
        if not customer.get(party_field):
            missing.append(request.meta.get_label(request_field))

    if missing:
        frappe.throw(
            _(
                "Lead {0} cannot become a customer without {1}. Fill it on the lead, or on this request, then try again."
            ).format(request.party_name, _(" and ").join(missing)),
            title=_("Lead Details Missing"),
        )

    customer.flags.ignore_permissions = True
    customer.insert()
    return customer


@frappe.whitelist()
def lead_customer(request: str) -> str | None:
    """Return the customer a Lead request's lead became, or ``None``.

    The request's own Customer, set when it was submitted, else the customer
    made from the lead some other way.

    Args:
        request: ``Utility Service Request`` name.
    """
    doc = frappe.get_doc(REQUEST_DOCTYPE, request)
    doc.check_permission("read")
    return converted_customer(doc)


def converted_customer(request) -> str | None:
    """Return the customer a Lead request's lead became, or ``None``.

    Args:
        request: ``Utility Service Request`` document.
    """
    if request.service_request_from != "Lead" or not request.party_name:
        return None
    return request.customer or frappe.db.get_value("Customer", {"lead_name": request.party_name}, "name")
