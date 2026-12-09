# Copyright (c) 2024, Andres Salcedo and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import getdate, today


def track_status_change(doc, method=None):
	"""
	Automatically track the date when student status changes.

	This function is called before saving a Student document and:
	1. Sets status_change_date to today when status changes
	2. Logs the status change for audit trail
	3. For new students, sets the date if status is already specified

	The status_change_date field is read-only in the UI but automatically
	updated by this function, providing an audit trail for status changes.

	Args:
		doc: Student document being saved
		method: Hook method name (not used, required by Frappe hooks signature)

	Usage:
		This function is called automatically via doc_events hooks in hooks.py:
		- Student: before_save event
	"""
	_require_graduation_date(doc)

	if doc.is_new():
		frappe.flags.student_old_status_before_save = None
		# New student document
		if doc.student_status:
			doc.status_change_date = today()
			frappe.logger().info(
				f"New student {doc.name} created with status: {doc.student_status}"
			)
		return

	# Estado previo (misma request) para hooks post-save: Azure licencia, etc.
	frappe.flags.student_old_status_before_save = frappe.db.get_value(
		"Student", doc.name, "student_status"
	)

	# Existing student - check if status changed
	old_status = frappe.flags.student_old_status_before_save

	if old_status != doc.student_status:
		doc.status_change_date = today()

		# Log the change for audit trail
		frappe.logger().info(
			f"Student {doc.name} ({doc.student_name}) status changed: "
			f"{old_status or 'None'} -> {doc.student_status}"
		)

		# Optionally, create a comment on the document for visibility
		if old_status:
			doc.add_comment(
				"Info",
				f"Student status changed from <strong>{old_status}</strong> to "
				f"<strong>{doc.student_status}</strong>",
			)


def _require_graduation_date(doc):
	"""Al pasar a Graduated hay que indicar la fecha de grado (la usan los Grados y la constancia).
	Solo se exige en el cambio de estado, para no bloquear la edición de graduados antiguos."""
	if not doc.meta.has_field("graduation_date"):
		return
	if doc.get("graduation_date") and getdate(doc.graduation_date) > getdate(today()):
		frappe.throw(_("La fecha de grado no puede ser futura."))
	if doc.student_status != "Graduated" or doc.get("graduation_date"):
		return
	old_status = None if doc.is_new() else frappe.db.get_value("Student", doc.name, "student_status")
	if old_status != "Graduated":
		frappe.throw(
			_("Indica la fecha de grado para cambiar el estado a Graduated."),
			title=_("Falta la fecha de grado"),
		)
