# Copyright (c) 2026, EdTools and contributors

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.model.naming import make_autoname
from frappe.utils import getdate, today

from edtools_core import degrees

IMMUTABLE = ("verification_code", "diploma_number")


class Grado(Document):
	"""Grado otorgado a un estudiante. Lo verifica cualquiera en /verify/<código>."""

	@property
	def verification_url(self):
		return degrees.verification_url(self.verification_code) if self.verification_code else None

	def before_validate(self):
		if not self.degree_title:
			self.degree_title = degrees.degree_title_for_program(self.program)
		if not self.level:
			self.level = degrees.level_from_program(self.program)
		if self.student and not self.program_enrollment and self.program:
			self.program_enrollment = frappe.db.get_value(
				"Program Enrollment",
				{"student": self.student, "program": self.program, "docstatus": 1},
				"name",
				order_by="enrollment_date desc",
			)

	def validate(self):
		if self.conferral_date and getdate(self.conferral_date) > getdate(today()):
			frappe.throw(_("La fecha de otorgamiento no puede ser futura."))
		self.degree_title = (self.degree_title or "").strip()
		self._check_immutable()
		self._check_duplicate()
		if self.is_new() and not self.program_enrollment:
			frappe.msgprint(
				_("{0} no tiene una matrícula validada en {1}. Revisa que el programa sea el correcto.").format(
					frappe.bold(self.student_name or self.student), frappe.bold(self.program)
				),
				indicator="orange",
				alert=True,
			)

	def before_insert(self):
		# Corre antes que before_validate: completar aquí lo que necesita la numeración.
		self.level = self.level or degrees.level_from_program(self.program)
		self.status = "Vigente"
		self.verification_code = degrees.new_verification_code()
		if self.assign_diploma_number:
			if not self.level:
				frappe.throw(_("Indica el nivel (AS, BS o MS) para asignar el número de diploma."))
			if not self.conferral_date:
				frappe.throw(_("Indica la fecha de otorgamiento."))
			self.diploma_number = next_diploma_number(self.level, self.conferral_date)

	def autoname(self):
		# El ID del registro es el número de diploma (MS-2026-00001) o, si no tiene, el código de verificación.
		self.name = self.diploma_number or self.verification_code

	def before_rename(self, old, new, merge=False):
		if merge or not frappe.flags.grado_numbering:
			frappe.throw(_("El ID de un grado no se cambia a mano: se asigna con el número de diploma."))

	def on_update(self):
		if self.status == "Vigente":
			self._mark_student_graduated()

	def on_trash(self):
		if frappe.db.exists("Grado Consulta", {"grado": self.name}):
			frappe.throw(_("Este grado ya fue consultado públicamente. En lugar de eliminarlo, revócalo."))

	# ------------------------------------------------------------------
	@frappe.whitelist()
	def revoke(self, reason):
		self._require_manager()
		reason = (reason or "").strip()
		if not reason:
			frappe.throw(_("Indica el motivo de la revocación."))
		if self.status == "Revocado":
			frappe.throw(_("Este grado ya está revocado."))
		self.status = "Revocado"
		self.revoked_on = today()
		self.revocation_reason = reason
		self.save()
		self.add_comment("Info", _("Grado revocado: {0}").format(reason))

	@frappe.whitelist()
	def reinstate(self):
		self._require_manager()
		if self.status != "Revocado":
			return
		self.status = "Vigente"
		self.revoked_on = None
		self.revocation_reason = None
		self.save()
		self.add_comment("Info", _("Grado restablecido como vigente."))

	# ------------------------------------------------------------------
	def _require_manager(self):
		if not frappe.has_permission("Grado", "write", self):
			frappe.throw(_("No tienes permiso para cambiar el estado de este grado."), frappe.PermissionError)

	def _check_immutable(self):
		if self.is_new():
			return
		before = self.get_doc_before_save()
		if not before:
			return
		for field in IMMUTABLE:
			if (before.get(field) or "") != (self.get(field) or ""):
				frappe.throw(_("El campo {0} no se puede modificar.").format(self.meta.get_label(field)))

	def _check_duplicate(self):
		if self.status != "Vigente":
			return
		other = frappe.db.get_value(
			"Grado",
			{"student": self.student, "program": self.program, "status": "Vigente", "name": ("!=", self.name)},
			"name",
		)
		if other:
			frappe.throw(
				_("Este estudiante ya tiene un grado vigente en este programa: {0}.").format(
					frappe.utils.get_link_to_form("Grado", other)
				)
			)

	def _mark_student_graduated(self):
		if not frappe.get_meta("Student").has_field("student_status"):
			return
		meta = frappe.get_meta("Student")
		has_date = meta.has_field("graduation_date")
		fields = ["student_status", "graduation_date"] if has_date else ["student_status"]
		current = frappe.db.get_value("Student", self.student, fields, as_dict=True)
		changes = {}
		if current.student_status != "Graduated":
			changes["student_status"] = "Graduated"
			if meta.has_field("status_change_date"):
				changes["status_change_date"] = today()
		if has_date and not current.get("graduation_date") and self.conferral_date:
			changes["graduation_date"] = self.conferral_date
		if changes:
			frappe.db.set_value("Student", self.student, changes)


def next_diploma_number(level, conferral_date):
	"""Consecutivo por nivel y año de otorgamiento (tabla Series de Frappe, con bloqueo): MS-2026-00001."""
	return make_autoname(f"{level}-{getdate(conferral_date).year}-.#####")
