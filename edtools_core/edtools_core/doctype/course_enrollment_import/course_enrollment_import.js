// Copyright (c) 2026, EdTools and contributors
// For license information, please see license.txt

// El import corre en segundo plano (cola "enrollment_import"). El botón solo lo encola;
// el progreso llega por tiempo real y el resultado queda guardado en el formulario,
// así que se puede cerrar la ventana sin cortar el proceso.

const CEI_STATUS_METHOD =
	"edtools_core.edtools_core.doctype.course_enrollment_import.course_enrollment_import.get_import_status";
const CEI_EVENT_PROGRESS = "course_enrollment_import_progress";
const CEI_EVENT_DONE = "course_enrollment_import_done";

frappe.ui.form.on("Course Enrollment Import", {
	onload: function (frm) {
		cei_bind_realtime(frm);
	},

	refresh: function (frm) {
		frm.disable_save();
		frm.fields_dict.excel_file.df.options = {
			make_attachments_public: false,
			allow_toggle_private: false,
			restrictions: { allowed_file_types: [".xlsx", ".csv"] },
		};
		frm.set_df_property("excel_file", "description", __(
			"Adjunta un archivo privado XLSX o CSV. ID, SEMESTER, COURSE. Opcionales: ENROLLMENT DATE y GROUP. Cada GROUP crea o reutiliza un aula independiente (ej. Mass Media, Marketing, 1). Vacío conserva el aula habitual."
		));
		frm.page.clear_user_actions();
		frm.dashboard.clear_headline();

		cei_watch(frm);
	},
});

// El evento de Socket.IO puede perderse al reconectar o al reabrir el formulario.
// Una sola consulta en vuelo por seguimiento; ignorar respuestas de vistas anteriores.
function cei_watch(frm) {
	clearTimeout(frm.__cei_timer);
	const watch = frm.__cei_watch = {};
	const current = () => frm.__cei_watch === watch && window.cur_frm === frm
		&& frappe.get_route()[1] === frm.doctype;
	let shown = false;
	async function check() {
		if (!current()) return;
		let state;
		try {
			state = (await frappe.call({ method: CEI_STATUS_METHOD, quiet: true })).message;
		} catch (error) {
			state = null;
		}
		if (!current()) return;
		if (!state || typeof state.running !== "boolean") {
			frm.dashboard.set_headline_alert(__("No se pudo consultar el estado. Reintentando…"), "orange");
			frm.__cei_timer = setTimeout(check, 5000);
			return;
		}
		if (!state.running) {
			frm.dashboard.clear_headline();
			if (frm.__cei_active) {
				frm.__cei_active = false;
				frm.__cei_progress = null;
				if (frm.__cei_dialog) frm.__cei_dialog.hide();
				frm.__cei_dialog = null;
				frm.reload_doc();
				return;
			}
			if (["failed", "stopped", "canceled"].includes(state.status)) {
				frm.dashboard.set_headline_alert(__("La importación se interrumpió. Revisa los resultados."), "red");
			}
			cei_add_actions(frm);
			return;
		}
		frm.__cei_active = true;
		frm.__cei_status = state.status;
		if (!shown) {
			shown = true;
			frm.add_custom_button(__("Ver progreso"), () => cei_open_progress(frm));
		}
		frm.dashboard.set_headline_alert(cei_status_text(frm), "orange");
		const d = frm.__cei_dialog;
		if (state.progress) cei_render_progress(frm, state.progress);
		else if (d && !d.__has_progress) d.$wrapper.find(".progress-message").text(cei_status_text(frm));
		frm.__cei_timer = setTimeout(check, 3000);
	}
	check();
}

function cei_status_text(frm) {
	return frm.__cei_status === "queued" ? __("Importación en cola.")
		: __("Procesando inscripciones. El resultado se actualizará automáticamente.");
}

function cei_add_actions(frm) {
	frm.add_custom_button(__("Vista previa e importación"), async function () {
		if (!frm.doc.excel_file) {
			frappe.msgprint(__("Por favor adjunta un archivo Excel o CSV."), { indicator: "red" });
			return;
		}
		const file = frm.doc.excel_file;
		const { message: preview } = await frm.call({
			method: "preview_groups", doc: frm.doc, freeze: true,
			freeze_message: __("Validando grupos sin modificar Moodle..."),
		});
		if (!preview) return;
		const esc = value => frappe.utils.escape_html(String(value));
		const existing = preview.sections.filter(s => s.existing).length;
		const summary = `
			<p>${__("Vista previa local. Moodle aún no se ha consultado.")}</p>
			<p>${__("Grupos nuevos: {0} · Existentes: {1} · Duplicados: {2} · Errores: {3}",
				[preview.sections.length - existing, existing, preview.duplicates, preview.error_count])}</p>
			<div style="max-height: 310px; overflow: auto">
			${preview.sections.map(s => `<p>${esc(s.term)} · ${esc(s.course)}<br>
				<b>${esc(s.group || __("Aula habitual"))}</b> · ${s.students} ${__("estudiantes")}
				<br><small>${esc(s.idnumber)}</small></p>`).join("")}
			${preview.errors.map(e => `<p class="text-danger">${esc(e.row || "")} ${esc(e.message)}</p>`).join("")}
			</div>`;
		if (!preview.sections.length) {
			frappe.msgprint(summary);
			return;
		}
		frappe.confirm(
			summary + __("Se procesarán las filas válidas y se enviarán matrículas a Moodle. ¿Continuar?"),
			function () {
				if (file !== frm.doc.excel_file) {
					frappe.msgprint(__("El archivo cambió. Vuelve a revisar la vista previa."));
					return;
				}
				frm.call({
					method: "process_import",
					args: { revision: preview.revision },
					doc: frm.doc,
					freeze: true,
					freeze_message: __("Poniendo la importación en cola..."),
					callback: function (r) {
						if (r.message && r.message.queued) {
							frm.__cei_active = true;
							frm.__cei_status = "queued";
							cei_open_progress(frm);
						}
						frm.reload_doc();
					},
				});
			}
		);
	}).addClass("btn-primary");

	frm.add_custom_button(__("Limpiar resultados"), function () {
		frappe.confirm(__("¿Deseas limpiar solo los resultados de importación?"), function () {
			frm.call({
				method: "clear_import_results",
				doc: frm.doc,
				freeze: true,
				freeze_message: __("Limpiando resultados..."),
				callback: function () {
					frm.reload_doc();
					frappe.msgprint(__("Resultados limpiados."), { indicator: "blue" });
				},
			});
		});
	});
}

function cei_render_progress(frm, data) {
	if (!data || !frm.__cei_active) return;
	if (frm.__cei_progress && data.current < frm.__cei_progress.current) return;
	frm.__cei_progress = data;
	const d = frm.__cei_dialog;
	if (!d || !d.$wrapper) return;
	d.__has_progress = true;
	d.$wrapper.find(".progress-bar").css("width", data.progress + "%");
	d.$wrapper.find(".progress-message").text(data.message || "");
	d.$wrapper.find(".progress-count").text(__("{0} de {1}", [data.current, data.total]));
}

// Un solo par de listeners por formulario, aunque se refresque varias veces.
function cei_bind_realtime(frm) {
	if (frm.__cei_bound) return;
	frm.__cei_bound = true;

	frappe.realtime.on(CEI_EVENT_PROGRESS, data => cei_render_progress(frm, data));

	frappe.realtime.on(CEI_EVENT_DONE, function (data) {
		if (!frm.__cei_active || window.cur_frm !== frm || frappe.get_route()[1] !== frm.doctype) return;
		if (data && data.message) {
			frappe.msgprint({
				message: frappe.utils.escape_html(data.message),
				indicator: data.ok ? "green" : "orange",
				title: __("Resultado"),
			});
		}
		// El worker publica antes de que RQ marque el trabajo como terminado.
		// La consulta de estado recarga una sola vez al confirmar el cierre.
	});
}

function cei_open_progress(frm) {
	cei_bind_realtime(frm);
	if (frm.__cei_dialog && frm.__cei_dialog.$wrapper) {
		frm.__cei_dialog.show();
		return;
	}
	const d = new frappe.ui.Dialog({
		title: __("Importando inscripciones"),
		size: "sm",
		primary_action_label: __("Cerrar"),
		primary_action: function () {
			d.hide();
		},
	});
	d.$body.append(
		'<div class="progress" style="height: 24px; margin-bottom: 12px;">' +
			'<div class="progress-bar progress-bar-striped progress-bar-animated" role="progressbar" style="width: 0%;"></div>' +
			"</div>" +
			'<p class="progress-count text-muted small"></p>' +
			'<p class="progress-message text-muted small">' +
			cei_status_text(frm) +
			"</p>" +
			'<p class="text-muted small">' +
			__("Puedes cerrar esta ventana: la importación sigue y el resultado queda en el formulario.") +
			"</p>"
	);
	frm.__cei_dialog = d;
	cei_render_progress(frm, frm.__cei_progress);
	d.show();
}
