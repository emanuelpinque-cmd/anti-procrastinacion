// Vigilante bridge: writes the current task and focus-mode state to a local JSON file
// that the anti-procrastination watcher reads. Nothing leaves the computer.
"use strict";

// Node script run by Super Productivity (only fs/path/os, so it runs in-process).
// args[0] is the JSON text to write. Written to a temp file and renamed (atomic).
const SCRIPT = `
const fs = require('fs');
const path = require('path');
const os = require('os');
const dir = path.join(os.homedir(), '.local', 'state', 'vigilante');
fs.mkdirSync(dir, { recursive: true });
const tmp = path.join(dir, 'superproductivity.json.tmp');
fs.writeFileSync(tmp, args[0]);
fs.renameSync(tmp, path.join(dir, 'superproductivity.json'));
return true;
`;

// Focus-mode actions -> watcher state
const ACCIONES = {
  "[FocusMode] Start Session": "sesion",
  "[FocusMode] Resume Session": "sesion",
  "[FocusMode] Complete Break": "sesion",
  "[FocusMode] Skip Break": "sesion",
  "[Pomodoro] Start Pomodoro": "sesion",
  "[FocusMode] Pause Session": "pausa",
  "[FocusMode] Start Break": "descanso",
  "[FocusMode] Complete Session": "descanso",
  "[FocusMode] Cancel Session": "inactivo",
  "[FocusMode] End Flowtime Session": "inactivo",
};

const estado = {
  foco: "inactivo",
  foco_desde: Date.now(),
  duracion_min: null,     // length of the focus block (min), if SP tells us
  descanso_min: null,     // length of the current break (min), if SP tells us
  tarea_id: null,         // task being tracked right now (null = timer paused)
  ultima_tarea_id: null,  // last tracked task (to keep its info while paused)
  trackeando_desde: Date.now(),
  sesiones_completas: 0,  // focus sessions SP completed since SP started (pomodoros / countdowns)
  modo_foco: null,        // "Pomodoro" | "Countdown" | "Flowtime" (last one set)
  evento: "inicio",
};

const MS_MIN = 60000;

async function datosTarea(id) {
  if (!id) {
    return null;
  }
  const tareas = await PluginAPI.getTasks();
  const t = tareas.find((x) => x.id === id);
  if (!t) {
    return null;
  }
  // Subtasks have no tags in SP: they inherit the parent's tags and project
  const padre = t.parentId ? tareas.find((x) => x.id === t.parentId) : null;
  let tagIds = (t.tagIds || []).slice();
  if (padre) {
    tagIds = tagIds.concat(padre.tagIds || []);
  }
  let proyecto = "";
  try {
    const proyectos = await PluginAPI.getAllProjects();
    const p = proyectos.find((x) => x.id === (t.projectId || (padre && padre.projectId)));
    if (p) {
      proyecto = p.title;
    }
  } catch (e) {
    // no permission or no projects: leave it empty
  }
  let etiquetas = [];
  try {
    const tags = await PluginAPI.getAllTags();
    etiquetas = tags.filter((x) => tagIds.includes(x.id)).map((x) => x.title);
  } catch (e) {
    // same
  }
  const subtareas = tareas
    .filter((x) => (t.subTaskIds || []).includes(x.id))
    .map((x) => (x.isDone ? "[x] " : "[ ] ") + x.title);
  return {
    id: t.id,
    titulo: padre ? padre.title + " > " + t.title : t.title,
    notas: ((padre && padre.notes ? padre.notes + "\n" : "") + (t.notes || "")).slice(0, 1500),
    proyecto: proyecto,
    etiquetas: etiquetas,
    subtareas: subtareas,
    estimado_min: Math.round((t.timeEstimate || 0) / MS_MIN),
    gastado_min: Math.round((t.timeSpent || 0) / MS_MIN),
    hecha: !!t.isDone,
  };
}

async function escribir(evento) {
  estado.evento = evento;
  const salida = {
    ts: Date.now(),
    evento: evento,
    foco: estado.foco,
    foco_desde: estado.foco_desde,
    duracion_min: estado.duracion_min,
    descanso_min: estado.descanso_min,
    trackeando: estado.tarea_id !== null,
    sesiones_completas: estado.sesiones_completas,
    modo_foco: estado.modo_foco,
    trackeando_desde: estado.trackeando_desde,
    tarea: await datosTarea(estado.tarea_id || estado.ultima_tarea_id),
  };
  const r = await PluginAPI.executeNodeScript({ script: SCRIPT, args: [JSON.stringify(salida)], timeout: 5000 });
  if (!r || !r.success) {
    console.warn("[vigilante-bridge] no pude escribir el estado", r && r.error);
  }
}

PluginAPI.registerHook("currentTaskChange", async (e) => {
  const nuevo = e && e.current ? e.current.id : null;
  if (nuevo !== estado.tarea_id) {
    estado.tarea_id = nuevo;
    estado.trackeando_desde = Date.now();
    if (nuevo !== null) {
      estado.ultima_tarea_id = nuevo;
    }
    await escribir(nuevo === null ? "tarea_pausada" : "tarea");
  }
});

PluginAPI.registerHook("taskComplete", async () => {
  await escribir("tarea_completada");
});

PluginAPI.registerHook("action", async (a) => {
  // The hook may give the action itself or wrap it: accept both shapes
  let accion = a;
  if (a && a.action && a.action.type) {
    accion = a.action;
  }
  const tipo = accion && accion.type;
  if (tipo === "[FocusMode] Complete Session" || tipo === "[FocusMode] End Flowtime Session") {
    estado.sesiones_completas = estado.sesiones_completas + 1;
  }
  if (tipo === "[FocusMode] Set Mode" && accion.mode) {
    estado.modo_foco = accion.mode;
  }
  const nuevo = ACCIONES[tipo];
  if (nuevo === undefined) {
    return;
  }
  if (nuevo !== estado.foco) {
    estado.foco = nuevo;
    estado.foco_desde = Date.now();
  }
  // Session or break length, if the action carries it (ms)
  const dur = accion.duration || (accion.payload && accion.payload.duration);
  if (typeof dur === "number" && dur > 0) {
    if (nuevo === "descanso") {
      estado.descanso_min = Math.round(dur / MS_MIN);
    } else if (nuevo === "sesion") {
      estado.duracion_min = Math.round(dur / MS_MIN);
    }
  }
  if (nuevo === "sesion") {
    estado.descanso_min = null;
  }
  await escribir(tipo);
});

// ---------------------------------------------------------------------------
// Command channel: Claude (or any local script) writes
//   ~/.local/state/vigilante/sp_comandos.json  = [ {op, ...}, ... ]
// and the plugin runs them with the official API every 5 s. Results go to
// sp_resultados.json and "exportar" writes sp_export.json.
// Ops: addTag {title, color?} | addProject {title} |
//      addTask {title, notes?, proyecto?, etiquetas?[], estimado_min?, dueDay?, padre?} |
//      updateTask {taskId, cambios{}} | startTask {taskId} | exportar |
//      startFocus {taskId, modo: "Pomodoro"|"Countdown", minutos} | stopFocus |
//      moverTiempo {desde, dia, hacia: [{taskId, ms}]}
// "padre" can be a real task id or "ref:<ref>" of an addTask in the same batch.
// ---------------------------------------------------------------------------
const LEER_COMANDOS = `
const fs = require('fs');
const path = require('path');
const os = require('os');
const ruta = path.join(os.homedir(), '.local', 'state', 'vigilante', 'sp_comandos.json');
if (!fs.existsSync(ruta)) {
  return null;
}
const texto = fs.readFileSync(ruta, 'utf8');
fs.renameSync(ruta, ruta + '.procesado');
return texto;
`;

const ESCRIBIR_ARCHIVO = `
const fs = require('fs');
const path = require('path');
const os = require('os');
const dir = path.join(os.homedir(), '.local', 'state', 'vigilante');
fs.mkdirSync(dir, { recursive: true });
const tmp = path.join(dir, args[0] + '.tmp');
fs.writeFileSync(tmp, args[1]);
fs.renameSync(tmp, path.join(dir, args[0]));
return true;
`;

async function guardar(nombre, datos) {
  await PluginAPI.executeNodeScript({ script: ESCRIBIR_ARCHIVO, args: [nombre, JSON.stringify(datos, null, 1)], timeout: 5000 });
}

function idDe(r) {
  // Some API calls return the id, others the whole object
  if (typeof r === "string") {
    return r;
  }
  if (r && r.id) {
    return r.id;
  }
  return null;
}

async function exportar() {
  const tareas = await PluginAPI.getTasks();
  const proyectos = await PluginAPI.getAllProjects();
  const tags = await PluginAPI.getAllTags();
  const nombreProy = {};
  proyectos.forEach((p) => { nombreProy[p.id] = p.title; });
  const nombreTag = {};
  tags.forEach((t) => { nombreTag[t.id] = t.title; });
  await guardar("sp_export.json", {
    ts: Date.now(),
    proyectos: proyectos.map((p) => ({ id: p.id, titulo: p.title })),
    etiquetas: tags.map((t) => ({ id: t.id, titulo: t.title })),
    tareas: tareas.map((t) => ({
      id: t.id, titulo: t.title, hecha: !!t.isDone, proyecto: nombreProy[t.projectId] || "",
      etiquetas: (t.tagIds || []).map((x) => nombreTag[x] || x), padre: t.parentId || null,
      notas: (t.notes || "").slice(0, 500), estimado_min: Math.round((t.timeEstimate || 0) / MS_MIN),
      gastado_min: Math.round((t.timeSpent || 0) / MS_MIN), dueDay: t.dueDay || null,
      tiempo_por_dia_min: Object.fromEntries(Object.entries(t.timeSpentOnDay || {})
        .map(([d, ms]) => [d, Math.round(ms / MS_MIN)])),
    })),
  });
}

async function correrComando(c, refs) {
  if (c.op === "exportar") {
    await exportar();
    return "ok";
  }
  if (c.op === "addTag") {
    const ya = (await PluginAPI.getAllTags()).find((t) => t.title === c.title);
    if (ya) {
      return ya.id;
    }
    return idDe(await PluginAPI.addTag({ title: c.title, color: c.color || "#4da3ff" }));
  }
  if (c.op === "addProject") {
    const ya = (await PluginAPI.getAllProjects()).find((p) => p.title === c.title);
    if (ya) {
      return ya.id;
    }
    return idDe(await PluginAPI.addProject({ title: c.title }));
  }
  if (c.op === "addTask") {
    const datos = { title: c.title };
    if (c.notes) {
      datos.notes = c.notes;
    }
    if (c.estimado_min) {
      datos.timeEstimate = c.estimado_min * MS_MIN;
    }
    if (c.dueDay) {
      datos.dueDay = c.dueDay;
    }
    if (c.proyecto) {
      const p = (await PluginAPI.getAllProjects()).find((x) => x.title === c.proyecto);
      if (p) {
        datos.projectId = p.id;
      }
    }
    if (c.etiquetas && c.etiquetas.length) {
      const tags = await PluginAPI.getAllTags();
      datos.tagIds = c.etiquetas.map((n) => {
        const t = tags.find((x) => x.title === n);
        return t ? t.id : null;
      }).filter((x) => x);
    }
    if (c.padre) {
      datos.parentId = c.padre.startsWith("ref:") ? refs[c.padre.slice(4)] : c.padre;
    }
    const id = idDe(await PluginAPI.addTask(datos));
    if (c.ref) {
      refs[c.ref] = id;
    }
    return id;
  }
  if (c.op === "moverTiempo") {
    // Move tracked time of one day from a task (e.g. "General") to other tasks (its siblings).
    // c = {desde, dia: "YYYY-MM-DD", hacia: [{taskId, ms}]}
    const tareas = await PluginAPI.getTasks();
    const origen = tareas.find((x) => x.id === c.desde);
    if (!origen) {
      throw new Error("no existe la tarea origen");
    }
    const disponible = (origen.timeSpentOnDay || {})[c.dia] || 0;
    let total = 0;
    for (const h of c.hacia) {
      const t = tareas.find((x) => x.id === h.taskId);
      let ms = Math.max(0, Math.round(h.ms || 0));
      if (total + ms > disponible) {
        ms = Math.max(0, disponible - total);
      }
      if (!t || ms === 0) {
        continue;
      }
      const dias = Object.assign({}, t.timeSpentOnDay || {});
      dias[c.dia] = (dias[c.dia] || 0) + ms;
      await PluginAPI.updateTask(t.id, { timeSpentOnDay: dias, timeSpent: (t.timeSpent || 0) + ms });
      total = total + ms;
    }
    const diasOrigen = Object.assign({}, origen.timeSpentOnDay || {});
    diasOrigen[c.dia] = Math.max(0, disponible - total);
    await PluginAPI.updateTask(origen.id, { timeSpentOnDay: diasOrigen,
      timeSpent: Math.max(0, (origen.timeSpent || 0) - total) });
    return Math.round(total / MS_MIN) + " min movidos";
  }
  if (c.op === "startFocus") {
    // Start SP's own focus timer on a task: modo "Pomodoro" (SP handles breaks and cycles)
    // or "Countdown" (one block of N minutes, used for "flow")
    PluginAPI.dispatchAction({ type: "[Task] SetCurrentTask", id: c.taskId });
    PluginAPI.dispatchAction({ type: "[FocusMode] Set Mode", mode: c.modo || "Pomodoro" });
    PluginAPI.dispatchAction({ type: "[FocusMode] Show Overlay" });
    PluginAPI.dispatchAction({ type: "[FocusMode] Start Session", duration: (c.minutos || 25) * MS_MIN });
    return "ok";
  }
  if (c.op === "stopFocus") {
    PluginAPI.dispatchAction({ type: "[FocusMode] Cancel Session" });
    PluginAPI.dispatchAction({ type: "[Task] SetCurrentTask", id: null });
    return "ok";
  }
  if (c.op === "startTask") {
    // Start tracking that task (same action the bundled auto-track plugin uses)
    PluginAPI.dispatchAction({ type: "[Task] SetCurrentTask", id: c.taskId });
    return "ok";
  }
  if (c.op === "updateTask") {
    await PluginAPI.updateTask(c.taskId, c.cambios || {});
    return "ok";
  }
  throw new Error("op desconocida: " + c.op);
}

let ocupado = false;
async function revisarComandos() {
  if (ocupado) {
    return;
  }
  ocupado = true;
  try {
    const r = await PluginAPI.executeNodeScript({ script: LEER_COMANDOS, timeout: 5000 });
    if (r && r.success && typeof r.result === "string") {
      const comandos = JSON.parse(r.result);
      const resultados = [];
      const refs = {};
      for (const c of comandos) {
        try {
          resultados.push({ op: c.op, title: c.title, ok: true, resultado: await correrComando(c, refs) });
        } catch (e) {
          resultados.push({ op: c.op, title: c.title, ok: false, error: String(e && e.message ? e.message : e) });
        }
      }
      await guardar("sp_resultados.json", { ts: Date.now(), resultados: resultados });
      const bien = resultados.filter((x) => x.ok).length;
      PluginAPI.showSnack({ msg: "Claude: " + bien + "/" + resultados.length + " cambios aplicados", type: "SUCCESS" });
    }
  } catch (e) {
    console.warn("[vigilante-bridge] comandos:", e);
  }
  ocupado = false;
}

const intervalo = setInterval(revisarComandos, 5000);

// When the plugin is replaced/disabled, stop polling: otherwise the old version keeps
// reading the command file next to the new one
if (PluginAPI.onUnload) {
  PluginAPI.onUnload(() => {
    clearInterval(intervalo);
  });
}

if (PluginAPI.onReady) {
  PluginAPI.onReady(() => {
    escribir("inicio");
  });
}
