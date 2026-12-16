# Copyright (c) 2024, Navari and contributors
# For license information, please see license.txt
import frappe
from erpnext.controllers.accounts_controller import AccountsController
from frappe.model.document import Document
from frappe.query_builder import DocType
from frappe.utils import flt, nowdate
from pypika import Order

from ...utils.create_meter_reading_rates import create_meter_reading_rates
from ...utils.disconnection import check_reading_customer
from ...utils.previous_reading import check_reading_not_lower, previous_reading
from ...utils.request_dimensions import fill_dimensions
from ...utils.request_link import check_meters_of_customer, check_request_customer, request_from_claims


class MeterReading(Document):
	def validate(self):
		check_reading_customer(self)
		set_row_warehouses(self)
		from ...utils.structure_billing import set_assignment_for_date
		set_assignment_for_date(self)
		check_meters_of_customer(self)
		if not self.get("utility_service_request"):
			self.utility_service_request = request_from_claims(self)
		check_request_customer(self)
		for item in self.items:
			self.validate_item_readings(item)
		create_meter_reading_rates(self, self.price_list, self.date)

	def on_submit(self):
		from ...utils.structure_billing import check_monthly_duplicate
		check_monthly_duplicate(self)
		settings = frappe.get_single("Utility Billing Settings")
		if not self.rates or len(self.rates) == 0:
			frappe.throw(frappe._("Cannot submit Meter Reading. No rates available."))
		existing_sales_order = frappe.db.exists(
			{
				"doctype": "Sales Order Meter Reading",
				"parenttype": "Sales Order",
				"meter_reading": self.name,
			}
		)
		if not existing_sales_order:
			if settings.sales_order_creation_state == "Draft":
				sales_order = create_sales_order(self)
			else:
				sales_order = create_sales_order(self)
				sales_order.submit()

	def validate_item_readings(self, item):
		"""Validate readings for each item."""
		if item.current_reading is None:
			frappe.throw(frappe._(f"Current reading is required for item: {item.item_code}"))

		item.previous_reading, claim = previous_reading(self, item)
		check_reading_not_lower(self, item, claim)
		item.consumption = item.current_reading - item.previous_reading


def set_row_warehouses(reading) -> None:
	"""Give rows without a warehouse the header Warehouse, as Stock Entry does.

	Rows with their own warehouse keep it, and a reading without a header
	Warehouse is left as it is.
	"""
	if not reading.get("warehouse"):
		return

	for row in reading.items:
		if not row.warehouse:
			row.warehouse = reading.warehouse


def create_sales_order(meter_reading):
	"""Create a Sales Order based on the Meter Reading."""
	sales_order = frappe.get_doc(
		{
			"doctype": "Sales Order",
			"customer": meter_reading.customer,
			"company": meter_reading.company,
			"meter_readings": [],
			"items": [],
			"order_type": "Sales",
			"selling_price_list": meter_reading.price_list,
			"ignore_pricing_rule": int(bool(meter_reading.get("bill_structure_assignment"))),
		}
	)

	accounting_dimensions = frappe.get_all("Accounting Dimension", pluck="document_type")
	for dim in accounting_dimensions:
		dim_field = frappe.scrub(dim)
		if hasattr(meter_reading, dim_field):
			setattr(sales_order, dim_field, getattr(meter_reading, dim_field))

	for field in ["project", "cost_center"]:
		if hasattr(meter_reading, field):
			setattr(sales_order, field, getattr(meter_reading, field))

	# The reading's property and request; the rest of the blanks from the request
	if not sales_order.get("utility_property"):
		sales_order.utility_property = meter_reading.get("property")
	sales_order.utility_service_request = meter_reading.get("utility_service_request")

	for rate in meter_reading.rates:
		rate_dict = rate.as_dict()
		rate_dict["delivery_date"] = nowdate()
		rate_dict["meter_reading"] = meter_reading.name
		sales_order.append("items", rate_dict)

	for i in meter_reading.items:
		prev_reading = get_previous_invoice_reading(i.item_code, meter_reading.customer, i.meter_number)
		sales_order.append(
			"meter_readings",
			{
				"item_code": i.item_code,
				"meter_number": i.meter_number,
				"meter_reading": meter_reading.name,
				"meter_reading_item": i.name,
				"uom": i.uom,
				"stock_uom": i.stock_uom,
				"qty": 1,
				"current_reading": i.current_reading,
				"previous_reading": i.previous_reading,
				"consumption": i.consumption,
				"warehouse": i.warehouse,
			},
		)

	fill_dimensions(sales_order, sales_order.utility_service_request)
	sales_order.insert()
	AccountsController.append_taxes_from_item_tax_template(sales_order)
	sales_order.save()
	if meter_reading.get("bill_structure_assignment"):
		if len(sales_order.items) != len(meter_reading.rates):
			frappe.throw(frappe._("Sales Order items must match the calculated bill lines."))
		for calculated, line in zip(meter_reading.rates, sales_order.items):
			if flt(calculated.amount, line.precision("amount")) != flt(line.amount, line.precision("amount")):
				frappe.throw(frappe._("The unit rate rounding changed the charge for {0}. Check the tier quantities and rates.").format(line.item_code))

	return sales_order


@frappe.whitelist()
def get_previous_invoice_reading(item_code, customer, meter_number=None):
	"""Fetch the latest reading for the specified customer, item, and optional meter number."""

	SalesInvoiceMeterReading = DocType("Sales Invoice Meter Reading")
	SalesInvoice = DocType("Sales Invoice")

	query = (
		frappe.qb.from_(SalesInvoiceMeterReading)
		.join(SalesInvoice)
		.on(SalesInvoice.name == SalesInvoiceMeterReading.parent)
		.select(SalesInvoiceMeterReading.current_reading)
		.where(SalesInvoice.customer == customer)
		.where(SalesInvoiceMeterReading.item_code == item_code)
		.where(SalesInvoice.docstatus == 1)
	)

	if meter_number:
		query = query.where(SalesInvoiceMeterReading.meter_number == meter_number)
	else:
		query = query.where(SalesInvoiceMeterReading.meter_number.isnull())

	query = query.orderby(SalesInvoiceMeterReading.creation, order=Order.desc)
	result = query.limit(1).run()

	return result[0][0] if result else 0


@frappe.whitelist()
def get_customer_details(customer):
	"""Fetch all customer details, including the default price list and other fields."""

	customer_doc = frappe.get_doc("Customer", customer)

	if not customer_doc.default_price_list:
		customer_doc.default_price_list = frappe.db.get_value(
			"Customer Group", customer_doc.customer_group, "default_price_list"
		)

	return customer_doc.as_dict()
