"""Create > Sales Order on a request that has quotations.

The request's dialog lists its quotations and offers the order from an Open or
Partially Ordered one, else the usual route from the request. A draft must be
submitted first; a Lost, Expired or Cancelled quotation is never mapped, so it
keeps its status and the order is made from the request. A chosen quotation's
lines open in the request's item dialog, and the rows sent back are matched to
the quotation on the server. The order is mapped by ERPNext's internal
``_make_sales_order``: the whitelisted route is refused for a quotation that
carries a request.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, today

from utility_billing.utility_billing.utils.request_dimensions import dimension_fields, fill_dimensions

REQUEST_DOCTYPE = "Utility Service Request"
ORDERABLE = ("Open", "Partially Ordered")
CLOSED = ("Lost", "Expired", "Cancelled")


def quotation_status(quotation) -> str:
    """Return the quotation's status, Expired once past its validity.

    ERPNext marks a quotation Expired only when its daily job runs, so an Open
    or Partially Ordered one past its Valid Till is taken as Expired here.
    """
    if quotation.docstatus == 0:
        return "Draft"
    if quotation.docstatus == 2:
        return "Cancelled"
    if (
        quotation.status in ORDERABLE
        and quotation.valid_till
        and getdate(quotation.valid_till) < getdate(today())
    ):
        return "Expired"
    return quotation.status


def refusal(quotation, request) -> str | None:
    """Return why an order cannot be mapped from the quotation, or ``None`` when it can."""
    status = quotation_status(quotation)
    if quotation.get("utility_service_request") != request.name:
        return _("Quotation {0} is not from Utility Service Request {1}.").format(quotation.name, request.name)
    if status == "Draft":
        return _("Submit the quotation first.")
    if status in CLOSED:
        return _("Quotation {0} is {1}. Create the Sales Order from the request instead.").format(
            quotation.name, _(status)
        )
    if status not in ORDERABLE:
        return _("Quotation {0} is already {1}.").format(quotation.name, _(status))
    if quotation.quotation_to != "Customer" or quotation.party_name != request.customer:
        return _("Quotation {0} is not to the request's customer {1}.").format(quotation.name, request.customer)
    return None


@frappe.whitelist()
def request_quotations(request: str) -> list[dict]:
    """Return the request's quotations for the Create > Sales Order dialog.

    Each carries its status (Expired once past validity), total, validity, and
    ``note``: why no order can be mapped from it, blank when one can.
    """
    request = frappe.get_doc(REQUEST_DOCTYPE, request)
    request.check_permission("read")

    quotations = frappe.get_all(
        "Quotation",
        filters={"utility_service_request": request.name},
        fields=[
            "name",
            "status",
            "docstatus",
            "grand_total",
            "currency",
            "valid_till",
            "quotation_to",
            "party_name",
            "utility_service_request",
        ],
        order_by="creation",
    )
    for quotation in quotations:
        quotation.note = refusal(quotation, request)
        quotation.status = quotation_status(quotation)
    return quotations


def checked_quotation(request: str, quotation: str):
    """Return the request and quotation once an order may be mapped from it, else refuse."""
    usr = frappe.get_doc(REQUEST_DOCTYPE, request)
    usr.check_permission("read")
    source = frappe.get_doc("Quotation", quotation)
    source.check_permission("read")

    reason = refusal(source, usr)
    if reason:
        frappe.throw(reason, title=_("Cannot Create Sales Order"))
    return usr, source


def default_warehouse(item_code: str, company: str) -> str | None:
    """Return the warehouse a new row of a stock item gets, as ERPNext picks it, else ``None``.

    The item's defaults for the company (then its Item Group's and Brand's),
    then the company's Default Warehouse. A service item gets none.
    """
    from erpnext.stock.get_item_details import get_default_warehouse

    if not frappe.get_cached_value("Item", item_code, "is_stock_item"):
        return None
    return get_default_warehouse(item_code, company) or frappe.get_cached_value(
        "Company", company, "default_warehouse"
    )


def mapped_order(source):
    """Return ERPNext's unsaved Sales Order for the quotation, stock rows given a default warehouse."""
    from erpnext.selling.doctype.quotation.quotation import _make_sales_order

    order = _make_sales_order(source.name)
    for row in order.items:
        if not row.warehouse:
            row.warehouse = default_warehouse(row.item_code, order.company)
    return order


@frappe.whitelist()
def quotation_order_rows(request: str, quotation: str) -> dict:
    """Return the quotation's lines left to order, for the request's item dialog.

    Each line carries its ``quotation_item`` so the order can be matched back
    to the quotation, and a stock line a default warehouse when one is set.
    ``same_rate`` is set when Selling Settings keep the quotation's rate.
    """
    usr, source = checked_quotation(request, quotation)
    order = mapped_order(source)
    delivery_date = add_days(today(), 7)
    return {
        "name": source.name,
        "total": source.total,
        "currency": source.currency,
        "company": source.company,
        "same_rate": cint(frappe.db.get_single_value("Selling Settings", "maintain_same_sales_rate")),
        "rows": [
            {
                "item_code": row.item_code,
                "item_name": row.item_name,
                "description": row.description,
                "qty": row.qty,
                "uom": row.uom,
                "stock_uom": row.stock_uom,
                "conversion_factor": row.conversion_factor,
                "rate": row.rate,
                "amount": row.amount,
                "warehouse": row.warehouse,
                "utility_property": row.get("utility_property"),
                "delivery_date": delivery_date,
                "prevdoc_docname": row.prevdoc_docname,
                "quotation_item": row.quotation_item,
            }
            for row in order.items
        ],
    }


def apply_rows(order, items, quotation: str) -> None:
    """Keep the order rows the dialog sent back, with their edits, in the dialog's order.

    A row is matched to the quotation by its ``quotation_item`` and must keep
    the quotation's item, with a quantity above zero and no more than is left
    to order. Only quantity, rate, warehouse, delivery date and Utility Property
    are taken from the dialog; the item, unit and quotation link stay the
    server's. Lines left out of the dialog are not ordered.
    """
    mapped = {row.quotation_item: row for row in order.items}
    kept = []
    for idx, item in enumerate(items, 1):
        row = mapped.pop(item.get("quotation_item"), None)
        if not row:
            frappe.throw(
                _("Row {0}: {1} is not a line left to order on Quotation {2}.").format(
                    idx, item.get("item_code"), quotation
                ),
                title=_("Cannot Create Sales Order"),
            )
        if item.get("item_code") != row.item_code:
            frappe.throw(
                _("Row {0}: the item must stay {1}, as on Quotation {2}.").format(idx, row.item_code, quotation),
                title=_("Cannot Create Sales Order"),
            )
        qty = flt(item.get("qty"))
        if qty <= 0 or qty > flt(row.qty):
            frappe.throw(
                _("Row {0}: the quantity of {1} must be above zero and at most the {2} left on Quotation {3}.").format(
                    idx, row.item_code, row.qty, quotation
                ),
                title=_("Cannot Create Sales Order"),
            )

        row.qty = qty
        row.stock_qty = qty * flt(row.conversion_factor or 1)
        if item.get("rate") is not None:
            row.rate = flt(item.get("rate"))
        for field in ("warehouse", "delivery_date", "utility_property"):
            if item.get(field):
                row.set(field, item.get(field))
        kept.append(row)

    order.set("items", kept)


@frappe.whitelist()
def make_sales_order_from_quotation(
    request: str,
    quotation: str,
    items: list | str | None = None,
    transaction_date: str | None = None,
    enable_auto_repeat: str | None = None,
    adjustment_rule: str | None = None,
    property: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> str:
    """Insert a draft Sales Order mapped from a quotation of the request and return its name.

    The order takes what the quotation carries except its payment terms, with
    the request link and a delivery date a week out. ``items`` are the rows
    from the request's item dialog (see ``apply_rows``); without them every
    line left to order is taken as it is. The dialog's Property, when given,
    is the order's; blank Territory and Utility Property are then filled from
    the request, header then rows. Auto Repeat works as in the request's own
    dialog.

    Args:
        request: ``Utility Service Request`` name.
        quotation: ``Quotation`` name, made from the request.
        items: Rows from ``quotation_order_rows`` as edited in the dialog.
        transaction_date, enable_auto_repeat, adjustment_rule, property,
        start_date, end_date: As for ``create_sales_order_doc``.
    """
    from utility_billing.utility_billing.doctype.utility_service_request.utility_service_request import (
        _get_common_doc_details,
        _handle_auto_repeat,
    )

    usr, source = checked_quotation(request, quotation)
    _, property_line, transaction_date, start_date, end_date = _get_common_doc_details(
        request, property, transaction_date or today(), start_date, end_date
    )

    order = mapped_order(source)
    if items is not None:
        apply_rows(order, frappe.parse_json(items) if isinstance(items, str) else items, source.name)
    if not order.items:
        frappe.throw(_("Keep at least one line of Quotation {0}.").format(source.name))

    order.transaction_date = transaction_date
    order.delivery_date = add_days(transaction_date, 7)
    for row in order.items:
        row.delivery_date = row.delivery_date or order.delivery_date
    order.utility_service_request = usr.name
    # The dialog's Property is the order's; it does not change a unit already on a row
    if property:
        order.utility_property = property
    # ERPNext fills a blank Territory from the customer while mapping; the request comes first
    for field in dimension_fields():
        if field == "utility_property" and property:
            continue
        if not source.get(field) and order.meta.has_field(field) and usr.get(field):
            order.set(field, usr.get(field))
    fill_dimensions(order, usr)
    order.insert()

    _handle_auto_repeat(order, usr, property_line, enable_auto_repeat, adjustment_rule, start_date, end_date)
    return order.name
