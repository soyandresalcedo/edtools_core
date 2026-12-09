# Copyright (c) 2026, EdTools and contributors
"""Grados otorgados y su verificación pública.

- Cada Grado recibe un código de verificación aleatorio (no adivinable) y, desde que
  existe este módulo, un número de diploma consecutivo por nivel y año: MS-2026-0001.
- /verify/<código> es una página pública (sin sesión) que confirma el grado.
- Cada consulta queda en «Grado Consulta» y hay límite de intentos por IP.
"""

from __future__ import annotations

import secrets
from base64 import b64encode
from io import BytesIO

import frappe
from frappe.utils import format_date, get_url, getdate

# Sin 0/O ni 1/I/L: se pueden dictar y copiar sin confusiones. 31 símbolos → 31^8 ≈ 8.5e11.
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
CODE_LENGTH = 8
LEVELS = ("AS", "BS", "MS")

RATE_LIMIT = 30  # consultas por IP
RATE_WINDOW = 10 * 60  # segundos

MONTHS_ES = (
	"enero", "febrero", "marzo", "abril", "mayo", "junio",
	"julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)


# ---------------------------------------------------------------------------
# Códigos y números
# ---------------------------------------------------------------------------

def code_prefix() -> str:
	return (frappe.conf.get("degree_code_prefix") or "CUC").strip().upper()


def new_verification_code() -> str:
	for _ in range(20):
		raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
		code = f"{code_prefix()}-{raw[:4]}-{raw[4:]}"
		if not frappe.db.exists("Grado", {"verification_code": code}):
			return code
	frappe.throw("No se pudo generar un código de verificación único. Intenta de nuevo.")


def normalize_code(value: str | None) -> str:
	"""Acepta el código con o sin prefijo, guiones, espacios o en minúsculas."""
	raw = "".join(ch for ch in (value or "").upper() if ch.isalnum())
	prefix = code_prefix()
	if raw.startswith(prefix) and len(raw) == len(prefix) + CODE_LENGTH:
		raw = raw[len(prefix):]
	if len(raw) != CODE_LENGTH:
		return ""
	return f"{prefix}-{raw[:4]}-{raw[4:]}"


LEVEL_KEYWORDS = (
	("MS", ("MASTER", "MAESTR", "M.S.", "MBA")),
	("BS", ("BACHELOR", "LICENCIA", "B.S.")),
	("AS", ("ASSOCIATE", "ASOCIAD", "A.S.")),
)


def _program_fields(program):
	try:
		return frappe.db.get_value("Program", program, ["program_abbreviation", "degree_level"], as_dict=True) or {}
	except Exception:
		return {}


def level_from_text(text: str | None) -> str | None:
	"""«(MS) International…» o «Master of Science in…» → MS."""
	name = (text or "").strip().upper()
	for level in LEVELS:
		if name.startswith(f"({level})") or name.startswith(f"{level} "):
			return level
	for level, words in LEVEL_KEYWORDS:
		if any(w in name for w in words):
			return level
	return None


def level_from_program(program: str | None) -> str | None:
	"""Nivel del programa: prefijo del nombre, luego el título (abreviación del programa) y por
	último el campo «Nivel del título» del Programa."""
	if not program:
		return None
	level = level_from_text(program)
	if level:
		return level
	fields = _program_fields(program) if frappe.db and hasattr(frappe.db, "get_value") else {}
	return level_from_text(fields.get("program_abbreviation")) or (
		fields.get("degree_level") if fields.get("degree_level") in LEVELS else None
	)


def degree_title_for_program(program: str | None) -> str | None:
	"""El título que otorga el programa es su «Program Abbreviation»
	(p. ej. «Master of Science in International Business Administration»)."""
	if not program:
		return None
	return (_program_fields(program).get("program_abbreviation") or "").strip() or None


def verification_url(code: str, source: str | None = None) -> str:
	url = f"{get_url()}/verify/{code}"
	return f"{url}?src={source}" if source else url


# ---------------------------------------------------------------------------
# Presentación (página pública y constancia)
# ---------------------------------------------------------------------------

def date_es(value) -> str:
	if not value:
		return ""
	d = getdate(value)
	return f"{d.day} de {MONTHS_ES[d.month - 1]} de {d.year}"


def date_en(value) -> str:
	if not value:
		return ""
	d = getdate(value)
	return d.strftime("%B ") + str(d.day) + d.strftime(", %Y")


def institution() -> dict:
	ws = frappe.get_cached_doc("Website Settings")
	logo = ws.get("login_logo_image") or ws.get("app_logo") or ws.get("banner_image")
	return {
		"name": (
			frappe.conf.get("institution_name")
			or frappe.defaults.get_global_default("company")
			or ws.get("app_name")
			or "CUC University"
		),
		"logo": get_url(logo) if logo else None,
		"registrar_email": frappe.conf.get("registrar_email"),
	}


def qr_svg_data_uri(text: str, scale: int = 4) -> str:
	from pyqrcode import create as qrcreate

	stream = BytesIO()
	try:
		qrcreate(text, error="M").svg(stream, scale=scale, background="#ffffff", module_color="#111111", quiet_zone=2)
		return "data:image/svg+xml;base64," + b64encode(stream.getvalue()).decode()
	finally:
		stream.close()


def grado_certificate_context(doc) -> dict:
	"""Datos para el formato de impresión «Constancia de Grado»."""
	url = verification_url(doc.verification_code, "qr")
	return {
		"institution": institution(),
		"verify_url": url,
		"verify_url_short": f"{get_url()}/verify",
		"qr": qr_svg_data_uri(url),
		"conferral_es": date_es(doc.conferral_date),
		"conferral_en": date_en(doc.conferral_date),
		"issued_es": date_es(frappe.utils.today()),
		"issued_en": date_en(frappe.utils.today()),
	}


def public_payload(grado: dict) -> dict:
	return {
		"student_name": grado.student_name,
		"degree_title": grado.degree_title,
		"program": grado.program,
		"conferral_es": date_es(grado.conferral_date),
		"conferral_en": date_en(grado.conferral_date),
		"diploma_number": grado.diploma_number,
		"verification_code": grado.verification_code,
		"status": grado.status,
		"revoked_es": date_es(grado.revoked_on) if grado.revoked_on else "",
	}


# ---------------------------------------------------------------------------
# Consulta pública
# ---------------------------------------------------------------------------

def _rate_limited(ip: str) -> bool:
	key = frappe.cache.make_key(f"edtools:grado_verify:{ip}")
	count = frappe.cache.incr(key)
	if count == 1:
		frappe.cache.expire(key, RATE_WINDOW)
	return count > RATE_LIMIT


def lookup(code_input: str | None, source: str | None = None) -> dict:
	"""Devuelve {"state": empty|invalid|limited|notfound|valid|revoked, "code": ..., "degree": {...}}."""
	if not (code_input or "").strip():
		return {"state": "empty", "code": ""}

	ip = getattr(frappe.local, "request_ip", None) or "unknown"
	if _rate_limited(ip):
		return {"state": "limited", "code": ""}

	code = normalize_code(code_input)
	if not code:
		return {"state": "invalid", "code": (code_input or "")[:40]}

	grado = frappe.db.get_value(
		"Grado",
		{"verification_code": code},
		["name", "student_name", "degree_title", "program", "conferral_date", "diploma_number",
		 "verification_code", "status", "revoked_on"],
		as_dict=True,
	)
	if not grado:
		return {"state": "notfound", "code": code}

	_log_consulta(grado.name, code, ip, source)
	return {
		"state": "revoked" if grado.status == "Revocado" else "valid",
		"code": code,
		"degree": public_payload(grado),
	}


def _log_consulta(grado: str, code: str, ip: str, source: str | None):
	try:
		ua = (frappe.get_request_header("User-Agent") or "")[:240]
		frappe.get_doc({
			"doctype": "Grado Consulta",
			"grado": grado,
			"verification_code": code,
			"source": "QR" if source == "qr" else "Enlace o código",
			"ip_address": ip,
			"user_agent": ua,
			"viewer": None if frappe.session.user == "Guest" else frappe.session.user,
		}).insert(ignore_permissions=True)
		# Las peticiones GET no hacen commit por defecto en Frappe v15.
		frappe.local.flags.commit = True
	except Exception:
		frappe.log_error(title="Grado: no se pudo registrar la consulta")
