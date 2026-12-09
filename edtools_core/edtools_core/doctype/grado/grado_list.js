frappe.listview_settings["Grado"] = {
	add_fields: ["status"],
	get_indicator(doc) {
		return doc.status === "Revocado"
			? [__("Revocado"), "red", "status,=,Revocado"]
			: [__("Vigente"), "green", "status,=,Vigente"];
	},
};
