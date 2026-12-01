"""A Quotation made from a Utility Service Request stays out of the pipeline.

Its party and request link do not change once it is saved, and ERPNext's own
routes from it (Create > Sales Order, Get Items From > Quotation on an order or
invoice, and the lead conversion they run) are refused: its Sales Order is made
from the request. Items, quantities, rates, validity, terms, Lost and Cancel
are ERPNext's as before.
"""

import frappe
from erpnext.selling.doctype.quotation import quotation as erpnext_quotation
from frappe import _

REQUEST_FIELD = "utility_service_request"
FIXED_FIELDS = ("quotation_to", "party_name", REQUEST_FIELD)


def before_validate(doc, method=None) -> None:
    """Refuse a changed party or request link on a saved quotation that carries a request.

    Before ERPNext's validate, which would otherwise fail first on a party of
    the wrong type.
    """
    if doc.is_new():
        return

    before = doc.get_doc_before_save()
    request = (before and before.get(REQUEST_FIELD)) or doc.get(REQUEST_FIELD)
    if not request:
        return

    for field in FIXED_FIELDS:
        if doc.has_value_changed(field):
            frappe.throw(
                _("{0} cannot change on a Quotation made from Utility Service Request {1}.").format(
                    _(doc.meta.get_label(field)), request
                ),
                title=_("Quotation from a Request"),
            )


def check_not_from_request(source_name: str) -> None:
    """Refuse ERPNext's routes from a quotation that carries a request."""
    request = frappe.db.get_value("Quotation", source_name, REQUEST_FIELD)
    if request:
        frappe.throw(
            _("Create the Sales Order from Utility Service Request {0}.").format(request),
            title=_("Quotation from a Request"),
        )


@frappe.whitelist()
def make_sales_order(source_name: str, target_doc=None, args=None):
    """ERPNext's ``make_sales_order``, refused for a quotation that carries a request.

    Registered in ``override_whitelisted_methods``.
    """
    check_not_from_request(source_name)
    return erpnext_quotation.make_sales_order(source_name, target_doc, args)


@frappe.whitelist()
def make_sales_invoice(source_name: str, target_doc=None, args=None):
    """ERPNext's ``make_sales_invoice``, refused for a quotation that carries a request.

    Registered in ``override_whitelisted_methods``.
    """
    check_not_from_request(source_name)
    return erpnext_quotation.make_sales_invoice(source_name, target_doc, args)
