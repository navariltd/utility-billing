"""Territory and accounting dimensions carried onto documents made from a request.

A Sales Order or Sales Invoice made from a Utility Service Request takes the
request's Territory and accounting dimensions (Utility Property, and Territory
once it is a dimension) where its own are blank: the header from the request,
then each row from the header. Values already set are never replaced.
"""

import frappe
from erpnext.accounts.doctype.accounting_dimension.accounting_dimension import get_accounting_dimensions


def dimension_fields() -> list[str]:
    """Return Territory and the fieldnames of the enabled accounting dimensions."""
    return list(dict.fromkeys(["territory", *get_accounting_dimensions()]))


def fill_dimensions(doc, source=None) -> None:
    """Fill the blank Territory and dimensions of ``doc``, header then rows.

    Args:
        doc: Document to fill, such as a ``Sales Order`` or ``Sales Invoice``.
        source: Document or ``Utility Service Request`` name the header blanks
            come from. Without one only the rows are filled, from the header.
    """
    if isinstance(source, str):
        source = frappe.get_doc("Utility Service Request", source)

    fields = dimension_fields()
    if source:
        for field in fields:
            if doc.meta.has_field(field) and not doc.get(field) and source.get(field):
                doc.set(field, source.get(field))

    for row in doc.get("items") or []:
        for field in fields:
            if row.meta.has_field(field) and not row.get(field) and doc.get(field):
                row.set(field, doc.get(field))
