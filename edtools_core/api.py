# Archivo: apps/edtools_core/edtools_core/api.py
# Descripción: Port de funciones de Education (develop branch) para compatibilidad con Student Portal en v15

import json
import frappe
import requests
from urllib.parse import quote
from edtools_core.fees_events import ensure_local_lang_for_num2words
from edtools_core.moodle_sync import sync_student_enrollment_to_moodle
from frappe import _
from frappe.utils import cint, cstr, flt, getdate, today, add_months, nowdate
from frappe.utils.data import escape_html
from frappe.utils.dateutils import get_dates_from_timegrain

# ------------------------------------------------------------------
# UTILS & HELPERS (Necesarios para que funcionen los endpoints)
# ------------------------------------------------------------------

def get_currency_symbol(currency):
    return frappe.db.get_value("Currency", currency, "symbol") or currency

def get_program_from_fee_schedule(fee_schedule):
    program = frappe.db.get_value(
        "Fee Schedule", filters={"name": fee_schedule}, fieldname=["program"]
    )
    return program

def get_fees_print_format():
    return frappe.db.get_value(
        "Property Setter",
        dict(property="default_print_format", doc_type="Sales Invoice"),
        "value",
    )

def get_posting_date_from_payment_entry_against_sales_invoice(sales_invoice):
    payment_entry = frappe.qb.DocType("Payment Entry")
    payment_entry_reference = frappe.qb.DocType("Payment Entry Reference")

    q = (
        frappe.qb.from_(payment_entry)
        .inner_join(payment_entry_reference)
        .on(payment_entry.name == payment_entry_reference.parent)
        .select(payment_entry.posting_date)
        .where(payment_entry_reference.reference_name == sales_invoice)
    ).run(as_dict=1)

    if len(q) > 0:
        payment_date = q[0].get("posting_date")
        return payment_date

def get_student_groups(student, program_name):
    student_group = frappe.qb.DocType("Student Group")
    student_group_students = frappe.qb.DocType("Student Group Student")

    student_group_query = (
        frappe.qb.from_(student_group)
        .inner_join(student_group_students)
        .on(student_group.name == student_group_students.parent)
        .select((student_group_students.parent).as_("label"))
        .where(student_group_students.student == student)
        .where(student_group.program == program_name)
        .run(as_dict=1)
    )
    return student_group_query

def make_attendance_records(student, student_name, status, course_schedule=None, student_group=None, date=None):
    """Creates/Update Attendance Record."""
    student_attendance = frappe.get_doc(
        {
            "doctype": "Student Attendance",
            "student": student,
            "course_schedule": course_schedule,
            "student_group": student_group,
            "date": date,
        }
    )
    if not student_attendance:
        student_attendance = frappe.new_doc("Student Attendance")
    student_attendance.student = student
    student_attendance.student_name = student_name
    student_attendance.course_schedule = course_schedule
    student_attendance.student_group = student_group
    student_attendance.date = date
    student_attendance.status = status
    student_attendance.save()
    student_attendance.submit()

def apply_leave_based_on_course_schedule(leave_data, program_name):
    course_schedule_in_leave_period = frappe.db.get_list(
        "Course Schedule",
        fields=["name", "schedule_date"],
        filters={
            "program": program_name,
            "schedule_date": [
                "between",
                [leave_data.get("from_date"), leave_data.get("to_date")],
            ],
        },
        order_by="schedule_date asc",
    )
    if not course_schedule_in_leave_period:
        frappe.throw(_("No classes found in the leave period"))
    for course_schedule in course_schedule_in_leave_period:
        # check if attendance record does not exist for the student on the course schedule
        if not frappe.db.exists(
            "Student Attendance",
            {"course_schedule": course_schedule.get("name"), "docstatus": 1},
        ):
            make_attendance_records(
                leave_data.get("student"),
                leave_data.get("student_name"),
                "Leave",
                course_schedule.get("name"),
                None,
                course_schedule.get("schedule_date"),
            )

def apply_leave_based_on_student_group(leave_data, program_name):
    student_groups = get_student_groups(leave_data.get("student"), program_name)
    leave_dates = get_dates_from_timegrain(
        leave_data.get("from_date"), leave_data.get("to_date")
    )
    for student_group in student_groups:
        for leave_date in leave_dates:
            make_attendance_records(
                leave_data.get("student"),
                leave_data.get("student_name"),
                "Leave",
                None,
                student_group.get("label"),
                leave_date,
            )

# ------------------------------------------------------------------
# ENDPOINTS PRINCIPALES (WHITELISTED)
# ------------------------------------------------------------------

@frappe.whitelist()
def get_user_info():
    if frappe.session.user == "Guest":
        frappe.throw("Authentication failed", exc=frappe.AuthenticationError)

    current_user = frappe.db.get_list(
        "User",
        fields=["name", "email", "enabled", "user_image", "full_name", "user_type"],
        filters={"name": frappe.session.user},
    )[0]
    current_user["session_user"] = True
    return current_user

@frappe.whitelist()
def get_current_enrollment(student, academic_year=None):
    # If academic_year is not passed, use today's date
    compare_date = getdate(academic_year) if academic_year else getdate(today())

    program_enrollment_list = frappe.db.sql(
        """
        SELECT
            pe.name AS program_enrollment, pe.student_name, pe.program, pe.student_batch_name AS student_batch,
            pe.student_category, pe.academic_term, pe.academic_year
        FROM
            `tabProgram Enrollment` pe
        JOIN
            `tabAcademic Year` ay ON pe.academic_year = ay.name
        WHERE
            pe.student = %s
            AND ay.year_end_date >= %s
        ORDER BY
            pe.creation
        """,
        (student, compare_date),
        as_dict=1,
    )

    if program_enrollment_list:
        return program_enrollment_list[0]
    else:
        return None

@frappe.whitelist()
def get_student_info():
    email = frappe.session.user
    if email == "Administrator":
        return

    # Busca el estudiante vinculado al usuario
    student_list = frappe.db.get_list("Student", fields=["*"], filters={"user": email})

    if not student_list:
        frappe.throw(_("No Student found for user {0}").format(email))

    student_info = student_list[0]

    current_program = get_current_enrollment(student_info.name)
    if current_program:
        student_groups = get_student_groups(student_info.name, current_program.program)
        student_info["student_groups"] = student_groups
        student_info["current_program"] = current_program
    return student_info

@frappe.whitelist()
def get_school_abbr_logo():
    """Get school abbreviation and logo from Education Settings.

    Returns default values if fields don't exist (requires bench migrate).
    """
    try:
        abbr = frappe.db.get_single_value(
            "Education Settings", "school_college_name_abbreviation"
        )
    except Exception:
        abbr = None

    try:
        logo = frappe.db.get_single_value("Education Settings", "school_college_logo")
    except Exception:
        logo = None

    # Fallback: try to get from Website Settings if Education Settings fields don't exist
    if not abbr:
        abbr = frappe.db.get_single_value("Website Settings", "app_name") or "EdTools"
    if not logo:
        logo = frappe.db.get_single_value("Website Settings", "app_logo")

    return {"name": abbr, "logo": logo}

@frappe.whitelist()
def get_student_programs(student):
    programs = frappe.db.get_list(
        "Program Enrollment",
        fields=["program", "name"],
        filters={"docstatus": 1, "student": student},
    )
    return programs

@frappe.whitelist()
def get_course_list_based_on_program(program_name):
    program = frappe.get_doc("Program", program_name)
    course_list = []
    for course in program.courses:
        course_list.append(course.course)
    return course_list

@frappe.whitelist()
def get_course_schedule_for_student(program_name, student_groups):
    # student_groups viene como lista de dicts [{'label': 'GRUPO-A'}, ...]
    # Alineado con student_portal_api: priorizar student_group; program opcional.
    if isinstance(student_groups, str):
        student_groups = json.loads(student_groups) if student_groups else []

    group_names = [sg.get("label") for sg in (student_groups or []) if sg and sg.get("label")]
    if not group_names:
        return []

    fields = [
        "schedule_date",
        "room",
        "course",
        "from_time",
        "to_time",
        "instructor",
        "title",
        "name",
        "color",
    ]
    schedule = []
    if program_name:
        schedule = frappe.get_all(
            "Course Schedule",
            fields=fields,
            filters={"program": program_name, "student_group": ["in", group_names]},
            order_by="schedule_date asc",
            ignore_permissions=True,
        )
    if not schedule:
        schedule = frappe.get_all(
            "Course Schedule",
            fields=fields,
            filters={"student_group": ["in", group_names]},
            order_by="schedule_date asc",
            ignore_permissions=True,
        )
    for row in schedule:
        row["class_schedule_color"] = row.get("class_schedule_color") or row.get("color")
    return schedule

@frappe.whitelist()
def apply_leave(leave_data, program_name):
    if isinstance(leave_data, str):
        leave_data = json.loads(leave_data)

    attendance_based_on_course_schedule = frappe.db.get_single_value(
        "Education Settings", "attendance_based_on_course_schedule"
    )
    if attendance_based_on_course_schedule:
        apply_leave_based_on_course_schedule(leave_data, program_name)
    else:
        apply_leave_based_on_student_group(leave_data, program_name)

@frappe.whitelist()
def get_student_invoices(student):
    """Get student fees/invoices.

    Uses the Fees doctype which always has the student field.
    Falls back to Sales Invoice if custom fields are configured.
    """
    student_invoices = []

    # Primary: Use Fees doctype (native to Education module)
    fees_list = frappe.db.get_list(
        "Fees",
        filters={
            "student": student,
            "docstatus": 1,
        },
        fields=[
            "name",
            "student",
            "student_name",
            "due_date",
            "posting_date",
            "fee_schedule",
            "outstanding_amount",
            "currency",
            "grand_total",
            "program",
        ],
        order_by="posting_date desc",
    )

    for fee in fees_list:
        # Determine status based on outstanding amount
        if fee.outstanding_amount <= 0:
            status = "Paid"
        elif fee.outstanding_amount < fee.grand_total:
            status = "Partly Paid"
        elif fee.due_date and getdate(fee.due_date) < getdate(today()):
            status = "Overdue"
        else:
            status = "Unpaid"

        symbol = get_currency_symbol(fee.get("currency") or "USD")

        invoice_data = {
            "status": status,
            "program": fee.program,
            "invoice": fee.name,
            "due_date": fee.due_date or "-",
            "payment_date": "-",
        }

        if status == "Paid":
            invoice_data["amount"] = symbol + " " + str(fee.grand_total)
            # Get payment date from Payment Entry
            invoice_data["payment_date"] = get_posting_date_from_fee_payment(fee.name) or fee.posting_date
            invoice_data["due_date"] = "-"
        else:
            invoice_data["amount"] = symbol + " " + str(fee.outstanding_amount)

        student_invoices.append(invoice_data)

    print_format = get_fees_print_format() or "Standard"

    return {"invoices": student_invoices, "print_format": print_format}


def get_posting_date_from_fee_payment(fee_name):
    """Get payment date for a Fee from Payment Entry Reference."""
    result = frappe.db.sql(
        """
        SELECT pe.posting_date
        FROM `tabPayment Entry` pe
        INNER JOIN `tabPayment Entry Reference` per ON pe.name = per.parent
        WHERE per.reference_doctype = 'Fees'
        AND per.reference_name = %s
        AND pe.docstatus = 1
        ORDER BY pe.posting_date DESC
        LIMIT 1
        """,
        (fee_name,),
        as_dict=1,
    )
    return result[0].posting_date if result else None


# ------------------------------------------------------------------
# FEE STRUCTURE ENDPOINTS (Financial Logic - Updated)
# ------------------------------------------------------------------

# --- CONFIGURACIÓN FINANCIERA ---
# Tasa mensual derivada de APR 13.12% (alineada con Excel Plan Amortizacion)
APR_ANNUAL = 0.1312  # 13.12%
INTEREST_RATE_MONTHLY = (1 + APR_ANNUAL) ** (1 / 12) - 1  # ~0.0103262

# --- CATEGORÍAS EXACTAS ---
CAT_INSCRIPCION = "Inscripción"      # Mes 1 (pago inicial)
CAT_TRADUCCION = "Traducción y equivalencia"  # Mes 2 (pago inicial)
CAT_GRADUACION = "Graduación"        # Último mes (junto con última cuota)
CAT_REGISTRO = "Registro"            # Va al capital financiado
CAT_INTERESES = "Intereses"          # Calculado
CAT_COSTO_PROGRAMA = "Costo de programa"  # Va al capital financiado

# Categorías que forman parte del capital (reciben interés)
CAPITAL_CATEGORIES = (CAT_REGISTRO, CAT_COSTO_PROGRAMA)
# Valores por defecto si no existen en Fee Structure
DEFAULT_INSCRIPCION = 100.0
DEFAULT_TRADUCCION = 200.0
DEFAULT_GRADUACION = 200.0

@frappe.whitelist()
def get_amount_distribution_based_on_fee_plan(
    components,
    total_amount=0,
    fee_plan="Monthly",
    academic_year=None,
    custom_installments=12, 
    initial_payment_amount=None,
    ignore_interest=False
):
    if isinstance(ignore_interest, str):
        ignore_interest = frappe.parse_json(ignore_interest)
    
    if isinstance(components, str): components = json.loads(components)

    if fee_plan != "Monthly" or not custom_installments:
        return legacy_distribution(fee_plan, total_amount, components, academic_year)

    try: n_total_rows = int(custom_installments)
    except: n_total_rows = 12
    if n_total_rows < 3: n_total_rows = 3 

    # 1. CLASIFICAR
    val_inscripcion = 0.0
    val_traduccion = 0.0
    val_graduacion = 0.0
    val_capital = 0.0
    
    for c in components:
        cat = c.get("fees_category")
        amount = flt(c.get("amount") or 0)
        
        if cat == CAT_INSCRIPCION: val_inscripcion += amount
        elif cat == CAT_TRADUCCION: val_traduccion += amount
        elif cat == CAT_GRADUACION: val_graduacion += amount
        elif cat == CAT_INTERESES: pass
        else: val_capital += amount # Registro va aqui

    # 2. CALCULAR
    try: n_total_rows = int(custom_installments)
    except: n_total_rows = 12
    if n_total_rows < 3: n_total_rows = 3 

    n_financial_months = n_total_rows - 2 
    monthly_finance_quota = 0.0
    total_finance_paid = 0.0
    
    if val_capital > 0:
        # 3. MODIFICAR AQUÍ: Lógica para ignorar interés
        if ignore_interest:
            # División simple del capital entre los meses financieros
            monthly_finance_quota = val_capital / n_financial_months
            total_finance_paid = val_capital
        else:
            # Lógica original con interés compuesto
            r = INTEREST_RATE_MONTHLY
            n = n_financial_months
            numerator = r * ((1 + r) ** n)
            denominator = ((1 + r) ** n) - 1
            if denominator != 0:
                monthly_finance_quota = val_capital * (numerator / denominator)
            else:
                monthly_finance_quota = val_capital
            total_finance_paid = monthly_finance_quota * n
            
    elif val_capital < 0:
        monthly_finance_quota = val_capital / n_financial_months
        total_finance_paid = val_capital
    
    calculated_interest = total_finance_paid - val_capital
    if calculated_interest < 0: calculated_interest = 0

    # 3. GENERAR TABLA
    final_month_list = []
    start_date = nowdate()

    # Mes 1
    final_month_list.append({
        "due_date": add_months(start_date, 1),
        "amount": val_inscripcion,
        "term": "Pago Inicial 1 (Inscripción)"
    })
    # Mes 2
    final_month_list.append({
        "due_date": add_months(start_date, 2),
        "amount": val_traduccion,
        "term": "Pago Inicial 2 (Traducción)"
    })
    # Meses 3..N
    for i in range(1, n_financial_months + 1):
        real_month_idx = i + 2
        this_amount = monthly_finance_quota
        if i == n_financial_months: this_amount += val_graduacion

        final_month_list.append({
            "due_date": add_months(start_date, real_month_idx),
            "amount": this_amount,
            "term": f"Cuota {i}/{n_financial_months}"
        })

    return {
        "distribution": final_month_list, 
        "new_total_interest": calculated_interest,
        "per_component_amount": {}
    }

def legacy_distribution(fee_plan, total_amount, components, academic_year):
    from frappe.utils import add_months, nowdate
    # ... (Legacy simplificado)
    distribution = []
    return {"distribution": distribution, "per_component_amount": {}}

@frappe.whitelist()
def make_fee_schedule(source_name, dialog_values, per_component_amount, total_amount):
    from frappe.model.mapper import get_mapped_doc
    
    if isinstance(dialog_values, str): dialog_values = json.loads(dialog_values)
    
    student_groups = dialog_values.get("student_groups", [])
    dist_total = sum(d.get("amount") for d in dialog_values.get("distribution", []))
    created_count = 0
    
    for dist in dialog_values.get("distribution", []):
        doc = get_mapped_doc("Fee Structure", source_name, {
            "Fee Structure": {"doctype": "Fee Schedule"},
            "Fee Component": {"doctype": "Fee Component"}
        })
        
        doc.due_date = dist.get("due_date")
        if dist.get("term"): doc.academic_term = dist.get("term")
        
        # Estudiantes
        for sg in student_groups:
            row = doc.append("student_groups", {})
            row.student_group = sg.get("student_group")
        
        # --- CORRECCIÓN DE TOTALES ---
        quota_amount = flt(dist.get("amount"))
        
        # 1. Prorrateo de componentes
        current_quota_ratio = 0
        if dist_total > 0:
            current_quota_ratio = quota_amount / dist_total
            
        comp_sum = 0
        for comp in doc.components:
            original_comp_amount = flt(comp.amount)
            new_comp_amount = original_comp_amount * current_quota_ratio
            comp.amount = flt(new_comp_amount, 2)
            comp_sum += comp.amount
            
        # Ajuste decimales
        diff = quota_amount - comp_sum
        if diff != 0 and doc.components:
            doc.components[-1].amount += diff
            
        # 2. FORZADO BRUTO DE TOTALES (Para arreglar el bug de $2492)
        doc.grand_total = quota_amount
        doc.outstanding_amount = quota_amount
        doc.base_grand_total = quota_amount
        
        # Si existe el campo 'total_amount' (que causó problemas antes), lo sobrescribimos
        if hasattr(doc, 'total_amount'):
            doc.total_amount = quota_amount
            
        # Si existe 'total_amount_per_student' (visto en tu imagen), lo sobrescribimos
        if hasattr(doc, 'total_amount_per_student'):
            doc.total_amount_per_student = quota_amount
            
        doc.save()
        created_count += 1
        
    return created_count

@frappe.whitelist()
def make_term_wise_fee_schedule(source_name, target_doc=None):
    from frappe.model.mapper import get_mapped_doc
    return get_mapped_doc("Fee Structure", source_name, {
        "Fee Structure": {"doctype": "Fee Schedule", "validation": {"docstatus": ["=", 1]}},
        "Fee Component": {"doctype": "Fee Component"}
    }, target_doc)


# ------------------------------------------------------------------
# PROGRAM ENROLLMENT ENDPOINTS
# ------------------------------------------------------------------

@frappe.whitelist()
def get_program_enrollments(program, academic_year=None, academic_term=None):
    """Get students enrolled in a program.

    Args:
        program: Program name (required)
        academic_year: Academic year filter (optional)
        academic_term: Academic term filter (optional)

    Returns:
        List of program enrollments with student details
    """
    filters = {
        "program": program,
        "docstatus": 1,  # Only submitted enrollments
    }

    if academic_year:
        filters["academic_year"] = academic_year

    if academic_term:
        filters["academic_term"] = academic_term

    enrollments = frappe.db.get_list(
        "Program Enrollment",
        filters=filters,
        fields=[
            "name",
            "student",
            "student_name",
            "program",
            "academic_year",
            "academic_term",
            "student_batch_name",
            "student_category",
            "enrollment_date",
        ],
        order_by="enrollment_date desc",
    )

    # Enrich with student details
    for enrollment in enrollments:
        student = frappe.db.get_value(
            "Student",
            enrollment.student,
            ["student_email_id", "student_mobile_number", "enabled"],
            as_dict=True,
        )
        if student:
            enrollment.update(student)

    return enrollments


@frappe.whitelist()
def get_enrolled_courses(program_enrollment):
    """Get courses enrolled for a program enrollment.

    Args:
        program_enrollment: Program Enrollment name (required)

    Returns:
        List of courses with enrollment details
    """
    # Get the program enrollment document
    enrollment = frappe.get_doc("Program Enrollment", program_enrollment)

    if not enrollment:
        frappe.throw(_("Program Enrollment {0} not found").format(program_enrollment))

    # Get courses from the enrollment's courses child table
    enrolled_courses = []

    for course_enrollment in enrollment.courses:
        course_data = {
            "course": course_enrollment.course,
            "course_name": frappe.db.get_value("Course", course_enrollment.course, "course_name"),
        }
        enrolled_courses.append(course_data)

    # If no courses in enrollment, get courses from the program
    if not enrolled_courses:
        program = frappe.get_doc("Program", enrollment.program)
        for program_course in program.courses:
            course_data = {
                "course": program_course.course,
                "course_name": frappe.db.get_value("Course", program_course.course, "course_name"),
                "required": program_course.required,
            }
            enrolled_courses.append(course_data)

    return {
        "program_enrollment": program_enrollment,
        "student": enrollment.student,
        "student_name": enrollment.student_name,
        "program": enrollment.program,
        "academic_year": enrollment.academic_year,
        "academic_term": enrollment.academic_term,
        "courses": enrolled_courses,
    }


# ------------------------------------------------------------------
# ATTENDANCE ENDPOINTS (Ported from Education develop branch)
# ------------------------------------------------------------------

@frappe.whitelist()
def get_student_attendance(student, student_group=None, from_date=None, to_date=None):
    """Get attendance records for a student.

    Args:
        student: Student ID (required)
        student_group: Student Group filter (optional)
        from_date: Start date filter (optional)
        to_date: End date filter (optional)

    Returns:
        List of attendance records
    """
    filters = {
        "student": student,
        "docstatus": 1,
    }

    if student_group:
        filters["student_group"] = student_group

    if from_date and to_date:
        filters["date"] = ["between", [from_date, to_date]]
    elif from_date:
        filters["date"] = [">=", from_date]
    elif to_date:
        filters["date"] = ["<=", to_date]

    attendance_records = frappe.db.get_list(
        "Student Attendance",
        filters=filters,
        fields=[
            "name",
            "student",
            "student_name",
            "course_schedule",
            "student_group",
            "date",
            "status",
            "leave_application",
        ],
        order_by="date desc",
    )

    return attendance_records


@frappe.whitelist()
def get_attendance_percentage(student, student_group=None, from_date=None, to_date=None):
    """Calculate attendance percentage for a student.

    Args:
        student: Student ID (required)
        student_group: Student Group filter (optional)
        from_date: Start date filter (optional)
        to_date: End date filter (optional)

    Returns:
        dict with total_classes, present_count, absent_count, leave_count, and percentage
    """
    filters = {
        "student": student,
        "docstatus": 1,
    }

    if student_group:
        filters["student_group"] = student_group

    if from_date and to_date:
        filters["date"] = ["between", [from_date, to_date]]
    elif from_date:
        filters["date"] = [">=", from_date]
    elif to_date:
        filters["date"] = ["<=", to_date]

    attendance_records = frappe.db.get_list(
        "Student Attendance",
        filters=filters,
        fields=["status"],
    )

    total_classes = len(attendance_records)
    present_count = sum(1 for r in attendance_records if r.status == "Present")
    absent_count = sum(1 for r in attendance_records if r.status == "Absent")
    leave_count = sum(1 for r in attendance_records if r.status == "Leave")

    percentage = (present_count / total_classes * 100) if total_classes > 0 else 0

    return {
        "total_classes": total_classes,
        "present_count": present_count,
        "absent_count": absent_count,
        "leave_count": leave_count,
        "percentage": round(percentage, 2),
    }


# ------------------------------------------------------------------
# COURSE & INSTRUCTOR ENDPOINTS (Ported from Education develop branch)
# ------------------------------------------------------------------

@frappe.whitelist()
def get_course_topics(course):
    """Get topics for a course.

    Args:
        course: Course name (required)

    Returns:
        List of topics with their content
    """
    course_doc = frappe.get_doc("Course", course)

    topics = []
    for topic_item in course_doc.topics:
        topic_data = {
            "topic": topic_item.topic,
            "topic_name": frappe.db.get_value("Topic", topic_item.topic, "topic_name"),
        }

        # Get topic contents
        topic_doc = frappe.get_doc("Topic", topic_item.topic)
        contents = []
        for content_item in topic_doc.topic_content:
            content_data = {
                "content_type": content_item.content_type,
                "content": content_item.content,
            }
            contents.append(content_data)

        topic_data["contents"] = contents
        topics.append(topic_data)

    return {
        "course": course,
        "course_name": course_doc.course_name,
        "topics": topics,
    }


@frappe.whitelist()
def get_instructor_courses(instructor, academic_year=None, academic_term=None):
    """Get courses taught by an instructor.

    Args:
        instructor: Instructor ID (required)
        academic_year: Academic year filter (optional)
        academic_term: Academic term filter (optional)

    Returns:
        List of courses with schedule details
    """
    filters = {
        "instructor": instructor,
    }

    if academic_year:
        # Get course schedules filtered by programs in this academic year
        filters["schedule_date"] = [">=", frappe.db.get_value(
            "Academic Year", academic_year, "year_start_date"
        )]

    course_schedules = frappe.db.get_list(
        "Course Schedule",
        filters=filters,
        fields=[
            "name",
            "course",
            "program",
            "student_group",
            "room",
            "schedule_date",
            "from_time",
            "to_time",
        ],
        order_by="schedule_date desc",
    )

    # Get unique courses
    courses = {}
    for schedule in course_schedules:
        course_key = schedule.course
        if course_key not in courses:
            course_name = frappe.db.get_value("Course", schedule.course, "course_name")
            courses[course_key] = {
                "course": schedule.course,
                "course_name": course_name,
                "programs": set(),
                "student_groups": set(),
                "schedules": [],
            }

        courses[course_key]["programs"].add(schedule.program)
        courses[course_key]["student_groups"].add(schedule.student_group)
        courses[course_key]["schedules"].append({
            "schedule_date": schedule.schedule_date,
            "from_time": schedule.from_time,
            "to_time": schedule.to_time,
            "room": schedule.room,
            "student_group": schedule.student_group,
        })

    # Convert sets to lists for JSON serialization
    result = []
    for course_data in courses.values():
        course_data["programs"] = list(course_data["programs"])
        course_data["student_groups"] = list(course_data["student_groups"])
        result.append(course_data)

    return result


# ------------------------------------------------------------------
# ASSESSMENT & RESULTS ENDPOINTS (Ported from Education develop branch)
# ------------------------------------------------------------------

@frappe.whitelist()
def get_student_results(student, program=None, academic_year=None, academic_term=None):
    """Get assessment results for a student.

    Args:
        student: Student ID (required)
        program: Program filter (optional)
        academic_year: Academic year filter (optional)
        academic_term: Academic term filter (optional)

    Returns:
        List of assessment results with details
    """
    filters = {
        "student": student,
        "docstatus": 1,
    }

    if program:
        filters["program"] = program

    if academic_year:
        filters["academic_year"] = academic_year

    if academic_term:
        filters["academic_term"] = academic_term

    results = frappe.db.get_list(
        "Assessment Result",
        filters=filters,
        fields=[
            "name",
            "student",
            "student_name",
            "assessment_plan",
            "course",
            "program",
            "academic_year",
            "academic_term",
            "total_score",
            "maximum_score",
            "grade",
            "grading_scale",
        ],
        order_by="creation desc",
    )

    # Enrich with assessment plan details
    for result in results:
        plan = frappe.db.get_value(
            "Assessment Plan",
            result.assessment_plan,
            ["assessment_name", "assessment_group", "assessment_criteria"],
            as_dict=True,
        )
        if plan:
            result.update(plan)

        # Get course name
        if result.course:
            result["course_name"] = frappe.db.get_value("Course", result.course, "course_name")

    return results


@frappe.whitelist()
def get_student_average(student, program=None, academic_year=None, academic_term=None):
    """Calculate student's average grade across assessments.

    Args:
        student: Student ID (required)
        program: Program filter (optional)
        academic_year: Academic year filter (optional)
        academic_term: Academic term filter (optional)

    Returns:
        dict with average_score, average_percentage, total_assessments, and grade
    """
    filters = {
        "student": student,
        "docstatus": 1,
    }

    if program:
        filters["program"] = program

    if academic_year:
        filters["academic_year"] = academic_year

    if academic_term:
        filters["academic_term"] = academic_term

    results = frappe.db.get_list(
        "Assessment Result",
        filters=filters,
        fields=[
            "total_score",
            "maximum_score",
            "grading_scale",
        ],
    )

    if not results:
        return {
            "average_score": 0,
            "average_percentage": 0,
            "total_assessments": 0,
            "grade": None,
        }

    total_score = sum(flt(r.total_score) for r in results)
    maximum_score = sum(flt(r.maximum_score) for r in results)
    total_assessments = len(results)

    average_percentage = (total_score / maximum_score * 100) if maximum_score > 0 else 0
    average_score = total_score / total_assessments if total_assessments > 0 else 0

    # Get grade based on average percentage using the first grading scale found
    grade = None
    grading_scale = results[0].get("grading_scale") if results else None
    if grading_scale:
        grade_intervals = frappe.db.get_list(
            "Grading Scale Interval",
            filters={"parent": grading_scale},
            fields=["grade_code", "threshold"],
            order_by="threshold desc",
        )
        for interval in grade_intervals:
            if average_percentage >= flt(interval.threshold):
                grade = interval.grade_code
                break

    return {
        "average_score": round(average_score, 2),
        "average_percentage": round(average_percentage, 2),
        "total_assessments": total_assessments,
        "total_score": round(total_score, 2),
        "maximum_score": round(maximum_score, 2),
        "grade": grade,
    }


# ------------------------------------------------------------------
# ASSESSMENT RESULT TOOL - Letter grade support (edtools_core)
# ------------------------------------------------------------------

def _get_grading_scale_intervals(grading_scale):
    """Intervals for a Grading Scale (child table Grading Scale Interval)."""
    grading_scale = (grading_scale or "").strip()
    if not grading_scale:
        return []
    return frappe.get_all(
        "Grading Scale Interval",
        filters={"parent": grading_scale},
        fields=["grade_code", "threshold"],
        order_by="threshold desc",
    )


@frappe.whitelist()
def get_grading_scale_letter_options(assessment_plan):
    """Returns letter grade options from the Assessment Plan's grading scale.
    Used by the Assessment Result Tool to show a letter dropdown instead of numeric input.

    Args:
        assessment_plan: Assessment Plan name

    Returns:
        List of {grade_code, threshold} sorted by threshold descending (A first).
        Empty list if no grading scale or no intervals (fallback to numeric input).
    """
    if not assessment_plan:
        return []
    grading_scale = frappe.db.get_value("Assessment Plan", assessment_plan, "grading_scale")
    return _get_grading_scale_intervals(grading_scale)


@frappe.whitelist()
def get_grading_scale_letter_options_for_scale(grading_scale):
    """Same as letter options but by grading scale name (for Assessment Result form)."""
    return _get_grading_scale_intervals(grading_scale)


@frappe.whitelist()
def get_score_for_grade_code(grading_scale, grade_code, maximum_score):
    """Numeric score on the row (0..maximum_score) that matches the scale threshold for this letter.

    Uses the lowest threshold among intervals with the same grade_code (minimum points for that grade).
    Used when the user picks a letter in Assessment Result; server validate_grade still derives letter from score.
    """
    grading_scale = (grading_scale or "").strip()
    if not grading_scale or grade_code is None:
        return None
    code = cstr(grade_code).strip()
    if not code:
        return None
    maximum_score = flt(maximum_score)
    if maximum_score <= 0:
        return None

    rows = frappe.get_all(
        "Grading Scale Interval",
        filters={"parent": grading_scale, "grade_code": code},
        fields=["threshold"],
        order_by="threshold asc",
    )
    if not rows:
        for row in frappe.get_all(
            "Grading Scale Interval",
            filters={"parent": grading_scale},
            fields=["grade_code", "threshold"],
        ):
            if cstr(row.grade_code).strip().upper() == code.upper():
                rows = [{"threshold": row.threshold}]
                break
    if not rows:
        return None

    threshold = flt(rows[0].threshold)
    raw = threshold / 100.0 * maximum_score
    precision = cint(frappe.get_system_settings("float_precision")) or 3
    return flt(raw, precision)


# ------------------------------------------------------------------
# TOOL ENDPOINTS (Ported from Education develop branch)
# ------------------------------------------------------------------

@frappe.whitelist()
def get_students_for_program_enrollment(academic_year, academic_term=None, program=None, student_batch=None):
    """Get students for program enrollment tool.

    Args:
        academic_year: Academic year (required)
        academic_term: Academic term filter (optional)
        program: Program filter (optional)
        student_batch: Student batch filter (optional)

    Returns:
        List of students eligible for enrollment
    """
    filters = {"enabled": 1}

    students = frappe.db.get_list(
        "Student",
        filters=filters,
        fields=[
            "name",
            "student_name",
            "student_email_id",
            "student_mobile_number",
        ],
        order_by="student_name asc",
    )

    # Filter out students already enrolled in the program for this academic year
    if program and academic_year:
        enrolled_students = frappe.db.get_list(
            "Program Enrollment",
            filters={
                "program": program,
                "academic_year": academic_year,
                "docstatus": ["!=", 2],  # Not cancelled
            },
            fields=["student"],
            pluck="student",
        )

        students = [s for s in students if s.name not in enrolled_students]

    return students


@frappe.whitelist()
def get_courses_for_student_group(program, academic_term=None):
    """Get courses for student group creation tool.

    Args:
        program: Program name (required)
        academic_term: Academic term filter (optional)

    Returns:
        List of courses in the program
    """
    program_doc = frappe.get_doc("Program", program)

    courses = []
    for program_course in program_doc.courses:
        course_data = {
            "course": program_course.course,
            "course_name": frappe.db.get_value("Course", program_course.course, "course_name"),
            "required": program_course.required,
        }
        courses.append(course_data)

    return courses


@frappe.whitelist()
def get_students_for_assessment_result(student_group, assessment_plan=None):
    """Get students for assessment result tool.

    Args:
        student_group: Student Group name (required)
        assessment_plan: Assessment Plan filter (optional)

    Returns:
        List of students with their existing assessment results
    """
    # Get students from the student group
    student_group_doc = frappe.get_doc("Student Group", student_group)

    students = []
    for student_entry in student_group_doc.students:
        student_data = {
            "student": student_entry.student,
            "student_name": student_entry.student_name,
            "group_roll_number": student_entry.group_roll_number,
        }

        # Get existing assessment result if assessment_plan is provided
        if assessment_plan:
            existing_result = frappe.db.get_value(
                "Assessment Result",
                filters={
                    "student": student_entry.student,
                    "assessment_plan": assessment_plan,
                    "docstatus": ["!=", 2],
                },
                fieldname=["name", "total_score", "grade"],
                as_dict=True,
            )
            if existing_result:
                student_data["assessment_result"] = existing_result.name
                student_data["total_score"] = existing_result.total_score
                student_data["grade"] = existing_result.grade

        students.append(student_data)

    return students


# ------------------------------------------------------------------
# REPORT CARD ENDPOINTS (Ported from Education develop branch)
# ------------------------------------------------------------------

@frappe.whitelist()
def get_report_card_data(student, academic_year=None, academic_term=None):
    """Get report card data for a student.

    Args:
        student: Student ID (required)
        academic_year: Academic year filter (optional)
        academic_term: Academic term filter (optional)

    Returns:
        dict with student info, courses, grades, attendance, and summary
    """
    # Get student info
    student_doc = frappe.get_doc("Student", student)

    # Get current enrollment
    enrollment_filters = {"student": student, "docstatus": 1}
    if academic_year:
        enrollment_filters["academic_year"] = academic_year
    if academic_term:
        enrollment_filters["academic_term"] = academic_term

    enrollment = frappe.db.get_value(
        "Program Enrollment",
        filters=enrollment_filters,
        fieldname=["name", "program", "academic_year", "academic_term", "student_batch_name"],
        as_dict=True,
        order_by="creation desc",
    )

    if not enrollment:
        return {
            "student": student,
            "student_name": student_doc.student_name,
            "message": _("No enrollment found for the specified criteria"),
        }

    # Get assessment results
    result_filters = {"student": student, "docstatus": 1}
    if academic_year:
        result_filters["academic_year"] = academic_year
    if academic_term:
        result_filters["academic_term"] = academic_term

    assessment_results = frappe.db.get_list(
        "Assessment Result",
        filters=result_filters,
        fields=[
            "name",
            "course",
            "assessment_plan",
            "total_score",
            "maximum_score",
            "grade",
            "grading_scale",
        ],
        order_by="course asc",
    )

    # Group results by course
    courses = {}
    for result in assessment_results:
        course = result.course
        if course not in courses:
            courses[course] = {
                "course": course,
                "course_name": frappe.db.get_value("Course", course, "course_name"),
                "assessments": [],
                "total_score": 0,
                "maximum_score": 0,
            }

        courses[course]["assessments"].append({
            "assessment_plan": result.assessment_plan,
            "score": result.total_score,
            "maximum_score": result.maximum_score,
            "grade": result.grade,
        })
        courses[course]["total_score"] += flt(result.total_score)
        courses[course]["maximum_score"] += flt(result.maximum_score)

    # Calculate course grades
    for course_data in courses.values():
        if course_data["maximum_score"] > 0:
            course_data["percentage"] = round(
                course_data["total_score"] / course_data["maximum_score"] * 100, 2
            )
        else:
            course_data["percentage"] = 0

    # Get attendance summary
    attendance_filters = {"student": student, "docstatus": 1}
    if academic_year:
        # Get date range from academic year
        year_dates = frappe.db.get_value(
            "Academic Year", academic_year, ["year_start_date", "year_end_date"], as_dict=True
        )
        if year_dates:
            attendance_filters["date"] = ["between", [year_dates.year_start_date, year_dates.year_end_date]]

    attendance_records = frappe.db.get_list(
        "Student Attendance",
        filters=attendance_filters,
        fields=["status"],
    )

    total_classes = len(attendance_records)
    present_count = sum(1 for r in attendance_records if r.status == "Present")
    absent_count = sum(1 for r in attendance_records if r.status == "Absent")
    leave_count = sum(1 for r in attendance_records if r.status == "Leave")

    attendance_percentage = (present_count / total_classes * 100) if total_classes > 0 else 0

    # Calculate overall summary
    total_score = sum(c["total_score"] for c in courses.values())
    maximum_score = sum(c["maximum_score"] for c in courses.values())
    overall_percentage = (total_score / maximum_score * 100) if maximum_score > 0 else 0

    return {
        "student": student,
        "student_name": student_doc.student_name,
        "program": enrollment.program,
        "academic_year": enrollment.academic_year,
        "academic_term": enrollment.academic_term,
        "student_batch": enrollment.student_batch_name,
        "courses": list(courses.values()),
        "attendance": {
            "total_classes": total_classes,
            "present": present_count,
            "absent": absent_count,
            "leave": leave_count,
            "percentage": round(attendance_percentage, 2),
        },
        "summary": {
            "total_score": round(total_score, 2),
            "maximum_score": round(maximum_score, 2),
            "overall_percentage": round(overall_percentage, 2),
            "total_courses": len(courses),
        },
    }


@frappe.whitelist()
def get_student_report_card(student, academic_year=None, academic_term=None):
    """Get student report card (alias for get_report_card_data).

    Args:
        student: Student ID (required)
        academic_year: Academic year filter (optional)
        academic_term: Academic term filter (optional)

    Returns:
        Report card data
    """
    return get_report_card_data(student, academic_year, academic_term)

@frappe.whitelist()
def get_ordered_student_fees(student):
    """Obtiene todas las Fees pendientes ordenadas por fecha de vencimiento (due_date asc).
    Order: overdue first, then future. Used by Payment Entry Client Script for cascade distribution."""
    return frappe.db.get_list("Fees",
        filters={
            "student": student,
            "docstatus": 1,
            "outstanding_amount": [">", 0]
        },
        fields=["name", "outstanding_amount", "due_date"],
        order_by="due_date asc, creation asc"
    )

@frappe.whitelist()
def get_students_by_group(student_group):
    return frappe.db.get_list(
        'Student Group Student',
        filters={'parent': student_group},
        pluck='student'
    )


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def fetch_students_flexible(doctype, txt, searchfield, start, page_len, filters):
    """
    Búsqueda flexible de estudiantes para añadir manualmente en Student Group.
    Primero intenta con los filtros completos; si no hay resultados, amplía a solo año/término académico.
    """
    from edtools_core.overrides.student_group import get_program_enrollment

    if filters.get("group_based_on") == "Activity":
        # Activity: mostrar todos los estudiantes (búsqueda libre)
        return frappe.db.sql(
            """select name, student_name from tabStudent
            where (`{0}` LIKE %s or student_name LIKE %s)
            order by idx desc, name
            limit %s offset %s""".format(searchfield),
            ("%%%s%%" % txt, "%%%s%%" % txt, page_len, start),
        )

    academic_year = filters.get("academic_year")

    enrolled_students = get_program_enrollment(
        academic_year,
        filters.get("academic_term"),
        filters.get("program"),
        filters.get("batch"),
        filters.get("student_category"),
        filters.get("course"),
    )
    student_group_name = filters.get("student_group")
    if student_group_name:
        already_in_group = frappe.db.sql_list(
            """select student from `tabStudent Group Student` where parent=%s""",
            (student_group_name,),
        )
        students = [
            d.student for d in (enrolled_students or [])
            if d.student not in already_in_group
        ]
    else:
        students = [d.student for d in (enrolled_students or [])]

    # Fallback: si no hay resultados con filtros completos, intentar solo año + término
    if not students and (filters.get("program") or filters.get("batch") or filters.get("student_category") or filters.get("course")):
        enrolled_students = get_program_enrollment(
            academic_year,
            filters.get("academic_term"),
            None,
            None,
            None,
            None,
        )
        if student_group_name and enrolled_students:
            already_in_group = frappe.db.sql_list(
                """select student from `tabStudent Group Student` where parent=%s""",
                (student_group_name,),
            )
            students = [d.student for d in enrolled_students if d.student not in already_in_group]
        else:
            students = [d.student for d in (enrolled_students or [])]

    if not students:
        students = [""]

    return frappe.db.sql(
        """select name, student_name from tabStudent
        where name in ({0}) and (`{1}` LIKE %s or student_name LIKE %s)
        order by idx desc, name
        limit %s offset %s""".format(
            ", ".join(["%s"] * len(students)), searchfield
        ),
        tuple(students + ["%%%s%%" % txt, "%%%s%%" % txt, page_len, start]),
    )

# ------------------------------------------------------------------
# STUDENT FINANCIAL TOOL - LÓGICA DE NEGOCIO
# ------------------------------------------------------------------

@frappe.whitelist()
def get_structure_components(fee_structure):
    """Trae los componentes de la estructura seleccionada."""
    doc = frappe.get_doc("Fee Structure", fee_structure)
    
    # 1. Calculamos el total manualmente (evita error grand_total)
    total_calculado = sum(flt(c.amount) for c in doc.components)

    # 2. Obtenemos la moneda de forma segura (evita error currency)
    # Si no tiene campo currency, asumimos "USD"
    moneda = doc.get("currency") or "USD"

    return {
        "program": doc.program,
        "academic_year": doc.academic_year,
        "components": doc.components,
        "grand_total": total_calculado,
        "currency": moneda
    }

def _classify_fee_components(components):
    """
    Clasifica componentes de Fee Structure en inscripción, traducción, graduación,
    capital (financiado) y opcionales (ej. Certificado).

    Los descuentos (Beca, montos negativos) REDUCEN el capital.
    Solo los montos positivos fuera de capital van a opcionales (ej. Certificado).
    """
    from frappe.utils import flt

    val_inscripcion = 0.0
    val_traduccion = 0.0
    val_graduacion = 0.0
    val_capital = 0.0
    optional_items = []  # [(fees_category, description, amount), ...]

    for c in components:
        cat = (c.get("fees_category") or "").strip()
        amount = flt(c.get("amount") or 0)
        desc = (c.get("description") or cat or "Otros").strip()

        if cat == CAT_INTERESES:
            continue
        elif cat == CAT_INSCRIPCION:
            val_inscripcion += amount
        elif cat == CAT_TRADUCCION:
            val_traduccion += amount
        elif cat == CAT_GRADUACION:
            val_graduacion += amount
        elif cat in CAPITAL_CATEGORIES:
            val_capital += amount
        elif amount < 0:
            # Descuentos (Beca, etc.) REDUCEN el capital financiado
            val_capital += amount
        else:
            # Montos positivos no-capital (ej. Certificado) → opcional
            optional_items.append((cat, desc, amount))

    # Sin valores por defecto: usar solo lo definido en componentes.
    # Si Traducción/Graduación/Inscripción no están o tienen monto 0, se usa 0.
    # Esto permite descuentos flexibles (ej. quitar Traducción y Graduación = -400).

    # Capital no puede ser negativo (beca mayor que costo)
    val_capital = max(0.0, flt(val_capital, 2))

    return val_inscripcion, val_traduccion, val_graduacion, val_capital, optional_items


@frappe.whitelist()
def calculate_special_plan(components, capital_installments, start_date, apply_interest=0):
    """
    Calcula el plan financiero. Usa valores de la Fee Structure cuando existan;
    soporta componentes opcionales (ej. Certificado) como pagos adicionales.

    Con y sin interés: inscripción (mes 0), traducción (mes 1 si hay monto), capital desde mes 2.
    Sin interés: las N cuotas reparten solo ``val_capital``; TyE y graduación no se diluyen en las cuotas;
    la graduación se suma a la última cuota (tipo Capital+Graduacion) como en el modo con interés.
    """
    from frappe.utils import getdate, add_months, flt, cint
    import json

    # 1. LIMPIEZA DE DATOS
    if isinstance(components, str):
        components = json.loads(components)
    capital_installments = int(capital_installments)
    start_date = getdate(start_date)

    if isinstance(apply_interest, str):
        if apply_interest.lower() == 'true':
            apply_interest = True
        elif apply_interest.lower() == 'false':
            apply_interest = False
        else:
            apply_interest = bool(cint(apply_interest))
    else:
        apply_interest = bool(apply_interest)

    # 2. Clasificar componentes (flexible: Fee Structure define los montos)
    val_inscripcion, val_traduccion, val_graduacion, val_capital, optional_items = _classify_fee_components(
        components
    )

    schedule = []
    total_interest_generated = 0.0

    # Validar capital_installments
    if capital_installments < 1:
        frappe.throw(_("El número de cuotas debe ser al menos 1."))

    if apply_interest:
        # --- MODO CON INTERÉS: Estructura actual ---
        # Inscripción (mes 0), Traducción (mes 1), Cuotas capital (mes 2+), Graduación en última
        if val_inscripcion > 0:
            schedule.append({
                "term": "Pago Inicial 1 (Inscripción)",
                "due_date": start_date,
                "amount": flt(val_inscripcion, 2),
                "type": "Inscripcion",
            })

        if val_traduccion > 0:
            schedule.append({
                "term": "Pago Inicial 2 (Traducción)",
                "due_date": add_months(start_date, 1),
                "amount": flt(val_traduccion, 2),
                "type": "Traduccion",
            })

        first_capital_month = 2
        for cat, desc, amount in optional_items:
            if amount > 0:
                schedule.append({
                    "term": desc or cat,
                    "due_date": add_months(start_date, first_capital_month),
                    "amount": flt(amount, 2),
                    "type": "Otros",
                    "fees_category": cat,
                    "description": desc or cat,
                })

        monthly_capital = 0.0
        if val_capital > 0:
            r = INTEREST_RATE_MONTHLY
            n = capital_installments
            numerator = r * ((1 + r) ** n)
            denominator = ((1 + r) ** n) - 1
            if denominator != 0:
                monthly_capital = val_capital * (numerator / denominator)
            else:
                monthly_capital = val_capital
            total_pagado = monthly_capital * n
            total_interest_generated = total_pagado - val_capital

        total_interest_generated = flt(total_interest_generated, 2)
        current_date = add_months(start_date, first_capital_month)

        for i in range(1, capital_installments + 1):
            is_last = (i == capital_installments)
            amount = monthly_capital
            term_name = f"Cuota {i}/{capital_installments}"
            row_type = "Capital"

            if is_last and val_graduacion > 0:
                amount += val_graduacion
                row_type = "Capital+Graduacion"
                term_name += " + Graduación"

            schedule.append({
                "term": term_name,
                "due_date": current_date,
                "amount": flt(amount, 2),
                "type": row_type,
                "graduacion_amount": flt(val_graduacion, 2) if is_last and row_type == "Capital+Graduacion" else 0,
            })
            current_date = add_months(current_date, 1)

    else:
        # --- MODO SIN INTERÉS: misma forma de calendario que con interés ---
        # Inscripción mes 0, TyE mes 1 (si aplica), capital desde mes 2 repartiendo SOLO val_capital
        # en N cuotas; graduación NO se diluye: va en la última cuota (Capital+Graduacion).
        if val_inscripcion > 0:
            schedule.append({
                "term": "Pago Inicial 1 (Inscripción)",
                "due_date": start_date,
                "amount": flt(val_inscripcion, 2),
                "type": "Inscripcion",
            })

        if val_traduccion > 0:
            schedule.append({
                "term": "Pago Inicial 2 (Traducción)",
                "due_date": add_months(start_date, 1),
                "amount": flt(val_traduccion, 2),
                "type": "Traduccion",
            })

        first_capital_month = 2
        for cat, desc, amount in optional_items:
            if amount > 0:
                schedule.append({
                    "term": desc or cat,
                    "due_date": add_months(start_date, first_capital_month),
                    "amount": flt(amount, 2),
                    "type": "Otros",
                    "fees_category": cat,
                    "description": desc or cat,
                })

        if val_capital > 0 and capital_installments > 0:
            cuota_uniforme = flt(val_capital / capital_installments, 2)
            total_redondeado = cuota_uniforme * (capital_installments - 1)
            ultima_cuota_base = flt(val_capital - total_redondeado, 2)

            current_date = add_months(start_date, first_capital_month)
            for i in range(1, capital_installments + 1):
                is_last = (i == capital_installments)
                amount = ultima_cuota_base if is_last else cuota_uniforme
                term_name = f"Cuota {i}/{capital_installments}"
                row_type = "Capital"
                grad_amt = 0.0

                if is_last and val_graduacion > 0:
                    amount = flt(amount + val_graduacion, 2)
                    row_type = "Capital+Graduacion"
                    term_name += " + Graduación"
                    grad_amt = flt(val_graduacion, 2)

                schedule.append({
                    "term": term_name,
                    "due_date": current_date,
                    "amount": amount,
                    "type": row_type,
                    "graduacion_amount": grad_amt,
                })
                current_date = add_months(current_date, 1)

    return {"schedule": schedule, "total_interest": total_interest_generated}


def _coerce_financial_tool_text(val, default=""):
    """Convierte valores del formulario (str o JSON traducible tipo dict) a str para campos Data/Link/Small Text."""
    if val is None:
        return default
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, dict):
        for v in val.values():
            if isinstance(v, str) and v.strip():
                return v.strip()
        return default
    return cstr(val).strip() or default


def _coerce_financial_tool_date(val):
    """Normaliza fechas del plan (str / date) para evitar comparaciones date vs str en validaciones."""
    if val is None or val == "":
        return None
    return getdate(val)


def _student_name_for_financial_tool(student_id):
    if not student_id:
        return "—"
    return frappe.db.get_value("Student", student_id, "student_name") or cstr(student_id)


def _financial_tool_batch_status_label(status_key):
    return {
        "ok": _("Éxito"),
        "no_enrollment": _("Sin Program Enrollment"),
        "sin_id": _("Sin ID de estudiante"),
        "error": _("Error"),
        "incomplete": _("Incompleto"),
    }.get(status_key, cstr(status_key))


def _create_and_submit_inscription_payment_entry(fee_name: str) -> str:
    """
    Crea y presenta un Payment Entry (Receive, Student) contra una Fee de inscripción,
    con Mode of Payment Stripe y cuenta destino según configuración del sitio (igual que stripe_payment).
    Devuelve el name del PE, cadena vacía si no hay nada que cobrar (outstanding 0).
    """
    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

    from edtools_core.stripe_payment import _get_stripe_mode_of_payment, _get_stripe_paid_to_account

    fee_row = frappe.db.get_value(
        "Fees",
        fee_name,
        ["name", "docstatus", "outstanding_amount", "company", "student"],
        as_dict=True,
    )
    if not fee_row or cint(fee_row.docstatus) != 1:
        frappe.throw(_("La fee {0} no existe o no está enviada.").format(fee_name))
    if flt(fee_row.outstanding_amount) <= 0:
        return ""

    pe = get_payment_entry(
        "Fees",
        fee_name,
        party_type="Student",
        payment_type="Receive",
        ignore_permissions=True,
    )

    mode_of_payment = _get_stripe_mode_of_payment() or "Stripe"
    pe.mode_of_payment = mode_of_payment

    paid_to = _get_stripe_paid_to_account()
    if not paid_to:
        paid_to = frappe.db.get_value(
            "Mode of Payment Account",
            {"parent": mode_of_payment, "company": fee_row.company},
            "default_account",
        )
    if not paid_to:
        frappe.throw(
            _(
                "Cuenta destino Stripe no configurada. Defina stripe_paid_to_account (site_config/env) "
                "o la cuenta en Mode of Payment Account para '{0}' y compañía {1}."
            ).format(mode_of_payment, fee_row.company)
        )
    pe.paid_to = paid_to

    auto_note = _("Inscripción – generado automáticamente (Student Financial Tool)")
    pe.remarks = "\n".join(x for x in [(pe.remarks or "").strip(), auto_note] if x).strip()
    if not (pe.reference_no or "").strip():
        pe.reference_no = f"AUTO-SFT-{fee_name}"

    pe.set_missing_values()
    pe.set_missing_ref_details(force=True)
    pe.set_amounts()

    pe.insert(ignore_permissions=True)
    pe.submit()

    return pe.name


def _build_financial_tool_batch_summary_html(results):
    headers = [_("Estudiante"), _("Fees creados"), _("PE inscripción"), _("Estado"), _("Detalle")]
    rows_html = []
    for r in results:
        pe_cell = ""
        if r.get("payment_entry"):
            pe_nm = cstr(r.get("payment_entry"))
            pe_cell = "<a href='/app/payment-entry/{0}'>{1}</a>".format(
                quote(pe_nm, safe=""),
                escape_html(pe_nm),
            )
        elif r.get("inscription_pe_error"):
            pe_cell = "<span class='text-danger'>{0}</span>".format(
                escape_html(cstr(r.get("inscription_pe_error"))[:200])
            )
        rows_html.append(
            "<tr><td>{name}</td><td class='text-right'>{count}</td><td>{pe}</td><td>{status}</td><td>{detail}</td></tr>".format(
                name=escape_html(cstr(r.get("student_name") or "")),
                count=cint(r.get("fees_count") or 0),
                pe=pe_cell,
                status=escape_html(_financial_tool_batch_status_label(r.get("status_key"))),
                detail=escape_html(cstr(r.get("detail") or "")[:500]),
            )
        )
    thead = "<thead><tr>" + "".join("<th>{}</th>".format(escape_html(h)) for h in headers) + "</tr></thead>"
    tbody = "<tbody>" + "".join(rows_html) + "</tbody>"
    return (
        "<div class='financial-tool-batch-summary'>"
        "<table class='table table-bordered table-condensed' style='margin-bottom:0'>"
        f"{thead}{tbody}</table></div>"
    )


@frappe.whitelist()
def generate_batch_records(student_group, fee_structure, components, schedule_data, students=None):
    """
    Genera Fee Schedule + Fees para estudiantes del grupo.

    Si se pasa ``students`` (lista JSON de IDs de Student), solo se procesan esos alumnos
    (deben pertenecer al grupo activo). Útil con **Student Financial Tool** tras personalizar la tabla.
    """
    import json
    import traceback

    ensure_local_lang_for_num2words(None, None)

    # 1. DECODIFICAR Y VALIDAR
    if isinstance(components, str):
        components = json.loads(components)
    if isinstance(schedule_data, str):
        schedule_data = json.loads(schedule_data)
    if isinstance(students, str) and students.strip():
        students = json.loads(students)
    elif isinstance(students, str):
        students = None

    if not components:
        frappe.throw("❌ ERROR: Lista de componentes vacía.")
    if not schedule_data:
        frappe.throw("❌ ERROR: Plan de pagos vacío.")

    # 2. Normalizar fechas (evita fallos con MM-DD-YYYY o formatos del frontend)
    for row in schedule_data:
        coerced = _coerce_financial_tool_date(row.get("due_date"))
        if coerced is not None:
            row["due_date"] = coerced

    total_schedule_amount = sum(flt(d.get("amount")) for d in schedule_data)
    first_due_date = _coerce_financial_tool_date(
        schedule_data[0].get("due_date") if schedule_data else None
    ) or getdate(today())

    # 3. Obtener datos base de la estructura y company (requerido por Fee Schedule y Fees)
    struct_base = frappe.db.get_value(
        "Fee Structure", fee_structure,
        ["program", "academic_year", "company"],
        as_dict=True
    )
    if not struct_base:
        frappe.throw(f"❌ ERROR: Fee Structure '{fee_structure}' no encontrada.")

    company = (struct_base.get("company") or frappe.defaults.get_defaults().get("company"))
    if not company:
        frappe.throw("❌ ERROR: No hay Company definida en la Fee Structure ni por defecto en el sitio. Configure una Company.")

    # 4. OBTENER ESTUDIANTES (todo el grupo o subconjunto explícito)
    allowed_in_group = set(
        frappe.get_all(
            "Student Group Student",
            filters={"parent": student_group, "active": 1},
            pluck="student",
        )
    )

    if students is not None and len(students) > 0:
        if not isinstance(students, list):
            frappe.throw("❌ ERROR: El parámetro students debe ser una lista de IDs de estudiante.")
        normalized_ids = []
        for s in students:
            if isinstance(s, dict):
                sid = s.get("student") or s.get("name")
                if sid:
                    normalized_ids.append(_coerce_financial_tool_text(sid))
            elif s is not None and str(s).strip():
                normalized_ids.append(str(s).strip())
        picked = list(dict.fromkeys(x for x in normalized_ids if x))
        invalid = [s for s in picked if s not in allowed_in_group]
        if invalid:
            frappe.throw(
                _("Los siguientes estudiantes no están en el grupo activo {0}: {1}").format(
                    student_group, ", ".join(invalid[:10])
                )
            )
        students = [{"student": s} for s in picked]
        if not students:
            frappe.throw(_("La lista de estudiantes quedó vacía tras validar contra el grupo."))
    else:
        students = frappe.db.get_list(
            "Student Group Student",
            filters={"parent": student_group, "active": 1},
            fields=["student"],
            ignore_permissions=True,
        )

    if not students:
        frappe.throw(f"El grupo '{student_group}' no tiene estudiantes activos.")

    generated_count = 0
    results = []
    expected_fees = len(schedule_data)

    for stu in students:
        raw_sid = stu.get("student") if isinstance(stu, dict) else getattr(stu, "student", None)
        student_id = _coerce_financial_tool_text(raw_sid) if raw_sid is not None else ""
        if not student_id:
            results.append({
                "student_id": "",
                "student_name": "—",
                "fees_count": 0,
                "status_key": "sin_id",
                "detail": _("Fila sin ID válido: {0}").format(cstr(stu)[:200]),
                "payment_entry": None,
                "inscription_pe_error": None,
            })
            continue

        student_name = _student_name_for_financial_tool(student_id)

        enrollment = frappe.db.get_value(
            "Program Enrollment",
            {
                "student": student_id,
                "docstatus": 1,
                "program": struct_base.program,
                "academic_year": struct_base.academic_year,
            },
            "name",
        )
        if not enrollment:
            results.append({
                "student_id": student_id,
                "student_name": student_name,
                "fees_count": 0,
                "status_key": "no_enrollment",
                "detail": _("No hay Program Enrollment enviado (docstatus=1)."),
                "payment_entry": None,
                "inscription_pe_error": None,
            })
            continue

        fee_schedule_created = False
        fees_created = 0
        inscription_pe_name = None
        inscription_pe_error = None
        try:
            # --- A. CREAR FEE SCHEDULE ---
            fs = frappe.new_doc("Fee Schedule")
            fs.student = student_id
            fs.program = struct_base.program
            fs.academic_year = struct_base.academic_year
            fs.fee_structure = fee_structure
            fs.grand_total = total_schedule_amount
            fs.outstanding_amount = total_schedule_amount
            fs.due_date = getdate(first_due_date)
            # posting_date por defecto es "Today" (str); alinear con due_date evita TypeError date < str
            fs.posting_date = getdate(first_due_date)
            fs.company = company

            fs.append("student_groups", {"student_group": student_group})

            for c in components:
                # Fee Schedule.validate suma child.total (no amount). Sin total, queda None y falla: int += NoneType
                line_amt = flt(c.get("amount"))
                fs.append("components", {
                    "fees_category": _coerce_financial_tool_text(c.get("fees_category")),
                    "description": _coerce_financial_tool_text(c.get("description")),
                    "amount": line_amt,
                    "total": line_amt,
                })

            fs.save(ignore_permissions=True)
            fs.submit()
            fee_schedule_created = True

            # --- C. CREAR FEES (FACTURAS) ---
            for row in schedule_data:
                fee = frappe.new_doc("Fees")
                fee.student = student_id
                fee.program_enrollment = enrollment
                fee.program = fs.program
                fee.academic_year = fs.academic_year
                fee.fee_structure = fee_structure
                fee.fee_schedule = fs.name
                fee.due_date = _coerce_financial_tool_date(row.get("due_date")) or getdate(today())
                fee.posting_date = fee.due_date
                fee.currency = "USD"
                fee.company = company

                row_type = _coerce_financial_tool_text(row.get("type"))
                row_amount = flt(row.get("amount"))
                term_txt = _coerce_financial_tool_text(row.get("term"))

                if row_type == "Mixta":
                    # Plan antiguo (asistente de admisiones): una cuota con varias categorías.
                    for part in row.get("parts") or []:
                        fee.append("components", {
                            "fees_category": _coerce_financial_tool_text(part.get("fees_category")),
                            "description": _coerce_financial_tool_text(part.get("description")) or term_txt or None,
                            "amount": flt(part.get("amount"), 2),
                        })
                elif row_type == "Inscripcion":
                    fee.append("components", {"fees_category": CAT_INSCRIPCION, "description": "application fee", "amount": row_amount})
                elif row_type == "Traduccion":
                    fee.append("components", {"fees_category": CAT_TRADUCCION, "description": "Translation and equivalence", "amount": row_amount})
                elif row_type == "Otros":
                    cat = _coerce_financial_tool_text(row.get("fees_category")) or "Otros"
                    desc = _coerce_financial_tool_text(row.get("description")) or term_txt or cat
                    fee.append("components", {"fees_category": cat, "description": desc, "amount": row_amount})
                elif row_type == "Capital+Graduacion":
                    val_grad = flt(row.get("graduacion_amount"), 2) or DEFAULT_GRADUACION
                    val_cap = row_amount - val_grad
                    fee.append("components", {"fees_category": CAT_COSTO_PROGRAMA, "description": f"{term_txt} (Capital)", "amount": flt(val_cap, 2)})
                    fee.append("components", {"fees_category": CAT_GRADUACION, "description": "Graduation Fee", "amount": val_grad})
                else:
                    fee.append("components", {"fees_category": CAT_COSTO_PROGRAMA, "description": term_txt or None, "amount": row_amount})

                fee.grand_total = row_amount
                fee.outstanding_amount = row_amount

                fee.save(ignore_permissions=True)
                fee.submit()
                fees_created += 1

                if row_type == "Inscripcion" and row_amount > 0:
                    try:
                        pe_created = _create_and_submit_inscription_payment_entry(fee.name)
                        if pe_created:
                            inscription_pe_name = pe_created
                    except Exception as pe_exc:
                        inscription_pe_error = cstr(pe_exc)
                        frappe.log_error(
                            title=f"Student Financial Tool – PE inscripción {student_id}",
                            message=frappe.get_traceback(),
                        )

            generated_count += 1
            detail = fs.name
            if inscription_pe_name:
                detail = f"{detail} · {_('PE inscripción')}: {inscription_pe_name}"
            if inscription_pe_error:
                detail = f"{detail} · {_('Error PE inscripción')}: {inscription_pe_error[:280]}"
            results.append({
                "student_id": student_id,
                "student_name": student_name,
                "fees_count": fees_created,
                "status_key": "ok",
                "detail": detail,
                "payment_entry": inscription_pe_name,
                "inscription_pe_error": inscription_pe_error,
            })

        except Exception as e:
            err = cstr(e)
            tb = traceback.format_exc()
            msg = f"{student_id}: {err}\n{tb}"
            frappe.log_error(title=f"Student Financial Tool - {student_id}", message=msg)
            if fee_schedule_created and fees_created < expected_fees:
                status_key = "incomplete"
                detail = _("Plan de fees incompleto ({0}/{1}): {2}").format(fees_created, expected_fees, err[:280])
            else:
                status_key = "error"
                detail = err[:500]
            results.append({
                "student_id": student_id,
                "student_name": student_name,
                "fees_count": fees_created,
                "status_key": status_key,
                "detail": detail,
                "payment_entry": None,
                "inscription_pe_error": None,
            })
            continue

    ok_n = sum(1 for r in results if r.get("status_key") == "ok")
    if ok_n == len(results):
        indicator = "green"
    elif ok_n == 0:
        indicator = "red"
    else:
        indicator = "orange"

    html = _build_financial_tool_batch_summary_html(results)
    title = _("Generar para Grupo")
    return {
        "html": html,
        "title": title,
        "indicator": indicator,
        "generated_count": generated_count,
        "results": results,
    }

@frappe.whitelist()
def get_program_duration_details(program, start_date):
    """
    Calcula la fecha de finalización buscando keywords en el nombre/abreviatura del programa.

    Reglas (ventana académica para validar planes de pago con inscripción + TyE + N cuotas capital,
    graduación combinada en la última cuota):
    - Master (MS/MBA/Maestría) -> 15 meses
    - Bachelor (BS/Licenciatura) -> 42 meses (40 cuotas típicas + márgenes iniciales/finales)
    - Associate (AS/Técnico) -> 22 meses (20 cuotas típicas + márgenes)
    """
    from frappe.utils import add_months, getdate, cstr
    
    if not program or not start_date:
        return {}

    # 1. Obtener la Abreviación y el Nombre de la BD
    prog_doc = frappe.db.get_value("Program", program, ["program_name", "program_abbreviation"], as_dict=True)
    
    if not prog_doc:
        return {}

    # Unimos nombre y abreviación y lo pasamos a minúsculas para buscar fácil
    # Ej: "marketing master of science in marketing"
    search_text = (cstr(prog_doc.program_name) + " " + cstr(prog_doc.program_abbreviation)).lower()
    
    months = 0
    
    # 2. Lógica de Detección (Jerarquía)
    
    # --- MAESTRÍAS (15 Meses) ---
    if "master" in search_text or "ms " in search_text or "m.s." in search_text or "mba" in search_text or "maestría" in search_text:
        months = 15
        
    # --- BACHELORS / PREGRADO (42 Meses: alinea 40 cuotas + pagos iniciales / última cuota+graduación) ---
    elif "bachelor" in search_text or "bs " in search_text or "b.s." in search_text or "licenciatura" in search_text:
        months = 42

    # --- ASSOCIATES / TÉCNICOS (22 Meses: 20 cuotas + inscripción + TyE) ---
    elif "associate" in search_text or "as " in search_text or "a.s." in search_text or "técnico" in search_text:
        months = 22
        
    else:
        # Default de seguridad si no encuentra nada (puedes cambiarlo a 0 si prefieres error)
        months = 12 

    # 3. Calcular Fecha
    end_date = add_months(getdate(start_date), months)
    
    return {
        "end_date": end_date,
        "months": months
    }


@frappe.whitelist()
def validate_special_plan_duration(
    program,
    start_date,
    capital_installments,
    apply_interest,
    components=None,
):
    """
    Valida que la última fecha de vencimiento del plan (calculate_special_plan)
    no supere la fecha fin devuelta por get_program_duration_details.

    Pensado para Client Scripts / diálogos personalizados que antes comparaban
    mal el número de documentos de fee (p. ej. 42) frente a meses de programa.
    """
    if isinstance(components, str):
        components = json.loads(components) if components else []
    if not components:
        components = []
    if isinstance(apply_interest, str):
        apply_interest = str(apply_interest).lower() in ("1", "true", "yes", "y")

    start_date = getdate(start_date)
    plan = calculate_special_plan(components, capital_installments, start_date, apply_interest)
    schedule = plan.get("schedule") or []
    if not schedule:
        return {"valid": True, "reason": _("Empty schedule.")}

    last_due = max(getdate(row["due_date"]) for row in schedule if row.get("due_date"))

    if not program:
        return {"valid": True, "last_due_date": last_due}

    details = get_program_duration_details(program, start_date)
    end_date = details.get("end_date")
    if not end_date:
        return {
            "valid": True,
            "last_due_date": last_due,
            "reason": _("Could not determine program academic window."),
        }

    end_date = getdate(end_date)
    if last_due > end_date:
        return {
            "valid": False,
            "message": _("El plan excede la duración académica."),
            "last_due_date": last_due,
            "end_date": end_date,
            "months": details.get("months"),
        }

    return {
        "valid": True,
        "last_due_date": last_due,
        "end_date": end_date,
        "months": details.get("months"),
    }


@frappe.whitelist()
def get_students_for_group(student_group):
    """ Devuelve los estudiantes vinculados al Student Group """
    doc = frappe.get_doc("Student Group", student_group)
    if not doc.students:
        return []

    return [d.student for d in doc.students]

@frappe.whitelist()
def get_academic_terms(academic_year):
    """
    Devuelve los términos académicos de un año académico.
    """
    return frappe.get_all(
        "Academic Term",
        filters={"academic_year": academic_year},
        fields=["name"]
    )

@frappe.whitelist()
def get_student_groups(academic_year):
    """
    Devuelve los grupos de estudiantes de un año académico.
    """
    return frappe.get_all(
        "Student Group",
        filters={"academic_year": academic_year},
        fields=["name"]
    )

@frappe.whitelist()
def enroll_students(docname):
    """
    Método para inscribir estudiantes a un curso.
    
    Valida:
    - Que el curso esté definido
    - Que cada estudiante tenga un Program Enrollment válido
    - Que el documento Course Enrollment se cree correctamente
    """
    doc = frappe.get_doc("Course Enrollment Tool", docname)
    if doc.student_group and frappe.db.get_value("Student Group", doc.student_group, "custom_moodle_group"):
        doc.check_permission("write")
        return doc.enroll_students()

    # VALIDACIÓN 1: Verificar que el curso está definido
    frappe.msgprint(f"🔍 DEBUG - Validando curso: '{doc.course}'")
    
    if not doc.course or doc.course.strip() == "":
        frappe.throw(
            "❌ El curso no está definido en el formulario. "
            "Por favor, selecciona un curso antes de inscribir estudiantes."
        )
    
    # VALIDACIÓN 2: Verificar que existe el curso
    if not frappe.db.exists("Course", doc.course):
        frappe.throw(
            f"❌ El curso '{doc.course}' no existe en el sistema. "
            "Por favor, verifica que el curso es válido."
        )
    
    # VALIDACIÓN 3: Verificar que hay estudiantes para inscribir
    if not doc.students or len(doc.students) == 0:
        frappe.throw("❌ No hay estudiantes en la tabla para inscribir.")
    
    frappe.msgprint(
        f"✅ Validaciones pasadas. Inscribiendo {len(doc.students)} estudiante(s) al curso {doc.course}"
    )
    
    enrolled_count = 0
    failed = []
    
    for idx, student in enumerate(doc.students):
        frappe.msgprint(
            f"\n📚 Procesando estudiante {idx + 1}/{len(doc.students)}: {student.student}"
        )
        
        # Validar que el estudiante tenga Program Enrollment
        if not student.program_enrollment or student.program_enrollment.strip() == "":
            student.status = "Skipped"
            student.error_log = "No tiene Program Enrollment asignado"
            frappe.msgprint(f"⏭️  Estudiante saltado: sin Program Enrollment")
            continue
        
        # Validar que el Program Enrollment existe
        if not frappe.db.exists("Program Enrollment", student.program_enrollment):
            student.status = "Error"
            student.error_log = f"Program Enrollment '{student.program_enrollment}' no existe"
            failed.append(f"{student.student}: Program Enrollment no válido")
            frappe.msgprint(f"❌ Program Enrollment no encontrado: {student.program_enrollment}")
            continue
        
        try:
            # Logging de diagnóstico antes de crear
            frappe.msgprint(
                f"  ↳ Creando Course Enrollment:\n"
                f"    - Estudiante: {student.student}\n"
                f"    - Program Enrollment: {student.program_enrollment}\n"
                f"    - Curso: {doc.course}"
            )
            
            # 🔥 1️⃣ Sincronizar con Moodle
            sync_student_enrollment_to_moodle(
                student=student.student,
                academic_year=doc.academic_year,
                academic_term=doc.academic_term,
                course=doc.course
            )

            # Crear el Course Enrollment
            enrollment = frappe.get_doc({
                "doctype": "Course Enrollment",
                "student": student.student,
                "program_enrollment": student.program_enrollment,
                "course": doc.course
            })
            enrollment.insert(ignore_permissions=True)
            
            student.status = "Enrolled"
            student.error_log = ""
            enrolled_count += 1
            frappe.msgprint(f"✅ Inscrito exitosamente en Cucuniversity y Moodle.")
            
        except frappe.DuplicateEntryError as e:
            student.status = "Duplicate"
            error_msg = "El estudiante ya está inscrito en este curso"
            student.error_log = error_msg
            frappe.msgprint(f"⚠️  Inscripción duplicada: {error_msg}")
            
        except frappe.ValidationError as e:
            student.status = "Error"
            error_msg = f"Error de validación: {str(e)}"
            student.error_log = error_msg
            failed.append(f"{student.student}: {error_msg}")
            frappe.msgprint(f"❌ {error_msg}")
            
        except Exception as e:
            student.status = "Error"
            error_msg = f"Error al crear inscripción: {str(e)}"
            student.error_log = error_msg
            failed.append(f"{student.student}: {error_msg}")
            frappe.msgprint(f"❌ {error_msg}")
    
    # Guardar cambios
    doc.save()
    frappe.db.commit()
    
    # Construcción del mensaje final
    message = f"\n{'='*50}\n"
    message += f"📊 RESUMEN DE INSCRIPCIONES\n"
    message += f"{'='*50}\n"
    message += f"✅ Inscritos correctamente: {enrolled_count}/{len(doc.students)}\n"
    
    if failed:
        message += f"❌ Fallaron ({len(failed)}):\n"
        message += "\n".join([f"  • {error}" for error in failed])
    
    message += f"\n{'='*50}"
    
    frappe.msgprint(message)
    
    return {
        "message": message,
        "enrolled_count": enrolled_count,
        "failed_count": len(failed),
        "total_processed": len(doc.students)
    }





@frappe.whitelist()
def get_students_for_group_with_enrollment(student_group):
    """
    Obtiene estudiantes de un grupo con su Program Enrollment.
    
    Args:
        student_group: ID del Student Group
    
    Returns:
        dict con lista de estudiantes y los que están missing
    """
    group_doc = frappe.get_doc("Student Group", student_group)
    students = []
    missing_enrollment = []

    for idx, s in enumerate(group_doc.students):
        if not s.active:
            continue
        if group_doc.get("custom_moodle_group"):
            from edtools_core.course_enrollment_import import get_unique_program_enrollment
            pe, _, error = get_unique_program_enrollment(s.student, group_doc.academic_year, strict=True)
            if error:
                missing_enrollment.append(s.student)
                continue
            students.append({
                "student": s.student, "student_full_name": s.student_name,
                "program_enrollment": pe, "program": frappe.db.get_value("Program Enrollment", pe, "program"),
            })
            continue
        # Buscar Program Enrollment del estudiante
        enrollments = frappe.get_all(
            "Program Enrollment",
            filters={"student": s.student},
            fields=["name", "program"],
            limit_page_length=1,
            order_by="creation DESC"
        )
        
        if enrollments and len(enrollments) > 0:
            student_name = frappe.get_value("Student", s.student, "student_name")
            students.append({
                "student": s.student,
                "student_full_name": student_name or "",
                "program_enrollment": enrollments[0].name,
                "program": enrollments[0].program
            })
        else:
            missing_enrollment.append(s.student)
    
    result = {
        "students": students,
        "missing": missing_enrollment,
        "total_found": len(students),
        "total_missing": len(missing_enrollment)
    }
    
    return result


@frappe.whitelist()
def create_moodle_categories(doc=None, method=None):
    """
    Webhook handler: crea categorías básicas en Moodle
    """
    import requests
    import json

    MOODLE_URL = "https://data.ced.com.co/webservice/rest/server.php"
    TOKEN = "7116702d4ee8a118ef3ba881351197b8"

    # -------------------------
    # 0. Normalizar doc
    # -------------------------
    if isinstance(doc, str):
        doc = json.loads(doc)

    # Dependiendo del DocType, ajusta el campo
    year = doc.get("year") or doc.get("name")

    if not year:
        frappe.throw("No se pudo determinar el año académico")

    year = str(year)

    frappe.log_error(
        message=f"Webhook Academic Year recibido: {year}",
        title="Moodle Webhook DEBUG"
    )

    # -------------------------
    # 1. Crear Año Académico
    # -------------------------
    academic_year_name = year
    academic_year_idnumber = f"AY_{year}"

    payload_year = {
        "wstoken": TOKEN,
        "wsfunction": "core_course_create_categories",
        "moodlewsrestformat": "json",
        "categories[0][name]": academic_year_name,
        "categories[0][idnumber]": academic_year_idnumber,
        "categories[0][parent]": 0
    }

    r_year = requests.post(MOODLE_URL, data=payload_year, timeout=10)
    year_response = r_year.json()

    if "exception" in year_response:
        # Si ya existe, no es error fatal
        if "Duplicate idnumber" in year_response.get("message", ""):
            frappe.log_error(
                year_response,
                "Moodle AY ya existe"
            )
            return {"status": "exists", "year": academic_year_idnumber}
        else:
            frappe.log_error(year_response, "Moodle AY creation failed")
            frappe.throw("Error creando Año Académico en Moodle")

    year_category_id = year_response[0]["id"]

    # -------------------------
    # 2. Crear Término Académico
    # -------------------------
    term_name = f"{year} (Spring A)"
    term_idnumber = f"TERM_{year}_SPRING_A"

    payload_term = {
        "wstoken": TOKEN,
        "wsfunction": "core_course_create_categories",
        "moodlewsrestformat": "json",
        "categories[0][name]": term_name,
        "categories[0][idnumber]": term_idnumber,
        "categories[0][parent]": year_category_id
    }

    r_term = requests.post(MOODLE_URL, data=payload_term, timeout=10)
    term_response = r_term.json()

    if "exception" in term_response:
        if "Duplicate idnumber" in term_response.get("message", ""):
            frappe.log_error(term_response, "Moodle Term ya existe")
        else:
            frappe.log_error(term_response, "Moodle Term creation failed")
            frappe.throw("Error creando Término Académico en Moodle")

    return {
        "status": "created",
        "academic_year": academic_year_idnumber,
        "term": term_idnumber
    }

@frappe.whitelist(allow_guest=True)
def webhook_create_moodle_categories(academic_year=None):
    import requests

    if not academic_year:
        frappe.throw("academic_year is required")

    year = str(academic_year)

    frappe.log_error(
        f"Webhook Academic Year recibido: {year}",
        "Moodle Webhook DEBUG"
    )

    MOODLE_URL = "https://data.ced.com.co/webservice/rest/server.php"
    TOKEN = "7116702d4ee8a118ef3ba881351197b8"

    # 1. Crear Año Académico
    payload_year = {
        "wstoken": TOKEN,
        "wsfunction": "core_course_create_categories",
        "moodlewsrestformat": "json",
        "categories[0][name]": year,
        "categories[0][idnumber]": f"AY_{year}",
        "categories[0][parent]": 0
    }

    r_year = requests.post(MOODLE_URL, data=payload_year, timeout=10)
    year_response = r_year.json()

    if "exception" in year_response:
        if "Duplicate idnumber" in year_response.get("message", ""):
            return {"status": "exists", "year": f"AY_{year}"}

        # Solo log, NO throw
        frappe.log_error(
            message=str(year_response),
            title="Moodle AY creation failed"
        )
        return {"status": "error", "detail": "Moodle error creating academic year"}

    year_category_id = year_response[0]["id"]

    # 2. Crear Term
    payload_term = {
        "wstoken": TOKEN,
        "wsfunction": "core_course_create_categories",
        "moodlewsrestformat": "json",
        "categories[0][name]": f"{year} (Spring A)",
        "categories[0][idnumber]": f"TERM_{year}_SPRING_A",
        "categories[0][parent]": year_category_id
    }

    r_term = requests.post(MOODLE_URL, data=payload_term, timeout=10)
    term_response = r_term.json()

    if "exception" in term_response:
        if "Duplicate idnumber" in term_response.get("message", ""):
            frappe.log_error(term_response, "Moodle Term ya existe")
        else:
            frappe.log_error(term_response, "Moodle Term creation failed")
            return {
                "status": "error",
                "detail": "Moodle error creating term"
            }

    return {
        "status": "ok",
        "academic_year": f"AY_{year}",
        "term": f"TERM_{year}_SPRING_A"
    }


@frappe.whitelist()
def upload_grades_file(file_url, grading_scale=None):
    """
    Importación masiva de notas desde Excel/CSV vía API.

    Flujo recomendado: primero subir el archivo con POST /api/method/upload_file,
    luego llamar a este método con el file_url devuelto.

    Args:
        file_url: URL del archivo subido (ej. /files/notas.xlsx).
        grading_scale: Nombre de la escala de calificaciones (opcional).

    Returns:
        dict con success, validation_errors, summary, errors.
    """
    from edtools_core.grade_import import process_grades, _resolve_file_path

    file_url = (file_url or "").strip()
    if not file_url:
        return {
            "success": False,
            "validation_errors": [{"row": None, "message": _("Se requiere file_url del archivo subido.")}],
            "summary": None,
            "errors": [],
        }

    file_path = _resolve_file_path(file_url)
    if not file_path:
        return {
            "success": False,
            "validation_errors": [{"row": None, "message": _("No se encontró el archivo en el servidor (soporta /files/ y /private/files/).")}],
            "summary": None,
            "errors": [],
        }

    grading_scale = (grading_scale or "").strip() or None
    result = process_grades(file_path, grading_scale, progress_callback=None)
    return {
        "success": result.get("success", False),
        "validation_errors": result.get("validation_errors"),
        "summary": result.get("summary"),
        "errors": result.get("errors"),
    }


@frappe.whitelist(allow_guest=False)
def import_grade_single(**kwargs):
    """
    Importa una sola nota (un estudiante, un curso, un período).

    Diseñado para que el Monitor de Moodle (u otro integrador) itere y envíe
    un registro por petición, con feedback inmediato por estudiante.

    Campos (POST JSON o args):
        - student_id (obligatorio): ID del estudiante (ej. EDU-STU-2025-02806).
        - semester (obligatorio): 6 dígitos, ej. 202601 (Spring A), 202600 (Homologado).
        - course (obligatorio): short name del curso, con o sin espacios (STA 530, STA530).
        - final_grade (obligatorio): número (0-100) o letra de la escala (A, B+, etc.).
        - full_name (opcional): solo visual.
        - course_title (opcional): solo visual.
        - grading_scale (opcional): nombre de la escala; si no, usa la por defecto.

    Retorna:
        {
            "success": bool,
            "message": str,
            "validation_errors": [{"field": "...", "message": "..."}],
            "assessment_result": "ASS-...",
            "created": bool,
            "error_detail": str | null
        }

    Errores de validación indican qué campo falta o tiene formato incorrecto.
    """
    from edtools_core.grade_import import process_grade_single

    if kwargs:
        data = dict(kwargs)
    else:
        data = frappe.parse_json(frappe.request.data) if frappe.request.data else {}
    if not data and frappe.form_dict:
        data = dict(frappe.form_dict)

    result = process_grade_single(data)
    return result


# =====================================================================
# Inscripción Student Applicant (con Azure provisioning)
# =====================================================================

@frappe.whitelist()
def enroll_student_from_applicant(source_name: str):
    """
    Crea Student + Program Enrollment desde `Student Applicant`.
    Si Azure provisioning está habilitado, ejecuta la lógica completa que ya usa
    la Program Enrollment Tool (crear usuario en Azure, asignar licencia,
    setear flags para que Education cree User correctamente en Frappe,
    y enviar credenciales al correo personal).
    """
    from edtools_core.overrides.enrollment import enroll_student_with_azure_provisioning

    program_enrollment = enroll_student_with_azure_provisioning(source_name)

    # Admisiones: la matrícula queda validada de una vez (antes se enviaba a mano).
    # Si el submit falla, se deja en borrador para no perder el Student ya creado;
    # el asistente de admisiones la muestra como pendiente de validar.
    if program_enrollment and program_enrollment.docstatus == 0:
        frappe.db.savepoint("auto_submit_pe")
        try:
            program_enrollment.submit()
        except Exception:
            frappe.db.rollback(save_point="auto_submit_pe")
            program_enrollment.reload()
            frappe.log_error(
                title=f"Auto-validar Program Enrollment {program_enrollment.name}",
                message=frappe.get_traceback(),
            )
            frappe.msgprint(
                _("El estudiante se creó, pero la matrícula {0} quedó en borrador. Valídala manualmente.").format(
                    program_enrollment.name
                ),
                indicator="orange",
            )

    return program_enrollment


# =====================================================================
# Sincronización estado estudiante → Moodle (diagnóstico)
# =====================================================================

@frappe.whitelist()
def sync_student_status_to_moodle_manual(student_id):
    """Sincroniza manualmente el estado de un estudiante con Moodle.
    Útil para diagnóstico: llama a sync_student_status_to_moodle con el doc actual.
    """
    if not frappe.db.exists("Student", student_id):
        frappe.throw(f"Estudiante {student_id} no encontrado")
    doc = frappe.get_doc("Student", student_id)
    from edtools_core.moodle_sync import sync_student_status_to_moodle
    sync_student_status_to_moodle(doc)
    return {"ok": True, "student": student_id, "student_status": doc.student_status}


# =====================================================================
# Desmatriculación de Moodle
# =====================================================================

@frappe.whitelist()
def reactivate_moodle_courses(student_id, moodle_course_ids):
    """Reactiva matrículas específicas en Moodle para un estudiante.

    Útil cuando el estudiante fue puesto en LOA antes de que se guardaran
    los IDs en un Comment, y al volver a Active no se reactivaron.

    Args:
        student_id: ej. "EDU-STU-2025-02806"
        moodle_course_ids: lista de IDs numéricos de Moodle, ej. "204,205,221,227,247,251,263,265"
    """
    import json as _json
    from edtools_core.moodle_integration import suspend_user_enrolment_in_course
    from edtools_core.moodle_users import get_user_by_email

    if not frappe.db.exists("Student", student_id):
        frappe.throw(f"Estudiante {student_id} no encontrado")

    if isinstance(moodle_course_ids, str):
        moodle_course_ids = [int(x.strip()) for x in moodle_course_ids.split(",") if x.strip()]
    elif isinstance(moodle_course_ids, list):
        moodle_course_ids = [int(x) for x in moodle_course_ids]
    else:
        moodle_course_ids = _json.loads(moodle_course_ids)

    student_doc = frappe.get_doc("Student", student_id)
    if not student_doc.user:
        frappe.throw(f"Estudiante {student_id} no tiene User vinculado")
    email = frappe.db.get_value("User", student_doc.user, "email")
    if not email:
        frappe.throw(f"User {student_doc.user} no tiene email")

    moodle_user = get_user_by_email(email.strip().lower())
    if not moodle_user:
        frappe.throw(f"No se encontró usuario en Moodle con email {email}")

    moodle_user_id = int(moodle_user["id"])
    results = []
    for cid in moodle_course_ids:
        try:
            r = suspend_user_enrolment_in_course(user_id=moodle_user_id, course_id=cid, suspend=0)
            results.append({"course_id": cid, "ok": True, "result": r})
        except Exception as e:
            results.append({"course_id": cid, "ok": False, "error": str(e)})

    return {
        "student": student_id,
        "moodle_user_id": moodle_user_id,
        "reactivated": results,
    }


@frappe.whitelist()
def unenrol_from_moodle(course_enrollment):
    """Desmatricula un estudiante de Moodle a partir de un Course Enrollment.

    Llamado desde el botón 'Desmatricular de Moodle' en el formulario.
    """
    from edtools_core.moodle_sync import unenrol_student_from_moodle_course

    doc = frappe.get_doc("Course Enrollment", course_enrollment)
    academic_term = (
        getattr(doc, "custom_academic_term", None)
        or getattr(doc, "academic_term", None)
    )
    result = unenrol_student_from_moodle_course(
        student=doc.student,
        group=doc.get("custom_moodle_group"),
        course=doc.course,
        academic_term=academic_term,
    )
    return result
