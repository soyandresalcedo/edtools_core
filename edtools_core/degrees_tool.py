# Copyright (c) 2026, EdTools and contributors
"""Herramienta «Generar grados»: busca estudiantes (por defecto los Graduated) con su programa,
permite filtrar, escoger y poner la fecha de otorgamiento, y crea los Grados en bloque."""

import frappe
from frappe import _
from frappe.utils import cint, getdate, today

from edtools_core import degrees

MAX_ROWS = 1000


def _check_permission():
	if not frappe.has_permission("Grado", "create"):
		frappe.throw(_("No tienes permiso para crear Grados."), frappe.PermissionError)


@frappe.whitelist()
def get_candidates(
	student_status="Graduated",
	program=None,
	date_from=None,
	date_to=None,
	without_date=1,
	only_pending=1,
	search=None,
):
	"""Una fila por estudiante y programa (matrícula validada)."""
	_check_permission()
	has_date = frappe.get_meta("Student").has_field("graduation_date")

	filters, or_filters = {}, None
	if student_status and student_status != "Todos":
		filters["student_status"] = student_status
	if search and search.strip():
		like = f"%{search.strip()}%"
		or_filters = [["student_name", "like", like], ["name", "like", like]]
	fields = ["name", "student_name", "student_status"] + (["graduation_date"] if has_date else [])
	students = {
		s.name: s
		for s in frappe.get_all("Student", filters=filters, or_filters=or_filters, fields=fields, limit_page_length=0)
	}
	if not students:
		return {"rows": [], "truncated": False}

	pe_filters = {"student": ("in", list(students)), "docstatus": 1}
	if program:
		pe_filters["program"] = program
	enrollments = frappe.get_all(
		"Program Enrollment",
		filters=pe_filters,
		fields=["name", "student", "program", "enrollment_date"],
		order_by="enrollment_date desc",
		limit_page_length=0,
	)

	existing = {}
	for g in frappe.get_all("Grado", filters={"student": ("in", list(students))}, fields=["name", "student", "program", "status"]):
		existing[(g.student, g.program)] = g

	programs = {}
	date_from = getdate(date_from) if date_from else None
	date_to = getdate(date_to) if date_to else None
	rows, seen = [], set()
	for pe in enrollments:
		key = (pe.student, pe.program)
		if key in seen:
			continue
		seen.add(key)
		st = students[pe.student]
		grad_date = st.get("graduation_date")
		if grad_date:
			if (date_from and getdate(grad_date) < date_from) or (date_to and getdate(grad_date) > date_to):
				continue
		elif (date_from or date_to) and not cint(without_date):
			continue
		grado = existing.get(key)
		if grado and cint(only_pending):
			continue
		if pe.program not in programs:
			programs[pe.program] = {
				"title": degrees.degree_title_for_program(pe.program),
				"level": degrees.level_from_program(pe.program),
			}
		rows.append(
			{
				"student": pe.student,
				"student_name": st.student_name,
				"student_status": st.student_status,
				"graduation_date": grad_date,
				"program": pe.program,
				"program_enrollment": pe.name,
				"degree_title": programs[pe.program]["title"],
				"level": programs[pe.program]["level"],
				"grado": grado.name if grado else None,
				"grado_status": grado.status if grado else None,
			}
		)

	rows.sort(key=lambda r: ((r["student_name"] or "").lower(), r["program"]))
	return {"rows": rows[:MAX_ROWS], "truncated": len(rows) > MAX_ROWS}


@frappe.whitelist()
def create_grados(rows, assign_diploma_number=0, save_program_titles=1):
	"""rows: [{student, program, degree_title, level, conferral_date}]. Cada Grado se guarda por
	separado: si uno falla, los demás siguen y se informa el motivo."""
	_check_permission()
	rows = frappe.parse_json(rows) or []
	if not rows:
		frappe.throw(_("Selecciona al menos un estudiante."))

	results, titles_saved = [], set()
	for row in rows:
		row = frappe._dict(row)
		result = {"student": row.student, "student_name": row.student_name, "program": row.program}
		try:
			if not row.conferral_date:
				frappe.throw(_("Falta la fecha de otorgamiento."))
			if getdate(row.conferral_date) > getdate(today()):
				frappe.throw(_("La fecha de otorgamiento no puede ser futura."))
			title = (row.degree_title or "").strip() or degrees.degree_title_for_program(row.program)
			if not title:
				frappe.throw(_("Falta el título otorgado."))
			doc = frappe.get_doc(
				{
					"doctype": "Grado",
					"student": row.student,
					"program": row.program,
					"degree_title": title,
					"level": row.level or degrees.level_from_program(row.program),
					"conferral_date": row.conferral_date,
					"assign_diploma_number": cint(assign_diploma_number),
				}
			)
			doc.insert()
			if cint(save_program_titles) and row.program not in titles_saved and not degrees.degree_title_for_program(row.program):
				frappe.db.set_value("Program", row.program, "program_abbreviation", title)
				titles_saved.add(row.program)
			frappe.db.commit()
			result.update(ok=True, grado=doc.name, code=doc.verification_code, diploma_number=doc.diploma_number)
		except Exception as e:
			frappe.db.rollback()
			frappe.clear_messages()
			result.update(ok=False, error=_strip_html(str(e)) or e.__class__.__name__)
		results.append(result)

	return {
		"created": sum(1 for r in results if r.get("ok")),
		"failed": sum(1 for r in results if not r.get("ok")),
		"results": results,
	}


def _strip_html(text):
	from frappe.utils import strip_html

	return strip_html(text or "").strip()
