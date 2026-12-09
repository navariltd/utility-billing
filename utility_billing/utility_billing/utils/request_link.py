"""The Utility Service Request link on Warranty Claims and Meter Readings.

The link is optional. A request picked by hand must belong to the claim's or
reading's customer. A reading takes its request from the Closed claims of its
meters, only when every meter row's claims point to one request; it is never
guessed from the customer alone. A Closed claim offers a new Bill Structure
Assignment, and names the one already covering today before opening another.
"""

import frappe
from frappe import _
from frappe.utils import getdate, today

from utility_billing.utility_billing.utils.utility_item_classifier import USR_DOCTYPE, USR_PROPERTY_DOCTYPE

REQUEST_FIELD = "utility_service_request"
CLAIM_DOCTYPE = "Warranty Claim"


def check_request_customer(doc) -> None:
    """Refuse a request that does not belong to the document's customer.

    Args:
        doc: ``Warranty Claim`` or ``Meter Reading`` document.
    """
    request = doc.get(REQUEST_FIELD)
    if not request:
        return

    if frappe.db.get_value(USR_DOCTYPE, request, "customer") != doc.get("customer"):
        frappe.throw(
            _("Utility Service Request {0} does not belong to customer {1}.").format(request, doc.get("customer")),
            title=_("Wrong Utility Service Request"),
        )


def check_meters_of_customer(doc) -> None:
    """Refuse a reading whose meters are not on a Closed Warranty Claim of its customer.

    Rows without a meter are left as they are.

    Args:
        doc: ``Meter Reading`` document.
    """
    for row in doc.items:
        if row.meter_number and not frappe.db.exists(
            CLAIM_DOCTYPE, {"customer": doc.customer, "serial_no": row.meter_number, "status": "Closed"}
        ):
            frappe.throw(
                _("Meter {0} in row {1} is not on a Closed Warranty Claim of customer {2}.").format(
                    row.meter_number, row.idx, doc.customer
                ),
                title=_("Meter of Another Customer"),
            )


def request_from_claims(doc) -> str | None:
    """Return the request every meter row's Closed claims point to, or ``None``.

    ``None`` when a row has no meter, a claim has no request, or the claims
    point to different requests.

    Args:
        doc: ``Meter Reading`` document.
    """
    requests = set()
    for row in doc.items:
        if not row.meter_number:
            return None
        requests.update(
            frappe.get_all(
                CLAIM_DOCTYPE,
                filters={"customer": doc.customer, "serial_no": row.meter_number, "status": "Closed"},
                pluck=REQUEST_FIELD,
            )
        )

    if len(requests) != 1 or None in requests or "" in requests:
        return None

    return requests.pop()


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def customer_request_query(doctype, txt, searchfield, start, page_len, filters):
    """Search the customer's requests, limited to those of a property when one is given."""
    customer = filters.get("customer")
    if not customer:
        return []

    request = frappe.qb.DocType(USR_DOCTYPE)
    row = frappe.qb.DocType(USR_PROPERTY_DOCTYPE)
    query = (
        frappe.qb.from_(request)
        .select(request.name, request.customer_name)
        .where(request.customer == customer)
        .where(request.docstatus < 2)
        .where(request.name.like(f"%{txt}%"))
        .orderby(request.name, order=frappe.qb.desc)
        .limit(page_len)
        .offset(start)
    )

    utility_property = filters.get("utility_property")
    if utility_property:
        listed = frappe.qb.from_(row).select(row.parent).where(row.parenttype == USR_DOCTYPE).where(
            row.utility_property == utility_property
        )
        query = query.where((request.utility_property == utility_property) | request.name.isin(listed))

    return query.run()


def has_submitted_order(request) -> bool:
    """Return whether a request offers Create > Warranty Claim and Create > Bill Structure Assignment.

    For a submitted request with a customer and a submitted Sales Order linked
    to it through ``Sales Order.utility_service_request``.

    Args:
        request: ``Utility Service Request`` document.
    """
    return bool(
        request.docstatus == 1
        and request.customer
        and frappe.db.exists("Sales Order", {REQUEST_FIELD: request.name, "docstatus": 1})
    )


def request_claims(utility_service_request: str) -> list[str]:
    """Return the request's Warranty Claims that are not Cancelled, oldest first.

    Args:
        utility_service_request: ``Utility Service Request`` name.
    """
    return frappe.get_all(
        CLAIM_DOCTYPE,
        filters={REQUEST_FIELD: utility_service_request, "status": ("!=", "Cancelled")},
        pluck="name",
        order_by="creation",
    )


@frappe.whitelist()
def warranty_claim_defaults(utility_service_request: str) -> dict | None:
    """Return what Create > Warranty Claim on a request needs, or ``None`` when it is not offered.

    Offered for a submitted request with a customer and a submitted Sales Order
    linked to it through ``Sales Order.utility_service_request``. The property
    is prefilled from the request's own, else from its one property row; with
    several property rows the user picks it.

    Args:
        utility_service_request: ``Utility Service Request`` name.

    Returns:
        ``{"claims": [...], "values": {...}}``: the request's Warranty Claims
        that are not Cancelled, and the new claim's values.
    """
    request = frappe.get_doc(USR_DOCTYPE, utility_service_request)
    request.check_permission("read")
    if not has_submitted_order(request):
        return None

    properties = {row.utility_property for row in request.requested_properties if row.utility_property}
    return {
        "claims": request_claims(request.name),
        "values": {
            "customer": request.customer,
            "utility_property": request.get("utility_property")
            or (next(iter(properties)) if len(properties) == 1 else None),
            REQUEST_FIELD: request.name,
            "complaint_date": today(),
        },
    }


ASSIGNMENT_DOCTYPE = "Utility Bill Structure Assignment"


def covering_assignment(customer: str, company: str | None, utility_property: str | None, date=None) -> str | None:
    """Return the submitted assignment covering ``date`` (today by default), or ``None``.

    Scoped as the assignment's overlap check is: the same customer and company,
    and the same property, a blank property matching only a blank one.
    """
    date = getdate(date or today())
    for assignment in frappe.get_all(
        ASSIGNMENT_DOCTYPE,
        filters={"customer": customer, "company": company, "docstatus": 1},
        fields=["name", "property", "start_date", "end_date"],
    ):
        if (assignment.property or "") != (utility_property or ""):
            continue
        if getdate(assignment.start_date) <= date and (not assignment.end_date or date <= getdate(assignment.end_date)):
            return assignment.name
    return None


def assignment_offered(claim) -> bool:
    """Return whether Create > Bill Structure Assignment is offered on a Warranty Claim.

    For a saved claim that is Closed in the database, with a customer and a
    serial number. An assignment already covering today does not stop it: the
    form names that assignment and asks before opening another.
    """
    return bool(
        not claim.is_new()
        and frappe.db.get_value(CLAIM_DOCTYPE, claim.name, "status") == "Closed"
        and claim.customer
        and claim.serial_no
    )


@frappe.whitelist()
def claim_covering_assignment(source_name: str) -> str | None:
    """Return the submitted assignment covering today for a saved claim's customer, company and property.

    Args:
        source_name: ``Warranty Claim`` name.
    """
    claim = frappe.get_doc(CLAIM_DOCTYPE, source_name)
    claim.check_permission("read")
    if not claim.customer:
        return None
    return covering_assignment(claim.customer, claim.company, claim.get("utility_property"))


@frappe.whitelist()
def make_bill_structure_assignment(source_name: str):
    """Return an unsaved Bill Structure Assignment for the customer of a Warranty Claim.

    Prefilled with the claim's customer, company and property; the user picks
    the Bill Structure and the dates. The assignment's own checks still refuse
    one that overlaps another.

    Args:
        source_name: ``Warranty Claim`` name.
    """
    claim = frappe.get_doc(CLAIM_DOCTYPE, source_name)
    claim.check_permission("read")
    if not claim.serial_no:
        frappe.throw(_("Choose the Serial No first."), title=_("Cannot Create Bill Structure Assignment"))
    if not assignment_offered(claim):
        frappe.throw(
            _("A Bill Structure Assignment is offered for a saved, Closed Warranty Claim with a customer."),
            title=_("Cannot Create Bill Structure Assignment"),
        )

    assignment = frappe.new_doc(ASSIGNMENT_DOCTYPE)
    assignment.update(
        {"customer": claim.customer, "company": claim.company, "property": claim.get("utility_property")}
    )
    return assignment


@frappe.whitelist()
def bill_structure_assignment_defaults(utility_service_request: str) -> dict | None:
    """Return what Create > Bill Structure Assignment on a request needs, or ``None`` when it is not offered.

    Offered under the same condition as Create > Warranty Claim. The new
    assignment takes the request's customer, company and Utility Property;
    staff choose the Bill Structure and the dates.

    Args:
        utility_service_request: ``Utility Service Request`` name.

    Returns:
        ``{"claims": [...], "covering": ..., "values": {...}}``: the request's
        Warranty Claims that are not Cancelled, the submitted assignment already
        covering today for that customer, company and property, or ``None``,
        and the new assignment's values.
    """
    request = frappe.get_doc(USR_DOCTYPE, utility_service_request)
    request.check_permission("read")
    if not has_submitted_order(request):
        return None

    values = {
        "customer": request.customer,
        "company": request.company,
        "property": request.get("utility_property"),
        REQUEST_FIELD: request.name,
    }
    return {
        "claims": request_claims(request.name),
        "covering": covering_assignment(values["customer"], values["company"], values["property"]),
        "values": values,
    }
