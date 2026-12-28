"""Identidad de una sección de curso. El grupo vacío conserva el aula histórica."""

import unicodedata

import frappe

GROUP_MARKER = "::GROUP:"


def group_label(value):
	label = " ".join(unicodedata.normalize("NFC", str(value if value is not None else "")).split())
	if len(label) > 60 or "::" in label or any(
		c in "<>" or unicodedata.category(c).startswith("C") for c in label
	):
		raise ValueError("GROUP admite hasta 60 caracteres, sin <, >, :: ni caracteres de control.")
	return label


def group_key(value):
	return group_label(value).casefold()


def course_idnumber(term_code, course_name, group=""):
	key = group_key(group)
	base = f"{term_code}::{course_name.strip()}"
	if not key:
		return base
	result = f"{base}{GROUP_MARKER}{key}"
	if len(result) > 100:
		raise ValueError("El identificador de Moodle supera 100 caracteres. Acorta GROUP.")
	return result


def existing_section(course, term, group):
	"""También reconoce grupos creados manualmente con otro nombre en Frappe."""
	key = group_key(group)
	if not key:
		return None
	matches = [
		row for row in frappe.get_all(
			"Student Group", filters={"course": course, "academic_term": term},
			fields=["name", "custom_moodle_group"],
		)
		if group_key(row.custom_moodle_group) == key
	]
	if len(matches) > 1:
		raise ValueError("Hay varios Student Groups para la misma sección. Revisa los grupos.")
	return matches[0] if matches else None


def validate_section(doc, method=None):
	label = group_label(doc.get("custom_moodle_group"))
	previous = doc.get_doc_before_save()
	if previous and previous.get("custom_moodle_group") and any(
		doc.get(field) != previous.get(field) for field in ("course", "academic_term", "custom_moodle_group")
	):
		frappe.throw("La sección Moodle guardada no se puede reasignar a otra aula.")
	if not label:
		return
	if doc.group_based_on != "Course" or not doc.course or not doc.academic_term or not doc.academic_year:
		frappe.throw("Para usar GROUP selecciona Course, asignatura, año y periodo académico.")
	if previous and not previous.get("custom_moodle_group"):
		frappe.throw("Crea un nuevo Student Group para la sección. El grupo original conserva su aula.")
	match = existing_section(doc.course, doc.academic_term, label)
	if match and match.name != doc.name:
		frappe.throw("Ya existe un Student Group para esa asignatura, periodo y GROUP.")
	doc.custom_moodle_group = label


def manual_group(tool):
	if not tool.student_group:
		return ""
	doc = frappe.get_doc("Student Group", tool.student_group)
	label = group_label(doc.get("custom_moodle_group"))
	if label:
		if (doc.course != tool.course or doc.academic_term != tool.academic_term
				or doc.academic_year != tool.academic_year):
			frappe.throw("La sección seleccionada corresponde a otra asignatura o periodo.")
		active = {s.student for s in doc.students if s.active}
		if any(row.student not in active for row in tool.students):
			frappe.throw("Hay estudiantes ajenos a la sección. Vuelve a cargar el grupo.")
	return label
