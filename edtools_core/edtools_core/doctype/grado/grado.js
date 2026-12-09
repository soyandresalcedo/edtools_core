// Copyright (c) 2026, EdTools and contributors

const CERT_FORMAT = "Constancia de Grado";

frappe.ui.form.on("Grado", {
	async program(frm) {
		if (!frm.doc.program) return;
		const { message: p } = await frappe.db.get_value("Program", frm.doc.program, ["program_abbreviation", "degree_level"]);
		const title = ((p && p.program_abbreviation) || "").trim();
		const level = edtools_level_from_text(frm.doc.program) || edtools_level_from_text(title) || (p && p.degree_level) || "";
		if (level && !frm.doc.level) frm.set_value("level", level);
		if (title && !frm.doc.degree_title) frm.set_value("degree_title", title);
	},

	student(frm) {
		if (!frm.doc.student || frm.doc.conferral_date) return;
		frappe.db.get_value("Student", frm.doc.student, "graduation_date").then(({ message }) => {
			if (message && message.graduation_date && !frm.doc.conferral_date) frm.set_value("conferral_date", message.graduation_date);
		});
	},

	refresh(frm) {
		if (frm.is_new()) {
			frm.set_intro(__("Al guardar, el sistema genera el código de verificación y, si corresponde, el número de diploma."), "blue");
			return;
		}
		frm.set_intro(
			frm.doc.status === "Revocado"
				? __("Grado revocado. La página pública lo muestra como revocado.")
				: __("La página pública muestra este grado como vigente."),
			frm.doc.status === "Revocado" ? "red" : "green"
		);

		const url = frm.doc.verification_url;

		frm.add_custom_button(__("Constancia PDF"), () => {
			const q = new URLSearchParams({ doctype: "Grado", name: frm.doc.name, format: CERT_FORMAT, no_letterhead: 1 });
			window.open(`/api/method/frappe.utils.print_format.download_pdf?${q}`);
		});
		frm.add_custom_button(__("Copiar enlace"), () => {
			frappe.utils.copy_to_clipboard(url);
		}, __("Verificación"));
		frm.add_custom_button(__("Ver página pública"), () => window.open(url), __("Verificación"));

		if (!frm.perm[0]?.write) return;
		if (frm.doc.status === "Vigente") {
			frm.add_custom_button(__("Revocar grado"), () => revoke(frm), __("Verificación"));
		} else {
			frm.add_custom_button(__("Restablecer como vigente"), () => {
				frappe.confirm(__("¿Volver a marcar este grado como vigente?"), () =>
					frm.call("reinstate").then(() => frm.reload_doc())
				);
			}, __("Verificación"));
		}
	},
});

function revoke(frm) {
	const d = new frappe.ui.Dialog({
		title: __("Revocar grado"),
		fields: [
			{
				fieldtype: "HTML",
				options: `<p class="text-muted">${__("La página de verificación mostrará este grado como revocado. El código seguirá funcionando.")}</p>`,
			},
			{ fieldname: "reason", fieldtype: "Small Text", label: __("Motivo (interno)"), reqd: 1 },
		],
		primary_action_label: __("Revocar"),
		primary_action({ reason }) {
			frm.call("revoke", { reason }).then(() => {
				d.hide();
				frm.reload_doc();
			});
		},
	});
	d.get_primary_btn().removeClass("btn-primary").addClass("btn-danger");
	d.show();
}

function edtools_level_from_text(text) {
	const t = (text || "").trim().toUpperCase();
	const m = t.match(/^\(?(AS|BS|MS)[) ]/);
	if (m) return m[1];
	if (/MASTER|MAESTR|MBA/.test(t)) return "MS";
	if (/BACHELOR|LICENCIA/.test(t)) return "BS";
	if (/ASSOCIATE|ASOCIAD/.test(t)) return "AS";
	return null;
}
