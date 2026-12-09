"""Bulk Bill Structure Assignment: one customer level assignment per ticked customer.

Each assignment goes through the normal insert and submit of Utility Bill
Structure Assignment, so its own checks and hooks run. Create new assignments
never replaces or overlaps one. Replace current assignments replaces only
what the assignment form would replace: one earlier, open ended assignment,
which submit then ends the day before the new one starts.
"""

import frappe
from frappe import _
from frappe.model import default_fields
from frappe.model.document import Document
from frappe.query_builder.functions import Count
from frappe.utils import add_days, escape_html, formatdate, getdate

from utility_billing.utility_billing.doctype.utility_bill_structure_assignment.utility_bill_structure_assignment import (
	DOCTYPE as ASSIGNMENT_DOCTYPE,
)
from utility_billing.utility_billing.doctype.utility_bill_structure_assignment.utility_bill_structure_assignment import (
	overlapping_assignments,
	period_overlaps,
)

ROW_LIMIT = 500
INLINE_LIMIT = 30
NEW = "Create new assignments"
REPLACE = "Replace current assignments"
QUICK_FILTERS = {
	"customer": "name",
	"territory": "territory",
	"customer_group": "customer_group",
	"customer_type": "customer_type",
}
CUSTOMER_FIELDS = ["name", "customer_name", "territory", "customer_group"]
ASSIGNMENT_FIELDS = ["name", "customer", "property", "utility_bill_structure", "start_date", "end_date"]
RESULT_EVENT = "completed_bulk_bill_structure_assignment"
SAVEPOINT = "bulk_bill_structure_assignment"


def no_company_message() -> str:
	return _("This Bill Structure has no Company, so it cannot be assigned.")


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
	def mode(self) -> str:
		return REPLACE if self.get("assign_to") == REPLACE else NEW

	@frappe.whitelist()
	def get_customers(self, advanced_filters: list | None = None) -> dict:
		"""Return up to ``ROW_LIMIT`` enabled customers the chosen mode can assign, with their assignments.

		Create new assignments lists customers with no overlapping assignment; Replace
		current assignments lists those whose only overlap is the one it would
		replace. Customers with any other overlap are counted as hidden.

		Args:
			advanced_filters: ``[field, condition, value]`` triples on Customer.
		"""
		frappe.has_permission(self.doctype, "write", throw=True)
		result = {"customers": [], "total": 0, "limit": ROW_LIMIT, "hidden": 0, "replaceable": 0, "message": None}
		if not self.get("utility_bill_structure") or not self.get("start_date"):
			return result
		company = frappe.db.get_value("Utility Bill Structure", self.utility_bill_structure, "company")
		if not company:
			result["message"] = no_company_message()
			return result

		overlaps = self.overlaps_by_customer(company)
		replaceable = {
			customer: rows[0] for customer, rows in overlaps.items() if replaced_assignment(rows, self.start_date)
		}
		blocked = [customer for customer in overlaps if customer not in replaceable]

		filters = self.customer_filters(advanced_filters)
		if self.mode() == REPLACE:
			listed = [*filters, ["name", "in", list(replaceable) or [""]]]
		else:
			listed = [*filters, ["name", "not in", list(overlaps)]] if overlaps else filters
			if replaceable:
				result["replaceable"] = self.count_customers([*filters, ["name", "in", list(replaceable)]])
		if blocked:
			result["hidden"] = self.count_customers([*filters, ["name", "in", blocked]])

		result["total"] = self.count_customers(listed)
		rows = frappe.qb.get_query(
			"Customer",
			fields=CUSTOMER_FIELDS,
			filters=listed,
			order_by="name asc",
			limit=ROW_LIMIT,
			ignore_permissions=False,
		).run(as_dict=True)

		if self.mode() == REPLACE:
			current = {row.name: self.replacement_details(replaceable[row.name]) for row in rows}
		else:
			current = self.ended_assignments(company, [row.name for row in rows])
		result["customers"] = [
			{
				"customer": row.name,
				"customer_name": row.customer_name,
				"territory": row.territory,
				"customer_group": row.customer_group,
				"current": current.get(row.name),
			}
			for row in rows
		]
		return result

	def customer_filters(self, advanced_filters: list | None) -> list:
		"""Return the quick and advanced filters, with disabled customers left out."""
		meta = frappe.get_meta("Customer")
		filters = [["disabled", "=", 0]]
		filters += [[column, "=", self.get(field)] for field, column in QUICK_FILTERS.items() if self.get(field)]
		for row in advanced_filters or []:
			if not isinstance(row, list | tuple) or len(row) != 3:
				frappe.throw(_("Each advanced filter needs a field, a condition and a value."))
			if not (meta.has_field(row[0]) or row[0] in default_fields):
				frappe.throw(_("Customer has no field {0}.").format(frappe.bold(row[0])))
			filters.append(list(row))
		return filters

	@staticmethod
	def count_customers(filters: list) -> int:
		return frappe.qb.get_query(
			"Customer", fields=[Count("*")], filters=filters, ignore_permissions=False
		).run()[0][0]

	def overlaps_by_customer(self, company: str) -> dict:
		"""Return each customer's submitted customer level assignments that overlap Start Date to End Date."""
		found = {}
		for row in frappe.get_all(
			ASSIGNMENT_DOCTYPE,
			filters={"company": company, "docstatus": 1},
			fields=ASSIGNMENT_FIELDS,
			order_by="start_date asc",
		):
			if period_overlaps(row, None, self.start_date, self.get("end_date")):
				found.setdefault(row.customer, []).append(row)
		return found

	def replacement_details(self, row) -> dict:
		return {
			"name": row.name,
			"utility_bill_structure": row.utility_bill_structure,
			"start_date": row.start_date,
			"end_date": add_days(self.start_date, -1),
			"replaced": True,
		}

	def ended_assignments(self, company: str, customers: list) -> dict:
		"""Return each customer's most recent customer level assignment that ended before the Start Date."""
		if not customers:
			return {}
		found = {}
		for row in frappe.get_all(
			ASSIGNMENT_DOCTYPE,
			filters={
				"customer": ("in", customers),
				"company": company,
				"docstatus": 1,
				"end_date": ("<", self.start_date),
			},
			fields=ASSIGNMENT_FIELDS,
			order_by="end_date desc",
		):
			if not row.property and row.customer not in found:
				found[row.customer] = {
					"name": row.name,
					"utility_bill_structure": row.utility_bill_structure,
					"start_date": row.start_date,
					"end_date": row.end_date,
					"replaced": False,
				}
		return found

	@frappe.whitelist()
	def confirmation_message(self, count: int) -> str:
		"""Return the question asked before assigning ``count`` customers, after checking the header."""
		self.check_assign_permission()
		self.validate_header()
		values = {
			"mode": _(self.mode()),
			"structure": frappe.bold(escape_html(self.utility_bill_structure)),
			"start": formatdate(self.start_date),
			"count": int(count),
		}
		if self.mode() == REPLACE:
			return _(
				"{mode}: Bill Structure {structure} from {start} for {count} customers. "
				"Their current assignments will end on {end}. Continue?"
			).format(end=formatdate(add_days(self.start_date, -1)), **values)
		return _("{mode}: Bill Structure {structure} from {start} for {count} customers. Continue?").format(**values)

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
			frappe.throw(no_company_message())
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
		"""Assign each customer in turn and return what was created, replaced, skipped and failed."""
		result = {"created": [], "replaced": [], "skipped": [], "failed": []}
		for count, customer in enumerate(customers, 1):
			self.assign_customer(customer, result)
			if notify:
				frappe.publish_progress(count * 100 / len(customers), title=_("Assigning Bill Structure..."))

		frappe.clear_messages()
		if notify:
			frappe.publish_realtime(RESULT_EVENT, message=result, user=frappe.session.user, after_commit=True)
		return result

	def assign_customer(self, customer: str, result: dict) -> None:
		replacing = self.mode() == REPLACE
		overlaps = overlapping_assignments(customer, self.company, None, self.start_date, self.get("end_date"))
		if not replacing:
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
			previous = assignment.get("previous_assignment")
			if not replacing and previous:
				frappe.db.rollback(save_point=SAVEPOINT)
				result["skipped"].append({"customer": customer, "reason": self.replacement_reason(previous)})
				return
			if replacing and not previous:
				frappe.db.rollback(save_point=SAVEPOINT)
				result["skipped"].append(
					{"customer": customer, "reason": _("Customer {0} has no current assignment to replace.").format(customer)}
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
			if replacing:
				result["replaced"].append({"customer": customer, "assignment": assignment.name, "replaced": previous})
			else:
				result["created"].append({"customer": customer, "assignment": assignment.name})

	@staticmethod
	def replacement_reason(assignment: str) -> str:
		return _(
			"Assignment {0} started earlier and is still open, so a new one would replace it. "
			"To replace it, switch Assignment Mode to Replace current assignments. "
			"Any other overlapping assignment must be handled on the Bill Structure Assignment form."
		).format(assignment)

	@staticmethod
	def record_failure(customer: str, error: Exception, result: dict) -> None:
		frappe.log_error(
			title=_("Bulk Bill Structure Assignment failed for customer {0}").format(customer),
			reference_doctype=ASSIGNMENT_DOCTYPE,
		)
		result["failed"].append({"customer": customer, "message": str(error) or error.__class__.__name__})
