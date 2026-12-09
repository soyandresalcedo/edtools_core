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
		except frappe.ValidationError as e:
			# Mensajes de negocio (frappe.throw): ya están escritos para el usuario.
			frappe.db.rollback()
			frappe.clear_messages()
			result.update(ok=False, error=_strip_html(str(e)) or _("No se pudo validar el grado."))
		except Exception:
			# Fallos técnicos: mensaje entendible y el detalle queda en el Error Log.
			frappe.db.rollback()
			frappe.clear_messages()
			log = frappe.log_error(title=f"Generar grados: {row.student}", reference_doctype="Student", reference_name=row.student)
			frappe.db.commit()
			result.update(
				ok=False,
				error=_("Error interno al guardar. Avísale a soporte con la referencia {0}.").format(getattr(log, "name", "")),
			)
		results.append(result)

	return {
		"created": sum(1 for r in results if r.get("ok")),
		"failed": sum(1 for r in results if not r.get("ok")),
		"results": results,
	}


def _strip_html(text):
	from frappe.utils import strip_html

	return strip_html(text or "").strip()


# ---------------------------------------------------------------------------
# Carga desde Excel/CSV: ID del estudiante + fecha de grado (+ programa opcional)
# El archivo se lee en memoria y no se guarda en el sistema (trae datos personales).

import base64
import csv
import io
import re
import unicodedata
from datetime import date, datetime, timedelta

ID_RE = re.compile(r"^EDU-STU-\d{4}-\d{5}$", re.I)
DATE_HEADERS = ("fecha de grado", "fecha grado", "graduation", "conferral", "otorgamiento", "fecha de estado", "fecha")
PROGRAM_KEYWORDS = {
	"MARKETING": ("MARKETING",),
	"MASS MEDIA": ("MASS MEDIA",),
	"INTERNATIONAL BUSINESS": ("INTERNATIONAL BUSINESS", "NEGOCIOS INTERNACIONALES"),
}


def _norm(text):
	text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
	return re.sub(r"\s+", " ", text).strip().upper()


def _read_table(filename, content):
	raw = base64.b64decode(content.split(",", 1)[-1])
	if (filename or "").lower().endswith(".csv"):
		text = raw.decode("utf-8-sig", errors="replace")
		dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t") if text.strip() else csv.excel
		return [list(r) for r in csv.reader(io.StringIO(text), dialect)]
	from openpyxl import load_workbook

	ws = load_workbook(io.BytesIO(raw), read_only=True, data_only=True).worksheets[0]
	return [list(r) for r in ws.iter_rows(values_only=True)]


def _parse_date(value, date_format):
	if value in (None, ""):
		return None
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	if isinstance(value, (int, float)):  # número de serie de Excel
		return (datetime(1899, 12, 30) + timedelta(days=float(value))).date()
	text = str(value).strip()
	orders = {"MDY": ("%m/%d/%Y", "%m-%d-%Y", "%m/%d/%y"), "DMY": ("%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y")}
	for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S") + orders.get(date_format, orders["MDY"]):
		try:
			return datetime.strptime(text, fmt).date()
		except ValueError:
			continue
	raise ValueError(text)


def _detect_columns(table):
	header_idx = next((i for i, r in enumerate(table[:10]) if sum(1 for v in r if v not in (None, "")) >= 2), 0)
	headers = [_norm(h).lower() for h in table[header_idx]]
	body = [r for r in table[header_idx + 1 :] if any(v not in (None, "") for v in r)]

	def col_by_values(pred):
		best, score = None, 0
		for c in range(len(headers)):
			hits = sum(1 for r in body if c < len(r) and r[c] is not None and pred(r[c]))
			if hits > score:
				best, score = c, hits
		return best

	id_col = col_by_values(lambda v: bool(ID_RE.match(str(v).strip())))
	date_col = None
	for key in DATE_HEADERS:
		date_col = next((c for c, h in enumerate(headers) if key in h and "inicio" not in h and "start" not in h), None)
		if date_col is not None:
			break
	program_col = next((c for c, h in enumerate(headers) if "program" in h), None)
	name_col = next((c for c, h in enumerate(headers) if "nombre" in h or h in ("name", "student name")), None)
	return body, {"id": id_col, "date": date_col, "program": program_col, "name": name_col}, table[header_idx]


def _score_program(excel_program, program, title):
	"""Qué tanto se parece el programa del Excel («Maestria En Marketing») al del SIS."""
	src, dst = _norm(excel_program), _norm(f"{program} {title or ''}")
	score = 0.0
	src_level = degrees.level_from_text(src)
	if src_level and src_level == degrees.level_from_program(program):
		score += 2
	for words in PROGRAM_KEYWORDS.values():
		in_src = any(w in src for w in words)
		in_dst = any(w in dst for w in words)
		if in_src and in_dst:
			score += 3
		elif in_dst and not in_src:
			score -= 1
	return score


@frappe.whitelist()
def parse_graduates_file(filename, content, date_format="MDY"):
	_check_permission()
	try:
		table = _read_table(filename, content)
	except Exception:
		frappe.throw(_("No se pudo leer el archivo. Usa un Excel (.xlsx) o CSV."))
	body, cols, header = _detect_columns(table)
	if cols["id"] is None:
		frappe.throw(_("No encontré una columna con IDs de estudiante (EDU-STU-…)."))
	if cols["date"] is None:
		frappe.throw(_("No encontré la columna de fecha de grado (p. ej. «Fecha de grado» o «Fecha de estado»)."))

	def cell(r, key):
		c = cols[key]
		return r[c] if c is not None and c < len(r) else None

	ids = [str(cell(r, "id") or "").strip().upper() for r in body]
	has_date = frappe.get_meta("Student").has_field("graduation_date")
	fields = ["name", "student_name", "student_status"] + (["graduation_date"] if has_date else [])
	students = {s.name.upper(): s for s in frappe.get_all("Student", filters={"name": ("in", [i for i in ids if i])}, fields=fields, limit_page_length=0)}
	enrollments = {}
	for pe in frappe.get_all(
		"Program Enrollment",
		filters={"student": ("in", [s.name for s in students.values()] or [""]), "docstatus": 1},
		fields=["name", "student", "program", "enrollment_date"],
		order_by="enrollment_date desc",
		limit_page_length=0,
	):
		enrollments.setdefault(pe.student, [])
		if pe.program not in [e.program for e in enrollments[pe.student]]:
			enrollments[pe.student].append(pe)
	existing = {(g.student, g.program): g for g in frappe.get_all("Grado", filters={"student": ("in", [s.name for s in students.values()] or [""])}, fields=["name", "student", "program", "status"])}
	program_info = {}

	def info(program):
		if program not in program_info:
			program_info[program] = {"program": program, "title": degrees.degree_title_for_program(program), "level": degrees.level_from_program(program)}
		return program_info[program]

	today_ = getdate(today())
	rows, seen = [], set()
	for r, sid in zip(body, ids):
		excel_name = str(cell(r, "name") or "").strip()
		excel_program = str(cell(r, "program") or "").strip()
		row = {"student": sid, "student_name": excel_name, "excel_name": excel_name, "excel_program": excel_program,
			"student_status": None, "program": None, "degree_title": None, "level": None, "conferral_date": None,
			"graduation_date": None, "grado": None, "program_options": [], "error": None}
		rows.append(row)
		if not sid:
			row["error"] = _("Fila sin ID de estudiante.")
			continue
		if sid in seen:
			row["error"] = _("ID repetido en el archivo.")
			continue
		seen.add(sid)
		st = students.get(sid)
		if not st:
			row["error"] = _("El ID no existe en el SIS.")
			continue
		row.update(student=st.name, student_name=st.student_name, student_status=st.student_status, graduation_date=st.get("graduation_date"))
		try:
			d = _parse_date(cell(r, "date"), date_format)
		except ValueError as e:
			d, row["error"] = None, _("Fecha no válida: {0}").format(e)
		if d and d > today_:
			row["error"] = _("La fecha {0} es futura.").format(d.isoformat())
		row["conferral_date"] = d.isoformat() if d else None

		options = [info(pe.program) for pe in enrollments.get(st.name, [])]
		if not options:
			row["error"] = row["error"] or _("No tiene matrícula validada en ningún programa.")
			continue
		if len(options) > 1:
			scored = sorted(((_score_program(excel_program, o["program"], o["title"]), o) for o in options), key=lambda x: -x[0])
			best = scored[0][1] if scored[0][0] > (scored[1][0] if len(scored) > 1 else -99) else None
			row["program_options"] = options
		else:
			best = options[0]
		if not best:
			row["needs_program"] = True
			continue
		row.update(program=best["program"], degree_title=best["title"], level=best["level"])
		g = existing.get((st.name, best["program"]))
		if g:
			row["grado"], row["grado_status"] = g.name, g.status

	return {
		"filename": filename,
		"columns": {k: (str(header[v]) if v is not None else None) for k, v in cols.items()},
		"rows": rows,
	}


# ---------------------------------------------------------------------------
# Numeración de diplomas para grados que no tienen número.

@frappe.whitelist()
def pending_diploma_numbers(names=None):
	_check_permission()
	return len(_pending(names))


def _pending(names=None):
	filters = [["diploma_number", "is", "not set"], ["status", "=", "Vigente"]]
	if names:
		filters.append(["name", "in", frappe.parse_json(names)])
	rows = frappe.get_all("Grado", filters=filters, fields=["name", "level", "conferral_date", "student_name", "creation"], limit_page_length=0)
	# Orden cronológico: fecha de otorgamiento, luego nombre (dentro de una misma ceremonia).
	rows.sort(key=lambda r: (getdate(r.conferral_date), (r.student_name or "").lower(), r.creation))
	return rows


@frappe.whitelist()
def assign_diploma_numbers(names=None):
	"""Asigna número de diploma (por nivel y año, en orden de otorgamiento) a los grados vigentes que no
	tienen, y renombra cada registro con su número. Todo o nada: si uno falla no se asigna ninguno."""
	from edtools_core.edtools_core.doctype.grado.grado import next_diploma_number

	_check_permission()
	if not frappe.has_permission("Grado", "write"):
		frappe.throw(_("No tienes permiso para modificar Grados."), frappe.PermissionError)
	rows = _pending(names)
	missing = [r.name for r in rows if not r.level or not r.conferral_date]
	if missing:
		frappe.throw(_("Estos grados no tienen nivel o fecha de otorgamiento: {0}").format(", ".join(missing[:10])))

	frappe.flags.grado_numbering = True
	assigned = []
	try:
		# Grados que ya tenían número pero conservan un ID antiguo: el ID pasa a ser su número.
		for g in frappe.get_all("Grado", filters=[["diploma_number", "is", "set"]], fields=["name", "diploma_number"], limit_page_length=0):
			if g.name != g.diploma_number:
				frappe.rename_doc("Grado", g.name, g.diploma_number, force=True, show_alert=False)
		for r in rows:
			number = next_diploma_number(r.level, r.conferral_date)
			frappe.db.set_value("Grado", r.name, "diploma_number", number, update_modified=False)
			frappe.rename_doc("Grado", r.name, number, force=True, show_alert=False)
			assigned.append({"old": r.name, "new": number, "student_name": r.student_name})
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="Asignar números de diploma")
		frappe.throw(_("No se pudo asignar la numeración; no se cambió ningún grado. Revisa el Error Log."))
	finally:
		frappe.flags.grado_numbering = False

	first, last = (assigned[0]["new"], assigned[-1]["new"]) if assigned else (None, None)
	return {"count": len(assigned), "first": first, "last": last}
