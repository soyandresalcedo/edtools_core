# Copyright (c) 2026, EdTools and contributors
"""El título del grado es la «Program Abbreviation»: se quita el campo provisional
Program.degree_title (solo existió en staging) y los programas de Marketing quedan como MS."""

import frappe

MS_PROGRAMS = ("MARKETING", "Marketing and Mass Media Communication")


def execute():
	name = frappe.db.get_value("Custom Field", {"dt": "Program", "fieldname": "degree_title"})
	if name:
		frappe.delete_doc("Custom Field", name, ignore_permissions=True, force=True)

	if frappe.db.has_column("Program", "degree_level"):
		for program in MS_PROGRAMS:
			if frappe.db.exists("Program", program) and not frappe.db.get_value("Program", program, "degree_level"):
				frappe.db.set_value("Program", program, "degree_level", "MS", update_modified=False)
	frappe.db.commit()
