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
		listview.page.add_inner_button(__("Cargar desde Excel"), () => gg_upload(listview));
		listview.page.add_menu_item(__("Asignar números de diploma pendientes"), () => gg_number(listview));
		listview.page.add_action_item(__("Asignar número de diploma"), () =>
			gg_number(listview, listview.get_checked_items(true)));
	},
};

const GG_STYLE = `
.gg { --gg-r: 8px; font-size: 13px; }
.gg-filters { position: relative; z-index: 6; display: grid; grid-template-columns: auto minmax(200px, 1.2fr) minmax(290px, 1.1fr) minmax(200px, 1fr); gap: 14px 24px; align-items: end; }
.gg-filters > div { min-width: 0; }
.gg-program .awesomplete > ul { z-index: 30; max-height: 260px; overflow-y: auto; }
.gg-label { display: block; font-size: 11px; font-weight: 600; letter-spacing: .02em; text-transform: uppercase; color: var(--text-muted); margin-bottom: 6px; }
.gg-seg { display: inline-flex; background: var(--control-bg); border-radius: var(--gg-r); padding: 3px; gap: 2px; }
.gg-seg button { border: 0; background: transparent; padding: 5px 12px; border-radius: 6px; color: var(--text-muted); font-weight: 500; white-space: nowrap; }
.gg-seg button.on { background: var(--fg-color); color: var(--text-color); box-shadow: var(--shadow-sm, 0 1px 2px rgba(0,0,0,.08)); }
.gg-program .frappe-control { margin: 0; }
.gg-program .form-group { margin-bottom: 0; }
.gg-program .control-label, .gg-program .help-box { display: none; }
.gg-range { display: flex; align-items: center; gap: 8px; }
.gg-range .gg-input { flex: 1 1 0; min-width: 0; }
.gg-range span { color: var(--text-muted); }
.gg-input { width: 100%; height: 30px; padding: 4px 10px; border: 1px solid transparent; border-radius: var(--gg-r); background: var(--control-bg); color: var(--text-color); font-size: 13px; outline: none; }
.gg-input:focus { border-color: var(--primary); background: var(--fg-color); box-shadow: 0 0 0 2px var(--bg-blue, rgba(46,125,229,.15)); }
.gg-input::placeholder { color: var(--text-light); }
[data-theme="dark"] .gg input[type="date"] { color-scheme: dark; }
.gg select.gg-input { padding-right: 22px; appearance: none; background-image: linear-gradient(45deg, transparent 50%, var(--text-muted) 50%), linear-gradient(135deg, var(--text-muted) 50%, transparent 50%); background-position: calc(100% - 12px) 13px, calc(100% - 8px) 13px; background-size: 4px 4px; background-repeat: no-repeat; }
.gg-search { position: relative; }
.gg-search svg { position: absolute; left: 9px; top: 8px; width: 14px; height: 14px; color: var(--text-light); }
.gg-search .gg-input { padding-left: 30px; }
.gg-chips { position: relative; z-index: 1; display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px; }
.gg-chip { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--border-color); border-radius: 999px; padding: 4px 12px; background: var(--fg-color); color: var(--text-muted); cursor: pointer; user-select: none; }
.gg-chip.on { border-color: var(--primary); color: var(--primary); background: var(--bg-blue, rgba(46,125,229,.08)); }
.gg-chip .dot { width: 14px; height: 14px; border-radius: 50%; border: 1.5px solid currentColor; display: grid; place-items: center; }
.gg-chip.on .dot::after { content: ""; width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
.gg-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 16px 0 8px; }
.gg-count { color: var(--text-muted); }
.gg-count b { color: var(--text-color); }
.gg-link { border: 0; background: none; color: var(--primary); padding: 0; font-weight: 500; }
.gg-link + .gg-link { margin-left: 14px; }
.gg-wrap { position: relative; z-index: 0; border: 1px solid var(--border-color); border-radius: 10px; overflow: auto; max-height: min(50vh, 480px); }
.gg-table { width: 100%; border-collapse: separate; border-spacing: 0; table-layout: fixed; }
.gg-table th { position: sticky; top: 0; z-index: 2; background: var(--subtle-fg, var(--control-bg)); color: var(--text-muted); font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: .02em; text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border-color); }
.gg-table td { padding: 8px 10px; border-bottom: 1px solid var(--border-color); vertical-align: middle; }
.gg-table tr:last-child td { border-bottom: 0; }
.gg-table tbody tr { cursor: pointer; transition: background .1s; }
.gg-table tbody tr:hover td { background: var(--subtle-fg, var(--control-bg)); }
.gg-table tbody tr.sel td { background: var(--bg-blue, rgba(46,125,229,.06)); }
.gg-table tbody tr.done { cursor: default; opacity: .6; }
.gg-table tbody tr.missing td { box-shadow: inset 0 0 0 9999px rgba(229, 62, 62, .06); }
.gg-table tbody tr.missing .gg-input.empty { border-color: var(--red-500, #e53e3e); }
.gg-table input[type="checkbox"] { margin: 0; cursor: pointer; }
.gg-name { font-weight: 600; color: var(--text-color); }
.gg-sub { display: flex; align-items: center; gap: 6px; margin-top: 2px; color: var(--text-muted); font-size: 12px; }
.gg-pill { display: inline-block; padding: 0 7px; border-radius: 999px; font-size: 11px; line-height: 18px; font-weight: 500; background: var(--bg-gray, var(--control-bg)); color: var(--text-on-gray, var(--text-muted)); }
.gg-pill.Graduated { background: var(--bg-blue); color: var(--text-on-blue); }
.gg-pill.Active { background: var(--bg-green); color: var(--text-on-green); }
.gg-prog { color: var(--text-muted); line-height: 1.35; }
.gg-empty { padding: 40px 16px; text-align: center; color: var(--text-muted); }
.gg-bulk { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 16px; padding: 12px 14px; border-radius: 10px; background: var(--subtle-fg, var(--control-bg)); }
.gg-bulk .ttl { font-weight: 600; margin-right: 4px; }
.gg-bulk .grp { display: flex; gap: 6px; align-items: center; }
.gg-bulk .gg-input { background: var(--fg-color); }
.gg-bulk[data-n="0"] .grp { opacity: .55; pointer-events: none; }
.gg-opts { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 14px; }
.gg-opt { display: flex; gap: 10px; align-items: flex-start; padding: 10px 12px; border: 1px solid var(--border-color); border-radius: 10px; cursor: pointer; }
.gg-opt input { margin-top: 3px; }
.gg-opt b { display: block; font-weight: 600; color: var(--text-color); }
.gg-opt span { color: var(--text-muted); font-size: 12px; }
.gg-imported .gg-filters, .gg-imported .gg-chips { display: none; }
.gg-banner { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; padding: 12px 14px; border-radius: 10px; background: var(--subtle-fg, var(--control-bg)); }
.gg-stats { display: flex; gap: 6px; flex-wrap: wrap; }
.gg-pill.warn { background: var(--bg-orange, #fff3e0); color: var(--text-on-orange, #b45309); }
.gg-pill.err, .gg-err { color: var(--red-600, #c53030); }
.gg-pill.err { background: var(--bg-red, #fde8e8); }
.gg-err, .gg-warn, .gg-note { font-size: 12px; margin-top: 3px; }
.gg-warn { color: var(--text-on-orange, #b45309); }
.gg-note { color: var(--text-light); }
.gg-table tbody tr.err { opacity: 1; }
.gg-table tbody tr.err td { background: rgba(229, 62, 62, .04); }
@media (max-width: 1100px) { .gg-filters { grid-template-columns: auto 1fr; } }
@media (max-width: 700px) { .gg-filters, .gg-opts { grid-template-columns: 1fr; } }
`;

class GenerarGrados {
	constructor(listview, opts = {}) {
		this.listview = listview;
		this.imported = opts.imported || null;
		this.rows = [];
		this.state = { student_status: "Graduated", program: "", date_from: "", date_to: "", search: "", only_pending: 1, without_date: 1 };
		if (!document.getElementById("gg-style")) {
			document.head.insertAdjacentHTML("beforeend", `<style id="gg-style">${GG_STYLE}</style>`);
		}
		this.make();
		if (this.imported) this.set_rows(this.imported.rows, true);
		else this.load();
	}

	set_rows(rows, imported) {
		this.rows = (rows || []).map((row) => ({
			...row,
			checked: imported ? !row.error && !row.grado && !row.needs_program : false,
			conferral_date: (imported ? row.conferral_date : row.graduation_date) || "",
			degree_title: row.degree_title || "",
			level: row.level || "",
		}));
		this.render();
	}

	make() {
		this.dialog = new frappe.ui.Dialog({
			title: this.imported ? __("Cargar grados desde Excel") : __("Generar grados"),
			size: "extra-large",
			fields: [{ fieldtype: "HTML", fieldname: "body" }],
			primary_action_label: __("Crear grados"),
			primary_action: () => this.create(),
		});
		const $b = (this.$b = this.dialog.fields_dict.body.$wrapper);
		$b.html(`<div class="gg ${this.imported ? "gg-imported" : ""}">
			${this.imported ? this.import_banner() : ""}
			<div class="gg-filters">
				<div><span class="gg-label">${__("Estudiantes")}</span>
					<div class="gg-seg">
						<button type="button" data-status="Graduated" class="on">${__("Graduados")}</button>
						<button type="button" data-status="Todos">${__("Todos")}</button>
					</div></div>
				<div><span class="gg-label">${__("Programa")}</span><div class="gg-program"></div></div>
				<div><span class="gg-label">${__("Fecha de grado")}</span>
					<div class="gg-range"><input type="date" class="gg-input" data-filter="date_from" title="${__("Desde")}"><span>–</span><input type="date" class="gg-input" data-filter="date_to" title="${__("Hasta")}"></div></div>
				<div><span class="gg-label">${__("Buscar")}</span>
					<div class="gg-search">
						<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
						<input class="gg-input" data-filter="search" placeholder="${__("Nombre o ID del estudiante")}"></div></div>
			</div>
			<div class="gg-chips">
				<span class="gg-chip on" data-toggle="only_pending"><span class="dot"></span>${__("Ocultar los que ya tienen grado")}</span>
				<span class="gg-chip on" data-toggle="without_date"><span class="dot"></span>${__("Incluir los que no tienen fecha de grado")}</span>
			</div>
			<div class="gg-toolbar">
				<div class="gg-count"></div>
				<div><button type="button" class="gg-link" data-act="all">${__("Seleccionar todos")}</button><button type="button" class="gg-link" data-act="none">${__("Quitar selección")}</button></div>
			</div>
			<div class="gg-wrap"></div>
			<div class="gg-bulk" data-n="0">
				<span class="ttl gg-bulk-ttl"></span>
				<div class="grp"><input type="date" class="gg-input" data-bulk="conferral_date" style="width: 150px" max="${frappe.datetime.get_today()}">
					<button type="button" class="btn btn-default btn-xs" data-apply="conferral_date">${__("Poner fecha")}</button></div>
				<div class="grp"><input class="gg-input" data-bulk="degree_title" style="width: 280px" placeholder="${__("Título otorgado")}">
					<button type="button" class="btn btn-default btn-xs" data-apply="degree_title">${__("Poner título")}</button></div>
			</div>
			<div class="gg-opts">
				<label class="gg-opt"><input type="checkbox" data-opt="assign_diploma_number" checked>
					<div><b>${__("Asignar número de diploma")}</b><span>${__("Ej.: MS-2026-00001. Desmárcalo solo si vas a cargar por partes: al final usa ⋯ → «Asignar números de diploma pendientes» para numerarlos en orden de fecha.")}</span></div></label>
				<label class="gg-opt"><input type="checkbox" data-opt="save_program_titles" checked>
					<div><b>${__("Guardar el título en el programa")}</b><span>${__("Si el programa no tiene abreviación (título), se guarda la que escribas.")}</span></div></label>
			</div>
		</div>`);

		// Programa: control Link de Frappe (autocompletado)
		this.program = frappe.ui.form.make_control({
			parent: $b.find(".gg-program"),
			df: { fieldtype: "Link", options: "Program", fieldname: "gg_program", placeholder: __("Todos los programas"),
				change: () => this.set_filter("program", this.program.get_value() || "") },
			render_input: true,
		});
		this.program.refresh();

		const reload = frappe.utils.debounce(() => this.load(), 300);
		this.set_filter = (key, value) => { if (this.state[key] !== value) { this.state[key] = value; reload(); } };

		$b.on("click", ".gg-seg button", (e) => {
			$b.find(".gg-seg button").removeClass("on");
			$(e.currentTarget).addClass("on");
			this.set_filter("student_status", e.currentTarget.dataset.status);
		});
		$b.on("input change", "[data-filter]", (e) => this.set_filter(e.target.dataset.filter, e.target.value));
		$b.on("click", ".gg-chip", (e) => {
			const $c = $(e.currentTarget).toggleClass("on");
			this.set_filter($c.data("toggle"), $c.hasClass("on") ? 1 : 0);
		});
		$b.on("click", "[data-act]", (e) => this.select_all(e.currentTarget.dataset.act === "all"));
		$b.on("click", "[data-apply]", (e) => {
			const f = e.currentTarget.dataset.apply;
			this.apply(f, $b.find(`[data-bulk="${f}"]`).val());
		});

		// Tabla
		$b.on("click", "tbody tr", (e) => {
			if ($(e.target).is("input, select, a, option")) return;
			const i = e.currentTarget.dataset.i;
			if (i === undefined || this.rows[i].grado) return;
			this.toggle(cint(i), !this.rows[i].checked);
		});
		$b.on("change", "tbody input[type=checkbox]", (e) => this.toggle(cint(e.target.dataset.i), e.target.checked));
		$b.on("input change", "tbody [data-f]", (e) => {
			const row = this.rows[cint(e.target.dataset.i)];
			row[e.target.dataset.f] = e.target.value;
			$(e.target).toggleClass("empty", !e.target.value);
		});
		$b.on("change", "thead input[type=checkbox]", (e) => this.select_all(e.target.checked));
		$b.on("change", "tbody [data-prog]", (e) => {
			const r = this.rows[cint(e.target.dataset.i)];
			const o = (r.program_options || []).find((x) => x.program === e.target.value);
			r.program = o ? o.program : null;
			r.degree_title = (o && o.title) || r.degree_title || "";
			r.level = (o && o.level) || r.level || "";
			r.needs_program = !o;
			r.checked = !!o;
			this.render();
		});

		this.dialog.show();
	}

	load() {
		this.$b.find(".gg-wrap").html(`<div class="gg-empty">${__("Buscando…")}</div>`);
		frappe.call({ method: "edtools_core.degrees_tool.get_candidates", args: this.state }).then((r) => {
			const data = r.message || {};
			this.truncated = data.truncated;
			this.set_rows(data.rows, false);
		});
	}

	render() {
		const esc = frappe.utils.escape_html;
		const $wrap = this.$b.find(".gg-wrap");
		if (!this.rows.length) {
			$wrap.html(`<div class="gg-empty">${__("No hay estudiantes con estos filtros.")}</div>`);
			return this.update();
		}
		const today = frappe.datetime.get_today();
		const norm = (t) => (t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/\s+/g, " ").trim().toUpperCase();
		const body = this.rows.map((r, i) => {
			const done = !!r.grado || !!r.error;
			const dis = done ? "disabled" : "";
			const notes = [];
			if (r.error) notes.push(`<div class="gg-err">${esc(r.error)}</div>`);
			if (r.needs_program) notes.push(`<div class="gg-warn">${__("Tiene varios programas: elige cuál.")}</div>`);
			if (r.excel_name && norm(r.excel_name) !== norm(r.student_name)) notes.push(`<div class="gg-note">${__("En el archivo")}: ${esc(r.excel_name)}</div>`);
			const program = r.program_options && r.program_options.length > 1 && !done
				? `<select class="gg-input ${r.program ? "" : "empty"}" data-i="${i}" data-prog="1">
					<option value="">${__("Elige el programa…")}</option>
					${r.program_options.map((o) => `<option value="${esc(o.program)}" ${o.program === r.program ? "selected" : ""}>${esc(o.program)}</option>`).join("")}
				</select>`
				: esc(r.program || "—");
			return `<tr data-i="${i}" class="${done ? "done" : ""} ${r.error ? "err" : ""} ${r.checked ? "sel" : ""}">
				<td><input type="checkbox" data-i="${i}" ${r.checked ? "checked" : ""} ${this.selectable(r) ? "" : "disabled"}></td>
				<td><div class="gg-name">${esc(r.student_name || r.student)}</div>
					<div class="gg-sub"><a href="/app/student/${encodeURIComponent(r.student)}" target="_blank">${esc(r.student)}</a>
					${r.student_status ? `<span class="gg-pill ${esc(r.student_status)}">${esc(__(r.student_status))}</span>` : ""}</div>${notes.join("")}</td>
				<td class="gg-prog">${program}${r.excel_program ? `<div class="gg-note">${esc(r.excel_program)}</div>` : ""}</td>
				<td>${r.error ? "" : r.grado
					? `<a href="/app/grado/${encodeURIComponent(r.grado)}" target="_blank">${__("Ya tiene grado")}</a>`
					: `<input class="gg-input ${r.degree_title ? "" : "empty"}" data-i="${i}" data-f="degree_title" value="${esc(r.degree_title)}" placeholder="${__("Título otorgado")}">`}</td>
				<td><select class="gg-input ${r.level ? "" : "empty"}" data-i="${i}" data-f="level" ${dis}>
					${["", "AS", "BS", "MS"].map((l) => `<option value="${l}" ${l === r.level ? "selected" : ""}>${l || "—"}</option>`).join("")}</select></td>
				<td><input type="date" class="gg-input ${r.conferral_date ? "" : "empty"}" data-i="${i}" data-f="conferral_date" value="${esc(r.conferral_date || "")}" max="${today}" ${dis}></td>
			</tr>`;
		}).join("");
		$wrap.html(`<table class="gg-table">
			<colgroup><col style="width: 40px"><col style="width: 25%"><col style="width: 21%"><col><col style="width: 74px"><col style="width: 150px"></colgroup>
			<thead><tr><th><input type="checkbox" title="${__("Seleccionar todos")}"></th><th>${__("Estudiante")}</th><th>${__("Programa")}</th>
				<th>${__("Título otorgado")}</th><th>${__("Nivel")}</th><th>${__("Fecha de otorgamiento")}</th></tr></thead>
			<tbody>${body}</tbody></table>`);
		this.update();
	}

	toggle(i, on) {
		const r = this.rows[i];
		if (!this.selectable(r)) return;
		r.checked = on;
		const $tr = this.$b.find(`tbody tr[data-i="${i}"]`).toggleClass("sel", on).removeClass("missing");
		$tr.find("input[type=checkbox]").prop("checked", on);
		this.update();
	}

	select_all(on) {
		this.rows.forEach((r) => { if (this.selectable(r)) r.checked = on; });
		this.render();
	}

	selectable(r) {
		return !r.grado && !r.error && !r.needs_program && !!r.program;
	}

	selected() {
		return this.rows.filter((r) => r.checked && this.selectable(r));
	}

	import_banner() {
		const rows = this.imported.rows || [];
		const ok = rows.filter((r) => !r.error && !r.grado && !r.needs_program).length;
		const has = rows.filter((r) => r.grado).length;
		const warn = rows.filter((r) => r.needs_program).length;
		const err = rows.filter((r) => r.error).length;
		const esc = frappe.utils.escape_html;
		return `<div class="gg-banner">
			<div><b>${esc(this.imported.filename || "")}</b> · ${__("{0} filas", [rows.length])}
				<div class="gg-note">${__("Columnas usadas")}: ID → ${esc(this.imported.columns.id || "—")}, ${__("fecha")} → ${esc(this.imported.columns.date || "—")}${this.imported.columns.program ? `, ${__("programa")} → ${esc(this.imported.columns.program)}` : ""}</div></div>
			<div class="gg-stats">
				<span class="gg-pill Active">${__("{0} listos", [ok])}</span>
				${warn ? `<span class="gg-pill warn">${__("{0} por elegir programa", [warn])}</span>` : ""}
				${has ? `<span class="gg-pill">${__("{0} ya tienen grado", [has])}</span>` : ""}
				${err ? `<span class="gg-pill err">${__("{0} con problemas", [err])}</span>` : ""}
			</div></div>`;
	}

	update() {
		const n = this.selected().length;
		const pending = this.rows.filter((r) => this.selectable(r)).length;
		this.$b.find(".gg-count").html(
			__("{0} estudiantes · {1} seleccionados", [`<b>${this.rows.length}</b>`, `<b>${n}</b>`]) +
			(this.truncated ? ` · ${__("se muestran los primeros 1000, usa los filtros")}` : "")
		);
		this.$b.find("thead input[type=checkbox]").prop("checked", pending > 0 && n === pending).prop("indeterminate", n > 0 && n < pending);
		this.$b.find(".gg-bulk").attr("data-n", n);
		this.$b.find(".gg-bulk-ttl").text(n ? __("Aplicar a {0} seleccionados:", [n]) : __("Selecciona estudiantes para aplicarles fecha o título:"));
		this.dialog.set_primary_action(n ? __("Crear {0} grados", [n]) : __("Crear grados"), () => this.create());
	}

	apply(field, value) {
		const sel = this.selected();
		if (!sel.length) return;
		if (!value) return frappe.show_alert({ message: __("Escribe primero el valor a aplicar."), indicator: "orange" });
		sel.forEach((r) => { r[field] = value; });
		this.render();
		frappe.show_alert({ message: __("Aplicado a {0} estudiantes.", [sel.length]), indicator: "green" });
	}

	create() {
		const sel = this.selected();
		if (!sel.length) return frappe.show_alert({ message: __("Marca al menos un estudiante."), indicator: "orange" });
		const missing = sel.filter((r) => !r.conferral_date || !(r.degree_title || "").trim());
		if (missing.length) {
			this.rows.forEach((r, i) => this.$b.find(`tbody tr[data-i="${i}"]`).toggleClass("missing", missing.includes(r)));
			const first = this.$b.find("tbody tr.missing").get(0);
			if (first) first.scrollIntoView({ block: "center", behavior: "smooth" });
			return frappe.show_alert({
				message: __("{0} seleccionados no tienen fecha de otorgamiento o título (marcados en rojo).", [missing.length]),
				indicator: "red",
			}, 6);
		}
		const numbered = this.$b.find('[data-opt="assign_diploma_number"]').is(":checked");
		frappe.confirm(
			__("Se crearán {0} grados {1}. El código de verificación y la fecha no se pueden cambiar después. ¿Continuar?", [
				`<b>${sel.length}</b>`, numbered ? __("con número de diploma") : __("sin número de diploma"),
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
						save_program_titles: this.$b.find('[data-opt="save_program_titles"]').is(":checked") ? 1 : 0,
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
		if (!this.imported) return this.load();
		(res.results || []).forEach((x) => {
			if (!x.ok) return;
			const r = this.rows.find((y) => y.student === x.student && y.program === x.program);
			if (r) { r.grado = x.grado; r.checked = false; }
		});
		this.render();
	}
}

function gg_upload(listview) {
	const d = new frappe.ui.Dialog({
		title: __("Cargar graduados desde Excel"),
		fields: [
			{ fieldtype: "HTML", fieldname: "help", options: `<div class="text-muted" style="font-size: 13px; line-height: 1.5;">
				${__("El archivo debe tener una columna con el <b>ID del estudiante</b> (EDU-STU-…) y otra con la <b>fecha de grado</b> (p. ej. «Fecha de grado» o «Fecha de estado»). Si trae el <b>programa</b>, se usa para escoger la matrícula correcta.")}
				<br>${__("El archivo solo se lee: no se guarda en el sistema. Antes de crear nada podrás revisar cada fila.")}</div>` },
			{ fieldtype: "Select", fieldname: "date_format", label: __("Formato de la fecha en el archivo"), reqd: 1, default: "MDY",
				options: [{ value: "MDY", label: __("Mes/Día/Año (07/24/2026)") }, { value: "DMY", label: __("Día/Mes/Año (24/07/2026)") }] },
			{ fieldtype: "HTML", fieldname: "file", options: `<input type="file" accept=".xlsx,.csv" class="form-control" style="padding: 6px;">` },
		],
		primary_action_label: __("Leer archivo"),
		primary_action(values) {
			const file = d.$wrapper.find("input[type=file]")[0].files[0];
			if (!file) return frappe.show_alert({ message: __("Elige el archivo."), indicator: "orange" });
			if (file.size > 5 * 1024 * 1024) return frappe.msgprint(__("El archivo pesa más de 5 MB."));
			const reader = new FileReader();
			reader.onload = () => {
				frappe.call({
					method: "edtools_core.degrees_tool.parse_graduates_file",
					args: { filename: file.name, content: reader.result, date_format: values.date_format },
					freeze: true,
					freeze_message: __("Leyendo y cruzando con el SIS…"),
				}).then((r) => {
					d.hide();
					new GenerarGrados(listview, { imported: r.message });
				});
			};
			reader.readAsDataURL(file);
		},
	});
	d.show();
}

function gg_number(listview, names) {
	const args = names && names.length ? { names } : {};
	frappe.call({ method: "edtools_core.degrees_tool.pending_diploma_numbers", args }).then((r) => {
		const n = r.message || 0;
		if (!n) return frappe.msgprint(__("No hay grados vigentes sin número de diploma{0}.", [args.names ? " " + __("en la selección") : ""]));
		frappe.confirm(
			__("Se asignará número de diploma a <b>{0}</b> grados, en orden de fecha de otorgamiento, por nivel y año (ej.: MS-2025-00001, MS-2026-00001). El ID de cada registro pasará a ser su número. <br><br>Los números no se pueden cambiar después. ¿Continuar?", [n]),
			() => frappe.call({
				method: "edtools_core.degrees_tool.assign_diploma_numbers",
				args,
				freeze: true,
				freeze_message: __("Asignando números…"),
			}).then((res) => {
				const m = res.message || {};
				frappe.msgprint({
					title: __("Números asignados"),
					indicator: "green",
					message: __("Se numeraron {0} grados ({1} … {2}).", [`<b>${m.count}</b>`, m.first || "", m.last || ""]),
				});
				listview.refresh();
			})
		);
	});
}
