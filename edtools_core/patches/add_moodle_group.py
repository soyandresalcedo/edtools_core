from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	field = dict(fieldname="custom_moodle_group", label="Moodle Group", fieldtype="Data", no_copy=1)
	create_custom_fields({
		"Student Group": [
			dict(field, insert_after="course", depends_on="eval:doc.group_based_on=='Course'",
				description="GROUP opcional. Ej.: Mass Media. Vacío conserva el aula habitual. Solo al crear el grupo."),
		],
		"Course Enrollment": [
			dict(field, insert_after="course", read_only=1),
			dict(fieldname="custom_student_group", label="Student Group", fieldtype="Link",
				options="Student Group", insert_after="custom_moodle_group", read_only=1, no_copy=1),
		],
	})
