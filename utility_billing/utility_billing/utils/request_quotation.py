"""Create > Quotation on a Utility Service Request.

A saved request that is not cancelled offers a draft Quotation, before and
after submit. A request whose Issue Type is ticked "Quotation after BOM" offers
it only once its BOM is complete. The quotation goes to the request's Customer,
or else its Lead, with the request's items, rates, price list, currency,
company, Territory and Utility Property; staff edit and submit it themselves.
A request may have several quotations.
"""

import frappe
from frappe import _
from frappe.utils import today

from utility_billing.utility_billing.utils.price_list import sales_order_price_list
from utility_billing.utility_billing.utils.request_dimensions import fill_dimensions

REQUEST_DOCTYPE = "Utility Service Request"
BOM_COMPLETED = "BOM Completed"


def needs_bom(request) -> bool:
    """Return whether the request's Issue Type is ticked "Quotation after BOM"."""
    return bool(request.request_type and frappe.db.get_value("Issue Type", request.request_type, "quotation_after_bom"))


def quotation_offered(request) -> bool:
    """Return whether Create > Quotation is offered on a request.

    For a saved request that is not cancelled, once its BOM is complete when
    its Issue Type is ticked "Quotation after BOM".
    """
    if request.is_new() or request.docstatus == 2:
        return False
    return not needs_bom(request) or request.request_status == BOM_COMPLETED


@frappe.whitelist()
def make_quotation(source_name: str) -> str:
    """Create a draft Quotation from a request and return its name.

    Args:
        source_name: ``Utility Service Request`` name.
    """
    from utility_billing.utility_billing.doctype.utility_service_request.utility_service_request import (
        update_request_status,
    )

    request = frappe.get_doc(REQUEST_DOCTYPE, source_name)
    request.check_permission("read")
    # The BOM may have changed since the form was loaded
    request.request_status = update_request_status(request.name)
    if not quotation_offered(request):
        if needs_bom(request) and request.docstatus != 2:
            frappe.throw(
                _("Complete the BOM of Utility Service Request {0} first.").format(request.name),
                title=_("Cannot Create Quotation"),
            )
        frappe.throw(
            _("A Quotation is offered for a saved Utility Service Request that is not cancelled."),
            title=_("Cannot Create Quotation"),
        )

    quotation = frappe.new_doc("Quotation")
    quotation.update(
        {
            "quotation_to": "Customer" if request.customer else request.service_request_from,
            "party_name": request.customer or request.party_name,
            "company": request.company,
            "transaction_date": today(),
            "utility_service_request": request.name,
            "utility_property": request.get("utility_property") or single_property(request),
        }
    )
    # As for the request's Sales Order: the customer's, its group's, then Selling Settings'
    quotation.selling_price_list = request.price_list or sales_order_price_list(request.customer)
    if request.currency:
        quotation.currency = request.currency

    for row in request.items:
        if not row.item_code:
            continue
        values = {
            "item_code": row.item_code,
            "qty": row.qty or 1,
            "uom": row.uom,
            "warehouse": row.warehouse,
            "utility_property": row.get("utility_property"),
        }
        # A blank rate is left to the price list
        if row.rate:
            values["rate"] = row.rate
        quotation.append("items", values)

    fill_dimensions(quotation, request)
    quotation.insert()
    return quotation.name


def single_property(request) -> str | None:
    """Return the request's one property row's property, or ``None``."""
    properties = {row.utility_property for row in request.requested_properties if row.utility_property}
    return next(iter(properties)) if len(properties) == 1 else None


def repoint_lead_quotations(request, customer: str) -> None:
    """Move the request's quotations still on its Lead to the customer.

    ERPNext moves a converted lead's quotations when the customer is inserted,
    but only those the converting user may write, and not at all when the
    lead's customer already existed.

    Args:
        request: ``Utility Service Request`` document for a Lead.
        customer: The lead's customer.
    """
    if request.service_request_from != "Lead" or not request.party_name:
        return

    frappe.db.set_value(
        "Quotation",
        {"utility_service_request": request.name, "quotation_to": "Lead", "party_name": request.party_name},
        {"quotation_to": "Customer", "party_name": customer},
    )
