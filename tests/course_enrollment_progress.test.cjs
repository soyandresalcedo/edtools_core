// node --test tests/course_enrollment_progress.test.cjs
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const source = fs.readFileSync(require.resolve(
	"../edtools_core/edtools_core/doctype/course_enrollment_import/course_enrollment_import.js"
), "utf8");

function setup(...states) {
	const timers = new Set();
	const frm = {
		doctype: "Course Enrollment Import", reloads: 0, buttons: [],
		dashboard: { set_headline_alert(text) { frm.text = text; }, clear_headline() {} },
		add_custom_button(label) { frm.buttons.push(label); return { addClass() {} }; },
		reload_doc() { frm.reloads++; },
	};
	const env = {
		window: { cur_frm: frm }, __: s => s,
		setTimeout(fn) { timers.add(fn); return fn; }, clearTimeout(fn) { timers.delete(fn); },
		frappe: {
			ui: { form: { on() {} } }, get_route: () => ["Form", frm.doctype],
			async call() {
				const status = states.shift();
				if (status === "offline") throw Error("offline");
				return { message: { status, running: ["queued", "started"].includes(status) } };
			},
		},
	};
	vm.runInNewContext(source, env);
	return { frm, timers, env, async start() { env.cei_watch(frm); await new Promise(setImmediate); },
		async tick() { const [fn] = timers; timers.delete(fn); await fn(); } };
}

test("sin Socket.IO: de cola a ejecución y una recarga al finalizar", async () => {
	const t = setup("queued", "started", "finished");
	await t.start();
	assert.match(t.frm.text, /cola/);
	await t.tick();
	assert.match(t.frm.text, /Procesando/);
	await t.tick();
	assert.equal(t.frm.reloads, 1);
	assert.equal(t.timers.size, 0);
	assert.deepEqual(t.frm.buttons, ["Ver progreso"]);
});

test("una reconexión no duplica temporizadores ni recarga otra vista", async () => {
	const t = setup("offline", "started", "started");
	await t.start();
	await t.tick();
	await t.start();
	assert.equal(t.timers.size, 1);
	t.env.window.cur_frm = null;
	await t.tick();
	assert.equal(t.timers.size, 0);
	assert.equal(t.frm.reloads, 0);
});

test("trabajo terminado antes de abrir el diálogo: recarga una sola vez", async () => {
	const t = setup("finished", "finished");
	t.frm.__cei_active = true;
	await t.start();
	await t.start();
	assert.equal(t.frm.reloads, 1);
	assert.equal(t.timers.size, 0);
});

test("la cola restaura el avance al reabrir el formulario sin Socket.IO", async () => {
	const t = setup();
	const progress = { current: 2, total: 4, progress: 50, message: "Procesando" };
	t.env.frappe.call = async () => ({ message: { status: "started", running: true, progress } });
	await t.start();
	assert.equal(t.frm.__cei_progress.current, 2);
	t.env.cei_render_progress(t.frm, { ...progress, current: 1 });
	assert.equal(t.frm.__cei_progress.current, 2);
});
