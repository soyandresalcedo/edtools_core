"""Run from the app root: python -m pytest tests/test_course_sections.py."""
import datetime
import sys
from unittest.mock import MagicMock, patch

import pytest
from openpyxl import Workbook


class Row(dict):
	__getattr__ = dict.get
	__setattr__ = dict.__setitem__


@pytest.fixture
def app(monkeypatch):
	frappe = MagicMock()
	frappe._ = lambda text: text
	frappe.utils.getdate = lambda d: d
	def throw(message):
		raise ValueError(message)
	frappe.throw.side_effect = throw
	with patch.dict(sys.modules, {"frappe": frappe, "frappe.utils": frappe.utils}):
		from edtools_core import course_enrollment_import as importer
		from edtools_core import course_enrollment_moodle as prep
		from edtools_core import course_sections, moodle_integration as moodle, moodle_sync

		for module in (importer, prep, course_sections, moodle, moodle_sync):
			monkeypatch.setattr(module, "frappe", frappe)
		monkeypatch.setattr(importer, "_resolve_course", lambda code: "ACG 250")
		monkeypatch.setattr(importer, "get_student_name_by_id", str)
		monkeypatch.setattr(importer, "get_enrollment_block_reason", lambda student: None)
		monkeypatch.setattr(prep, "enroll_moodle_instructors_from_student_group", MagicMock())
		monkeypatch.setattr(moodle, "ensure_academic_year_category", lambda *a: 1)
		monkeypatch.setattr(moodle, "ensure_academic_term_category", lambda **kw: 2)
		monkeypatch.setattr(moodle, "get_all_categories", lambda: [])
		monkeypatch.setattr(moodle_sync, "ensure_moodle_user", lambda doc: {"id": int(doc.user)})
		enrol = MagicMock(return_value={})
		monkeypatch.setattr(moodle_sync, "enrol_user_in_course", enrol)
		rooms, groups, enrollments = {}, {}, {}
		course = Row(course_name="ACG 250 - CORPORATE ACCOUNTING", short_name="ACG 250")
		frappe.get_cached_doc.return_value = course

		def get_doc(kind, name=None):
			if isinstance(kind, dict):
				doc = Row(kind, name="CE", docstatus=1, insert=MagicMock())
				doc.submit = lambda: enrollments.update({doc.student: doc})
				return doc
			if kind == "Student Group":
				return groups[name]
			if kind == "Course":
				return course
			if kind == "Student":
				return Row(user=name)
			return Row(program="P")

		def new_doc(kind):
			doc = Row(flags=Row(), students=[], save=MagicMock())
			doc.append = lambda field, row: doc.students.append(Row(row))
			def insert(**kwargs):
				doc.name = doc.student_group_name
				groups[doc.name] = doc
			doc.insert = insert
			return doc

		def lookup(kind, filters, *args, **kwargs):
			if kind == "Academic Term":
				return datetime.date(2027, 1, 4)
			if kind == "Course Enrollment":
				return enrollments.get(filters["student"])
			if kind == "Student Group":
				return filters in groups
			return True

		def post(method, data, **kwargs):
			if method == "core_course_get_courses_by_field":
				if data["field"] == "category":
					return list(rooms.values())
				return [r for r in rooms.values() if r.get(data["field"]) == data["value"]]
			assert method == "core_course_create_courses"
			key = data["courses[0][idnumber]"]
			assert key not in rooms
			rooms[key] = Row(id=len(rooms)+1, idnumber=key, categoryid=2,
				shortname=data["courses[0][shortname]"], fullname=data["courses[0][fullname]"])
			return [rooms[key]]

		frappe.get_doc.side_effect = get_doc
		frappe.new_doc.side_effect = new_doc
		frappe.db.exists.side_effect = lookup
		frappe.db.get_value.side_effect = lookup
		frappe.get_all.side_effect = lambda kind, **kw: list(groups.values()) if kind == "Student Group" else [
			Row(name="PE", academic_year="2027", program="P")]
		monkeypatch.setattr(moodle, "_moodle_post", MagicMock(side_effect=post))
		yield Row(run=importer.process_enrollments, rooms=rooms, groups=groups, ce=enrollments,
			enrol=enrol, moodle=moodle, frappe=frappe, sections=course_sections)


def test_excel_and_reimport(app, tmp_path):
	path = str(tmp_path / "courses.xlsx")
	book = Workbook()
	book.active.append(["ID", "SEMESTER", "COURSE", "GROUP"])
	for i, group in enumerate(["Mass  Media", "Marketing", " marketing ", 1, None], 1):
		book.active.append([i, 202701, "ACG 250", group])
	book.save(path)
	preview = app.run(path, preview=True)
	assert [s["students"] for s in preview["sections"]] == [1, 2, 1, 1]
	app.moodle._moodle_post.assert_not_called()
	app.frappe.new_doc.assert_not_called()
	result = app.run(path)
	assert not result["errors"]
	assert len(app.rooms) == len(app.groups) == 4
	assert [c.kwargs["course_id"] for c in app.enrol.call_args_list] == [1, 2, 2, 3, 4]
	assert "202701::ACG 250 - CORPORATE ACCOUNTING" in app.rooms
	assert list(app.rooms.values())[0].fullname.endswith(" - Mass Media")
	assert app.ce["2"].custom_student_group == app.ce["3"].custom_student_group
	assert app.run(path)["summary"]["duplicates"] == 5
	assert app.enrol.call_count == 5
	find = app.moodle.find_moodle_course_for_enrollment
	assert find(course_name="ACG 250", academic_term="2027 (Spring A)", group="MARKETING") == 2
	assert find(course_name="ACG 250", academic_term="2027 (Spring A)", group="Missing") is None
	assert find(course_name="ACG 250", academic_term="2027 (Spring A)") == 4


def test_csv_transfers_and_legacy(app, tmp_path):
	path = tmp_path / "enroll.csv"
	def run(rows, header=",GROUP"):
		path.write_text("ID,SEMESTER,COURSE" + header + "\n" + rows)
		return app.run(str(path))
	assert len(run("1,202701,ACG250,A\n1,202701,ACG 250,B")["errors"]) == 2
	assert not app.rooms
	assert not run("1,202701,ACG250,A")["errors"]
	assert not run("2,202701,ACG250,a")["errors"]
	assert len(app.groups) == 1
	assert run("1,202701,ACG250,B")["errors"]
	assert len(app.rooms) == 1
	assert not run("3,202701,ACG250", "")["errors"]
	assert len(app.rooms) == 2
	assert run("4,202701,ACG250,<bad>")["validation_errors"]
	assert app.sections.group_key("  Média  ") == app.sections.group_key("MÉDIA")
	assert app.sections.group_key("A B") != app.sections.group_key("A-B")


def test_ambiguous_program(app, tmp_path):
	app.frappe.get_all.side_effect = lambda *a, **kw: [Row(program="A"), Row(program="B")]
	path = tmp_path / "two.csv"
	path.write_text("ID,SEMESTER,COURSE,GROUP\n1,202701,ACG250,Marketing")
	assert app.run(str(path))["errors"]
	assert not app.rooms and not app.groups


def test_draft_and_ambiguous_headers(app, tmp_path):
	path = tmp_path / "draft.csv"
	path.write_text("ID,SEMESTER,COURSE,GROUP,Group\n1,202701,ACG250,A,B")
	assert app.run(str(path))["validation_errors"]
	path.write_text("ID,SEMESTER,COURSE,GROUP\n1,202701,ACG250,A")
	app.ce["1"] = Row(docstatus=0)
	assert "borrador" in app.run(str(path))["errors"][0]["message"]
	assert not app.rooms and not app.groups


def test_failed_enrolment_does_not_add_group_membership(app, tmp_path):
	app.enrol.side_effect = ValueError("Moodle unavailable")
	path = tmp_path / "failure.csv"
	path.write_text("ID,SEMESTER,COURSE,GROUP\n1,202701,ACG250,Marketing")
	assert app.run(str(path))["errors"]
	assert not app.ce and not list(app.groups.values())[0].students


def test_manual_group(app):
	doc = Row(course="C", academic_term="T", academic_year="Y", custom_moodle_group="Mass Media",
		students=[Row(student="1", active=1)])
	app.groups["SG"] = doc
	tool = Row(student_group="SG", course="C", academic_term="T", academic_year="Y", students=doc.students)
	assert app.sections.manual_group(tool) == "Mass Media"
	tool.course = "Other"
	with pytest.raises(ValueError):
		app.sections.manual_group(tool)


def test_progress_counts_repeated_rows_and_does_not_identify_students(app, tmp_path):
	path = tmp_path / "repeat.csv"
	path.write_text("ID,SEMESTER,COURSE,GROUP\n12345,202701,ACG250,A\n12345,202701,ACG250,a")
	events = []
	result = app.run(str(path), progress_callback=lambda *args: events.append(args))
	assert result["summary"]["duplicates"] == 1
	assert app.enrol.call_count == 1
	assert events[-1][:2] == (2, 2)
	assert [e[0] for e in events] == sorted(e[0] for e in events)
	assert all("12345" not in e[2] for e in events)


def test_invalid_workbook(app, tmp_path):
	path = tmp_path / "broken.xlsx"
	path.write_bytes(b"not a workbook")
	assert app.run(str(path))["summary"]["rows_with_errors"] == 1
	assert not app.rooms


def test_moodle_confirmation(app):
	app.moodle._moodle_post.side_effect = [
		{"exception": "error", "message": "User cannot be enrolled"},
		{"exception": "error", "message": "Already enrolled"}, [{"id": 5}],
		None,
	]
	with pytest.raises(ValueError):
		app.moodle.enrol_user_in_course(5, 1)
	assert app.moodle.enrol_user_in_course(5, 1) == {"already_enrolled": True}
	assert app.moodle.enrol_user_in_course(5, 1) == {"enrolled": True}


def test_staging_transport(monkeypatch):
	with patch.dict(sys.modules, {"frappe": MagicMock()}):
		from edtools_core import moodle_integration as mi
		monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "staging")
		monkeypatch.setenv("MOODLE_URL", "https://example.org/webservice/rest/server.php")
		monkeypatch.setenv("MOODLE_TOKEN", "test-placeholder")
		with patch.object(mi.requests, "post") as post:
			with pytest.raises(ValueError):
				mi._moodle_post("test")
			post.assert_not_called()
			monkeypatch.setenv("MOODLE_URL", "https://data.ced.com.co/webservice/rest/server.php")
			post.return_value.status_code = 302
			with pytest.raises(RuntimeError, match="HTTP 302"):
				mi._moodle_post("test")
			assert post.call_args.kwargs["allow_redirects"] is False
			post.return_value.status_code = 200
			post.return_value.json.return_value = {"courses": []}
			assert mi._moodle_post("test") == {"courses": []}


@pytest.fixture
def controller(app, monkeypatch):
	frappe = app.frappe
	frappe.whitelist.return_value = lambda fn: fn
	frappe.model.document.Document = object
	with patch.dict(sys.modules, {
		"frappe.model": frappe.model,
		"frappe.model.document": frappe.model.document,
	}):
		from edtools_core.edtools_core.doctype.course_enrollment_import import course_enrollment_import
		monkeypatch.setattr(course_enrollment_import, "frappe", frappe)
		yield course_enrollment_import


def test_file_revision_and_permissions(controller, app, tmp_path):
	f = app.frappe
	f.get_site_path.return_value = str(tmp_path)
	path = tmp_path / "enroll.csv"
	path.write_text("ID,SEMESTER,COURSE\n1,202701,ACG250")
	file = MagicMock()
	file.get_full_path.return_value = str(path)
	f.get_doc.side_effect = None
	f.get_doc.return_value = file
	url = "/private/files/enroll.csv"
	_, revision = controller._checked_file(url)
	f.has_permission.assert_called_with(controller.DOCTYPE, "write", throw=True)
	file.check_permission.assert_called_once_with("read")
	assert controller._checked_file(url, revision)[0] == str(path)
	path.write_text("ID,SEMESTER,COURSE\n2,202701,ACG250")
	with pytest.raises(ValueError, match="contenido cambió"):
		controller._checked_file(url, revision)
	with pytest.raises(ValueError, match="privado"):
		controller._checked_file("/files/enroll.csv")


def test_lost_notification_and_error_rendering(controller, app):
	app.frappe.publish_realtime.side_effect = ConnectionError()
	controller._notify("done", {}, "test")
	app.frappe.logger().warning.assert_called_once()
	err = [{"row": 2, "message": "Course A & B"}]
	summary, errors = controller.build_results_html({"validation_errors": err, "errors": err})
	assert "A &amp; B" in summary and "A &amp; B" in errors
