// Copyright (c) 2026, EdTools and contributors

const CERT_FORMAT = "Constancia de Grado";

frappe.ui.form.on("Grado", {
	program(frm) {
		const m = (frm.doc.program || "").toUpperCase().match(/^\((AS|BS|MS)\)/);
		if (m && !frm.doc.level) frm.set_value("level", m[1]);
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
