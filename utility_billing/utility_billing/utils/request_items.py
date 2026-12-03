"""The items a Utility Service Request may hold, by its Utility Request Type.

An Issue Type may list items in its Items table. A request of that type then
offers only those items in its Items picker and refuses, on save, a row added
with any other item. An Issue Type that lists none leaves both open.

Rows that are not picked by hand are left alone: a property's service item
(the row carries its Utility Property) and the items of the request's Bill
Structure. Rows already on the request when it was last saved, or on the
request it amends, are kept, so existing requests save as before.
"""

import frappe
from frappe import _

ITEM_TABLE_DOCTYPE = "Issue Type Item"
ITEM_TABLE_FIELD = "utility_items"
STRUCTURE_ITEM_DOCTYPE = "Utility Bill Structure Item"


def allowed_items(request_type: str | None) -> list[str]:
    """Return the items the Issue Type lists, or ``[]`` when it lists none."""
    if not request_type or not frappe.get_meta("Issue Type").has_field(ITEM_TABLE_FIELD):
        return []
    return frappe.get_all(
        ITEM_TABLE_DOCTYPE,
        filters={"parenttype": "Issue Type", "parent": request_type, "parentfield": ITEM_TABLE_FIELD},
        pluck="item_code",
        distinct=True,
    )


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def request_item_query(doctype, txt, searchfield, start, page_len, filters):
    """Search the utility items a request's Items table may hold, by its Utility Request Type."""
    filters = filters or {}
    conditions = {"is_sales_item": 1, "is_utility_item": 1, "has_variants": 0, "disabled": 0}
    allowed = allowed_items(filters.get("request_type"))
    if allowed:
        conditions["name"] = ("in", allowed)

    return frappe.get_list(
        "Item",
        filters=conditions,
        or_filters={"name": ("like", f"%{txt}%"), "item_name": ("like", f"%{txt}%")} if txt else None,
        fields=["name", "item_name"],
        order_by="name",
        limit_start=start,
        limit_page_length=page_len,
        as_list=True,
    )


def check_request_items(doc) -> None:
    """Refuse a row added with an item the request's Utility Request Type does not list.

    Args:
        doc: ``Utility Service Request`` document.
    """
    allowed = set(allowed_items(doc.get("request_type")))
    if not allowed:
        return

    kept = set(earlier_items(doc))
    if doc.get("utility_bill_structure"):
        kept.update(
            frappe.get_all(
                STRUCTURE_ITEM_DOCTYPE, filters={"parent": doc.utility_bill_structure}, pluck="item"
            )
        )

    for row in doc.get("items") or []:
        if not row.item_code or row.get("utility_property") or row.item_code in allowed | kept:
            continue
        frappe.throw(
            _(
                "Item {0} in row {1} is not one of the items of Utility Request Type {2}. "
                "Pick one of its items, or add the item to that Issue Type."
            ).format(frappe.bold(row.item_code), row.idx, frappe.bold(doc.request_type)),
            title=_("Item Not Allowed"),
        )


def earlier_items(doc) -> list[str]:
    """Return the items the request held when last saved, or that the request it amends held."""
    before = doc.get_doc_before_save()
    if before:
        return [row.item_code for row in before.get("items") or []]
    if doc.get("amended_from"):
        return frappe.get_all(
            "Utility Service Request Item",
            filters={"parenttype": "Utility Service Request", "parent": doc.amended_from},
            pluck="item_code",
        )
    return []
