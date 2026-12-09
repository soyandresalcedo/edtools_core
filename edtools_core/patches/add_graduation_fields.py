# Copyright (c) 2026, EdTools and contributors
"""Campos para Grados:
- Student.graduation_date: fecha de grado; se exige al pasar el estado a Graduated.
- Program.degree_level: nivel (AS/BS/MS) cuando no se deduce del nombre ni de la abreviación.
  El título que otorga el programa es su «Program Abbreviation»."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	create_custom_fields(
		{
			"Student": [
				{
					"fieldname": "graduation_date",
					"fieldtype": "Date",
					"label": "Graduation Date",
					"insert_after": "student_status",
					"depends_on": "eval:doc.student_status=='Graduated' || doc.graduation_date",
					"no_copy": 1,
					"description": "Fecha en que se graduó. Se pide al cambiar el estado a Graduated.",
				}
			],
			"Program": [
				{
					"fieldname": "degree_level",
					"fieldtype": "Select",
					"label": "Nivel del título",
					"options": "\nAS\nBS\nMS",
					"insert_after": "program_abbreviation",
					"description": "Solo si el nivel no se deduce del nombre ni de la abreviación (Master/Bachelor/Associate).",
				},
			],
		},
		update=True,
	)
	frappe.db.commit()
