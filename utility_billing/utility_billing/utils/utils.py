import frappe
from frappe.model.document import Document


READING_LINE_FIELDS = (
	"item_code",
	"meter_number",
	"uom",
	"stock_uom",
	"qty",
	"current_reading",
	"previous_reading",
	"consumption",
)


def sync_meter_readings(
	doc: Document,
	items_field: str = "items",
	target_field: str = "meter_readings",
) -> None:
	"""
	Sync the meter_readings table of a Sales Order / Invoice with the lines of the
	Meter Readings its items reference: one row per reading line, keyed by the
	reading and its line, with or without a meter number. Rows the sync did not
	build are kept.
	"""
	readings = list(
		dict.fromkeys(item.meter_reading for item in doc.get(items_field) or [] if item.get("meter_reading"))
	)
	if not readings:
		return

	lines = {}
	for name in readings:
		if not frappe.db.exists("Meter Reading", name):
			frappe.throw(f"Meter Reading {name} does not exist")
		for line in frappe.get_doc("Meter Reading", name).items:
			lines[(name, line.name)] = {
				"meter_reading": name,
				"meter_reading_item": line.name,
				**{field: line.get(field) for field in READING_LINE_FIELDS},
			}

	rows = doc.get(target_field) or []
	keyed = {(row.meter_reading, row.meter_reading_item): row for row in rows if row.get("meter_reading_item")}
	unkeyed = [row for row in rows if not row.get("meter_reading_item") and row.get("meter_reading") in readings]

	for key, values in lines.items():
		row = keyed.get(key)
		if not row:
			row = next(
				(
					candidate
					for candidate in unkeyed
					if candidate.meter_reading == values["meter_reading"]
					and candidate.item_code == values["item_code"]
					and (candidate.meter_number or None) == (values["meter_number"] or None)
				),
				None,
			)
			if row:
				unkeyed.remove(row)
			else:
				row = doc.append(target_field, {})
		row.update(values)

	stale = [
		row
		for row in doc.get(target_field)
		if row.get("meter_reading_item") and (row.meter_reading, row.meter_reading_item) not in lines
	]
	if stale:
		doc.set(target_field, [row for row in doc.get(target_field) if row not in stale])
		for idx, row in enumerate(doc.get(target_field), 1):
			row.idx = idx


@frappe.whitelist()
def get_active_leases_for_customer(customer):
	if not customer:
		return []

	warranty_claims = frappe.get_all(
		"Warranty Claim",
		filters={
			"customer": customer,
		},
		fields=["utility_property"],
		distinct=True,
	)

	return list({claim.utility_property for claim in warranty_claims if claim.utility_property})


@frappe.whitelist()
def get_serial_numbers_from_warranty_claims(customer, utility_property=None):
	"""
	Fetch serial numbers from closed Warranty Claims for the given customer
	where utility_property matches the given one OR is not set.
	"""

	filters = {
		"customer": customer,
		"status": "Closed",
	}

	or_filters = [{"utility_property": ["is", "not set"]}]

	if utility_property:
		or_filters.insert(0, {"utility_property": utility_property})

	claims = frappe.get_all(
		"Warranty Claim",
		filters=filters,
		or_filters=or_filters,
		fields=["serial_no"],
	)

	serial_set = set()

	for claim in claims:
		if claim.get("serial_no"):
			for serial in claim["serial_no"].split("\n"):
				serial = serial.strip()
				if serial:
					serial_set.add(serial)

	return sorted(serial_set)
