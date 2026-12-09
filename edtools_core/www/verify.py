# Copyright (c) 2026, EdTools and contributors
# Página pública de verificación de grados: /verify y /verify/<código> (ver website_route_rules).

import frappe

from edtools_core import degrees

no_cache = 1


def get_context(context):
	context.no_cache = 1
	context.show_sidebar = False
	context.no_header = 1
	context.no_breadcrumbs = 1

	code = frappe.form_dict.get("code") or frappe.form_dict.get("c")
	source = (frappe.form_dict.get("src") or "").lower()
	result = degrees.lookup(code, source)

	context.result = result
	context.state = result["state"]
	context.degree = result.get("degree") or {}
	context.code = result.get("code") or ""
	context.institution = degrees.institution()
	context.code_prefix = degrees.code_prefix()
	context.checked_at = frappe.utils.format_datetime(frappe.utils.now_datetime(), "d MMM yyyy, HH:mm")
	context.title = "Verificación de grados · " + context.institution["name"]
