frappe.listview_settings["Grado"] = {
	add_fields: ["status"],
	get_indicator(doc) {
		return doc.status === "Revocado"
			? [__("Revocado"), "red", "status,=,Revocado"]
			: [__("Vigente"), "green", "status,=,Vigente"];
	},
	onload(listview) {
		if (!frappe.model.can_create("Grado")) return;
		listview.page.add_inner_button(__("Generar grados"), () => new GenerarGrados(listview));
	},
};

class GenerarGrados {
	constructor(listview) {
		this.listview = listview;
		this.rows = [];
		this.make();
		this.load();
	}

	make() {
		const reload = () => this.load_debounced();
		this.load_debounced = frappe.utils.debounce(() => this.load(), 350);
		this.dialog = new frappe.ui.Dialog({
			title: __("Generar grados"),
			size: "extra-large",
			fields: [
				{ fieldtype: "HTML", fieldname: "intro", options: `<p class="text-muted small mb-2">${__(
					"Busca los estudiantes, marca los que quieres y revisa el título y la fecha de otorgamiento de cada uno. Cada grado recibe su código de verificación."
				)}</p>` },
				{ fieldtype: "Select", fieldname: "student_status", label: __("Estado del estudiante"), options: ["Graduated", "Todos"], default: "Graduated", change: reload },
				{ fieldtype: "Link", fieldname: "program", label: __("Programa"), options: "Program", change: reload },
				{ fieldtype: "Column Break" },
				{ fieldtype: "Date", fieldname: "date_from", label: __("Fecha de grado desde"), change: reload },
				{ fieldtype: "Date", fieldname: "date_to", label: __("Fecha de grado hasta"), change: reload },
				{ fieldtype: "Column Break" },
				{ fieldtype: "Data", fieldname: "search", label: __("Buscar por nombre"), change: reload },
				{ fieldtype: "Check", fieldname: "only_pending", label: __("Ocultar los que ya tienen grado"), default: 1, change: reload },
				{ fieldtype: "Check", fieldname: "without_date", label: __("Incluir los que no tienen fecha de grado"), default: 1, change: reload },
				{ fieldtype: "Section Break" },
				{ fieldtype: "HTML", fieldname: "table" },
				{ fieldtype: "Section Break", label: __("Aplicar a los seleccionados") },
				{ fieldtype: "Date", fieldname: "bulk_date", label: __("Fecha de otorgamiento") },
				{ fieldtype: "Button", fieldname: "apply_date", label: __("Poner esta fecha"), click: () => this.apply("conferral_date", this.dialog.get_value("bulk_date")) },
				{ fieldtype: "Column Break" },
				{ fieldtype: "Data", fieldname: "bulk_title", label: __("Título otorgado") },
				{ fieldtype: "Button", fieldname: "apply_title", label: __("Poner este título"), click: () => this.apply("degree_title", this.dialog.get_value("bulk_title")) },
				{ fieldtype: "Column Break" },
				{ fieldtype: "Check", fieldname: "assign_diploma_number", label: __("Asignar número de diploma"), default: 0,
					description: __("Déjalo sin marcar para graduados cuyo diploma impreso no tiene número.") },
				{ fieldtype: "Check", fieldname: "save_program_titles", label: __("Guardar el título en el programa"), default: 1,
					description: __("Si el programa aún no tiene título, se guarda para la próxima vez.") },
			],
			primary_action_label: __("Crear grados"),
			primary_action: () => this.create(),
		});
		this.$table = this.dialog.fields_dict.table.$wrapper;
		this.$table.on("change", "input, select", (e) => this.on_input(e));
		this.dialog.show();
	}

	filters() {
		const v = this.dialog.get_values(true) || {};
		return {
			student_status: v.student_status, program: v.program, date_from: v.date_from, date_to: v.date_to,
			search: v.search, only_pending: v.only_pending ? 1 : 0, without_date: v.without_date ? 1 : 0,
		};
	}

	load() {
		this.$table.html(`<div class="text-muted p-3">${__("Buscando…")}</div>`);
		frappe.call({
			method: "edtools_core.degrees_tool.get_candidates",
			args: this.filters(),
		}).then((r) => {
			const data = r.message || {};
			this.truncated = data.truncated;
			this.rows = (data.rows || []).map((row) => ({
				...row,
				checked: false,
				conferral_date: row.graduation_date || "",
				degree_title: row.degree_title || "",
				level: row.level || "",
			}));
			this.render();
		});
	}

	render() {
		const esc = frappe.utils.escape_html;
		if (!this.rows.length) {
			this.$table.html(`<div class="text-muted p-3">${__("No hay estudiantes con estos filtros.")}</div>`);
			this.update_count();
			return;
		}
		const body = this.rows.map((r, i) => {
			const done = !!r.grado;
			return `<tr class="${done ? "text-muted" : ""}">
				<td><input type="checkbox" data-i="${i}" data-f="checked" ${r.checked ? "checked" : ""} ${done ? "disabled" : ""}></td>
				<td><a href="/app/student/${encodeURIComponent(r.student)}" target="_blank">${esc(r.student_name || r.student)}</a>
					<div class="small text-muted">${esc(r.student)} · ${esc(r.student_status || "")}</div></td>
				<td class="small">${esc(r.program)}</td>
				<td><input class="form-control input-xs" data-i="${i}" data-f="degree_title" value="${esc(r.degree_title)}" placeholder="${__("Título")}" ${done ? "disabled" : ""}></td>
				<td><select class="form-control input-xs" data-i="${i}" data-f="level" ${done ? "disabled" : ""}>
					${["", "AS", "BS", "MS"].map((l) => `<option ${l === r.level ? "selected" : ""}>${l}</option>`).join("")}</select></td>
				<td><input type="date" class="form-control input-xs" data-i="${i}" data-f="conferral_date" value="${esc(r.conferral_date || "")}" max="${frappe.datetime.get_today()}" ${done ? "disabled" : ""}></td>
				<td class="small">${done ? `<a href="/app/grado/${encodeURIComponent(r.grado)}" target="_blank">${__("Ya tiene grado")}</a>` : ""}</td>
			</tr>`;
		}).join("");
		this.$table.html(`
			<div class="small text-muted mb-2"><span class="gg-count"></span>${this.truncated ? " · " + __("Se muestran los primeros 1000; usa los filtros.") : ""}</div>
			<div style="max-height: 420px; overflow: auto; border: 1px solid var(--border-color); border-radius: 8px;">
			<table class="table table-sm mb-0" style="font-size: 13px;">
				<thead style="position: sticky; top: 0; background: var(--fg-color); z-index: 1;"><tr>
					<th style="width: 28px;"><input type="checkbox" class="gg-all" title="${__("Seleccionar todos")}"></th>
					<th>${__("Estudiante")}</th><th>${__("Programa")}</th><th style="min-width: 220px;">${__("Título otorgado")}</th>
					<th style="width: 70px;">${__("Nivel")}</th><th style="width: 150px;">${__("Fecha de otorgamiento")}</th><th></th>
				</tr></thead>
				<tbody>${body}</tbody>
			</table></div>`);
		this.$table.find(".gg-all").on("change", (e) => {
			const on = e.target.checked;
			this.rows.forEach((r) => { if (!r.grado) r.checked = on; });
			this.$table.find('input[data-f="checked"]:not(:disabled)').prop("checked", on);
			this.update_count();
		});
		this.update_count();
	}

	on_input(e) {
		const el = e.target;
		if (el.dataset.i === undefined) return;
		const row = this.rows[cint(el.dataset.i)];
		row[el.dataset.f] = el.type === "checkbox" ? el.checked : el.value;
		this.update_count();
	}

	selected() {
		return this.rows.filter((r) => r.checked && !r.grado);
	}

	update_count() {
		const n = this.selected().length;
		this.$table.find(".gg-count").text(__("{0} estudiantes · {1} seleccionados", [this.rows.length, n]));
		this.dialog.set_primary_action(n ? __("Crear {0} grados", [n]) : __("Crear grados"), () => this.create());
	}

	apply(field, value) {
		const sel = this.selected();
		if (!sel.length) return frappe.msgprint(__("Primero marca los estudiantes."));
		if (!value) return frappe.msgprint(__("Indica el valor a aplicar."));
		sel.forEach((r) => { r[field] = value; });
		this.render();
	}

	create() {
		const sel = this.selected();
		if (!sel.length) return frappe.msgprint(__("Marca al menos un estudiante."));
		const missing = sel.filter((r) => !r.conferral_date || !(r.degree_title || "").trim());
		if (missing.length) {
			return frappe.msgprint({
				title: __("Faltan datos"),
				indicator: "orange",
				message: __("{0} de los seleccionados no tienen fecha de otorgamiento o título. Complétalos o usa «Aplicar a los seleccionados».", [missing.length]),
			});
		}
		const numbered = this.dialog.get_value("assign_diploma_number");
		frappe.confirm(
			__("Se crearán {0} grados {1}. El código de verificación y la fecha no se pueden cambiar después. ¿Continuar?", [
				sel.length, numbered ? __("con número de diploma") : __("sin número de diploma"),
			]),
			() => {
				frappe.call({
					method: "edtools_core.degrees_tool.create_grados",
					args: {
						rows: sel.map((r) => ({
							student: r.student, student_name: r.student_name, program: r.program,
							degree_title: r.degree_title, level: r.level, conferral_date: r.conferral_date,
						})),
						assign_diploma_number: numbered ? 1 : 0,
						save_program_titles: this.dialog.get_value("save_program_titles") ? 1 : 0,
					},
					freeze: true,
					freeze_message: __("Creando grados…"),
				}).then((r) => this.show_result(r.message || {}));
			}
		);
	}

	show_result(res) {
		const esc = frappe.utils.escape_html;
		const failed = (res.results || []).filter((x) => !x.ok);
		let html = `<p>${__("Grados creados: {0}", [`<b>${res.created || 0}</b>`])}</p>`;
		if (failed.length) {
			html += `<p class="text-danger">${__("No se pudieron crear {0}:", [failed.length])}</p><ul>` +
				failed.map((f) => `<li><b>${esc(f.student_name || f.student)}</b> (${esc(f.program)}): ${esc(f.error || "")}</li>`).join("") +
				"</ul>";
		}
		frappe.msgprint({ title: __("Resultado"), message: html, indicator: failed.length ? "orange" : "green" });
		this.listview.refresh();
		this.load();
	}
}
