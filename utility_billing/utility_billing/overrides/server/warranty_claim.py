import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import escape_html
from frappe.utils.html_utils import clean_html

from ...utils.request_link import check_request_customer


def validate(doc: Document, method: str) -> None:
	check_request_customer(doc)
	check_meter_not_held(doc)
	drop_meter_in_stock_warning(doc)


def drop_meter_in_stock_warning(doc: Document) -> None:
	"""Remove ERPNext's "Check Serial No" warning that the meter is still in stock.

	Meters are installed without a stock delivery, so a meter still in a
	warehouse is normal here. ERPNext's validate has already run, so only that
	exact message is taken out of the message log; its warning that the meter
	was delivered to another customer, and every other message, are kept.
	"""
	title = _("Check Serial No")
	if not any(message.get("title") == title for message in frappe.local.message_log):
		return

	serial = frappe.db.get_value("Serial No", doc.serial_no, ["customer", "warehouse"], as_dict=True)
	if not serial or serial.customer or not serial.warehouse:
		return

	in_stock = clean_html(
		_("Serial No {0} is still in stock in Warehouse {1} and was not delivered to a customer.").format(
			frappe.bold(escape_html(doc.serial_no)), frappe.bold(escape_html(serial.warehouse))
		)
	)
	frappe.local.message_log = [
		message
		for message in frappe.local.message_log
		if not (message.get("title") == title and message.get("message") == in_stock)
	]


def check_meter_not_held(doc: Document) -> None:
	"""Refuse to close a claim while its meter is on another customer's Closed claim.

	Only when the claim becomes Closed, or its serial or customer changes while
	Closed: existing records already have meters on several Closed claims.
	"""
	if doc.status != "Closed" or not doc.serial_no:
		return
	if not any(doc.has_value_changed(field) for field in ("status", "serial_no", "customer")):
		return

	other = frappe.db.get_value(
		"Warranty Claim",
		{
			"serial_no": doc.serial_no,
			"status": "Closed",
			"customer": ("!=", doc.customer),
			"name": ("!=", doc.name),
		},
		["name", "customer"],
		as_dict=True,
		order_by="creation desc",
	)
	if other:
		frappe.throw(
			_(
				"Meter {0} is still on Closed Warranty Claim {1} of customer {2}. "
				"Disconnect it there, which reopens that claim, before closing this one."
			).format(doc.serial_no, other.name, other.customer),
			title=_("Meter Installed Elsewhere"),
		)
