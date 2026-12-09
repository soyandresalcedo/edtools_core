# Copyright (c) 2026, EdTools and contributors
"""Campos para Grados:
- Student.graduation_date: fecha de grado; se exige al pasar el estado a Graduated.
- Program.degree_title / degree_level: título que otorga el programa y su nivel (AS/BS/MS),
  para que los Grados se llenen solos."""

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
					"fieldname": "degree_title",
					"fieldtype": "Data",
					"label": "Título que otorga",
					"insert_after": "program_abbreviation",
					"description": "Ej.: Master of Science in Marketing. Se usa en los Grados y en la constancia.",
				},
				{
					"fieldname": "degree_level",
					"fieldtype": "Select",
					"label": "Nivel del título",
					"options": "\nAS\nBS\nMS",
					"insert_after": "degree_title",
					"description": "Solo si el nombre del programa no empieza por (AS), (BS) o (MS).",
				},
			],
		},
		update=True,
	)
	frappe.db.commit()
