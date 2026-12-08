"""Bulk Bill Structure Assignment: one customer level assignment per ticked customer.

Each assignment goes through the normal insert and submit of Utility Bill
Structure Assignment, so its own checks and hooks run. The tool never replaces
an assignment and never creates an overlap.
"""

import frappe
from frappe import _
from frappe.model import default_fields
from frappe.model.document import Document
from frappe.query_builder.functions import Count
from frappe.utils import formatdate, getdate

from utility_billing.utility_billing.doctype.utility_bill_structure_assignment.utility_bill_structure_assignment import (
	DOCTYPE as ASSIGNMENT_DOCTYPE,
)
from utility_billing.utility_billing.doctype.utility_bill_structure_assignment.utility_bill_structure_assignment import (
	overlapping_assignments,
)

ROW_LIMIT = 500
INLINE_LIMIT = 30
QUICK_FILTERS = ("territory", "customer_group", "customer_type")
CUSTOMER_FIELDS = ["name", "customer_name", "territory", "customer_group"]
RESULT_EVENT = "completed_bulk_bill_structure_assignment"
SAVEPOINT = "bulk_bill_structure_assignment"


def replaced_assignment(overlaps: list, start_date) -> str | None:
	"""Return the assignment that saving a new one from ``start_date`` would replace, or ``None``.

	That is the only overlap the assignment's validate accepts without a
	Previous Assignment: exactly one, started earlier and still open ended.

	Args:
		overlaps: Result of ``overlapping_assignments``.
		start_date: Start Date of the new assignment.
	"""
	if len(overlaps) != 1:
		return None
	other = overlaps[0]
	if other.end_date or getdate(other.start_date) >= getdate(start_date):
		return None
	return other.name


class BulkBillStructureAssignment(Document):
	@frappe.whitelist()
	def get_customers(self, advanced_filters: list | None = None) -> dict:
		"""Return up to ``ROW_LIMIT`` enabled customers matching the filters, with their assignments.

		Args:
			advanced_filters: ``[field, condition, value]`` triples on Customer.
		"""
		frappe.has_permission(self.doctype, "write", throw=True)
		result = {"customers": [], "total": 0, "limit": ROW_LIMIT}
		company = self.get("utility_bill_structure") and frappe.db.get_value(
			"Utility Bill Structure", self.utility_bill_structure, "company"
		)
		if not company or not self.get("start_date"):
			return result

		filters = self.customer_filters(advanced_filters)
		result["total"] = frappe.qb.get_query(
			"Customer", fields=[Count("*")], filters=filters, ignore_permissions=False
		).run()[0][0]
		rows = frappe.qb.get_query(
			"Customer",
			fields=CUSTOMER_FIELDS,
			filters=filters,
			order_by="name asc",
			limit=ROW_LIMIT,
			ignore_permissions=False,
		).run(as_dict=True)

		assignments = self.customer_assignments(company, [row.name for row in rows])
		result["customers"] = [
			{
				"customer": row.name,
				"customer_name": row.customer_name,
				"territory": row.territory,
				"customer_group": row.customer_group,
				"assignments": assignments.get(row.name, []),
			}
			for row in rows
		]
		return result

	def customer_filters(self, advanced_filters: list | None) -> list:
		"""Return the quick and advanced filters, with disabled customers left out."""
		meta = frappe.get_meta("Customer")
		filters = [["disabled", "=", 0]]
		filters += [[field, "=", self.get(field)] for field in QUICK_FILTERS if self.get(field)]
		for row in advanced_filters or []:
			if not isinstance(row, list | tuple) or len(row) != 3:
				frappe.throw(_("Each advanced filter needs a field, a condition and a value."))
			if not (meta.has_field(row[0]) or row[0] in default_fields):
				frappe.throw(_("Customer has no field {0}.").format(frappe.bold(row[0])))
			filters.append(list(row))
		return filters

	def customer_assignments(self, company: str, customers: list) -> dict:
		"""Return each customer's submitted customer level assignments covering or after the Start Date."""
		if not customers:
			return {}
		start = getdate(self.start_date)
		found = {}
		for row in frappe.get_all(
			ASSIGNMENT_DOCTYPE,
			filters={"customer": ("in", customers), "company": company, "docstatus": 1},
			fields=["name", "customer", "property", "utility_bill_structure", "start_date", "end_date"],
			order_by="start_date asc",
		):
			if row.property or (row.end_date and getdate(row.end_date) < start):
				continue
			found.setdefault(row.customer, []).append(
				{
					"name": row.name,
					"utility_bill_structure": row.utility_bill_structure,
					"start_date": row.start_date,
					"end_date": row.end_date,
					"later": getdate(row.start_date) > start,
				}
			)
		return found

	@frappe.whitelist(methods=["POST"])
	def bulk_assign(self, customers: list) -> dict:
		"""Create and submit an assignment for each customer, inline for a few, else in the background.

		Args:
			customers: Customer names.
		"""
		self.check_assign_permission()
		self.validate_header()
		customers = list(dict.fromkeys(customer for customer in customers or [] if customer))
		if not customers:
			frappe.throw(_("Select at least one customer."), title=_("No Customers Selected"))

		if len(customers) <= INLINE_LIMIT:
			return self.assign(customers)

		frappe.enqueue(self.assign, timeout=3000, customers=customers, notify=True)
		return {"queued": True, "count": len(customers)}

	def check_assign_permission(self) -> None:
		frappe.has_permission(self.doctype, "write", throw=True)
		for ptype in ("create", "submit"):
			frappe.has_permission(ASSIGNMENT_DOCTYPE, ptype, throw=True)

	def validate_header(self) -> None:
		"""Check the header and set Company from the Bill Structure."""
		for field in ("utility_bill_structure", "start_date"):
			if not self.get(field):
				frappe.throw(
					_("{0} is required").format(_(self.meta.get_label(field))), title=_("Missing Field")
				)

		structure = frappe.get_doc("Utility Bill Structure", self.utility_bill_structure)
		if structure.docstatus != 1:
			frappe.throw(_("Select a submitted Bill Structure."))
		if not structure.company:
			frappe.throw(_("Bill Structure {0} has no Company.").format(frappe.bold(structure.name)))
		self.company = structure.company

		start = getdate(self.start_date)
		if self.get("end_date") and getdate(self.end_date) < start:
			frappe.throw(_("End Date must be on or after Start Date."))
		if structure.start_date and start < getdate(structure.start_date):
			frappe.throw(
				_("Bill Structure {0} starts on {1}. Choose a Start Date on or after it.").format(
					frappe.bold(structure.name), formatdate(structure.start_date)
				),
				title=_("Start Date Outside Bill Structure"),
			)
		if structure.end_date and start > getdate(structure.end_date):
			frappe.throw(
				_("Bill Structure {0} ends on {1}. Choose a Start Date on or before it.").format(
					frappe.bold(structure.name), formatdate(structure.end_date)
				),
				title=_("Start Date Outside Bill Structure"),
			)

	def assign(self, customers: list, notify: bool = False) -> dict:
		"""Assign each customer in turn and return what was created, skipped and failed."""
		result = {"created": [], "skipped": [], "failed": []}
		for count, customer in enumerate(customers, 1):
			self.assign_customer(customer, result)
			if notify:
				frappe.publish_progress(count * 100 / len(customers), title=_("Assigning Bill Structure..."))

		frappe.clear_messages()
		if notify:
			frappe.publish_realtime(RESULT_EVENT, message=result, user=frappe.session.user, after_commit=True)
		return result

	def assign_customer(self, customer: str, result: dict) -> None:
		overlaps = overlapping_assignments(customer, self.company, None, self.start_date, self.end_date)
		replaced = replaced_assignment(overlaps, self.start_date)
		if replaced:
			result["skipped"].append({"customer": customer, "reason": self.replacement_reason(replaced)})
			return

		frappe.db.savepoint(SAVEPOINT)
		try:
			assignment = frappe.get_doc(
				{
					"doctype": ASSIGNMENT_DOCTYPE,
					"customer": customer,
					"company": self.company,
					"utility_bill_structure": self.utility_bill_structure,
					"start_date": self.start_date,
					"end_date": self.get("end_date") or None,
				}
			).insert()
			if assignment.get("previous_assignment"):
				frappe.db.rollback(save_point=SAVEPOINT)
				result["skipped"].append(
					{"customer": customer, "reason": self.replacement_reason(assignment.previous_assignment)}
				)
				return
			assignment.submit()
		except frappe.ValidationError as error:
			frappe.db.rollback(save_point=SAVEPOINT)
			if overlaps:
				result["skipped"].append({"customer": customer, "reason": str(error)})
			else:
				self.record_failure(customer, error, result)
		except Exception as error:
			frappe.db.rollback(save_point=SAVEPOINT)
			self.record_failure(customer, error, result)
		else:
			result["created"].append({"customer": customer, "assignment": assignment.name})

	@staticmethod
	def replacement_reason(assignment: str) -> str:
		return _(
			"Assignment {0} started earlier and is still open, so a new one would replace it. "
			"Use Change Bill Structure on {0} instead."
		).format(assignment)

	@staticmethod
	def record_failure(customer: str, error: Exception, result: dict) -> None:
		frappe.log_error(
			title=_("Bulk Bill Structure Assignment failed for customer {0}").format(customer),
			reference_doctype=ASSIGNMENT_DOCTYPE,
		)
		result["failed"].append({"customer": customer, "message": str(error) or error.__class__.__name__})
