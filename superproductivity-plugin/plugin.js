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

// Focus-mode actions -> watcher state (values are persisted: they stay as the Python side expects)
const ACTIONS = {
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

const state = {
  focus: "inactivo",
  focusSince: Date.now(),
  durationMin: null,  // length of the focus block (min), if SP tells us
  breakMin: null,     // length of the current break (min), if SP tells us
  taskId: null,         // task being tracked right now (null = timer paused)
  lastTaskId: null,  // last tracked task (to keep its info while paused)
  trackingSince: Date.now(),
  completedSessions: 0,  // focus sessions SP completed since SP started (pomodoros / countdowns)
  focusMode: null,        // "Pomodoro" | "Countdown" | "Flowtime" (last one set)
  event: "inicio",
};

const MS_MIN = 60000;

async function taskData(id) {
  if (!id) {
    return null;
  }
  const tasks = await PluginAPI.getTasks();
  const t = tasks.find((x) => x.id === id);
  if (!t) {
    return null;
  }
  // Subtasks have no tags in SP: they inherit the parent's tags and project
  const parent = t.parentId ? tasks.find((x) => x.id === t.parentId) : null;
  let tagIds = (t.tagIds || []).slice();
  if (parent) {
    tagIds = tagIds.concat(parent.tagIds || []);
  }
  let project = "";
  try {
    const projects = await PluginAPI.getAllProjects();
    const p = projects.find((x) => x.id === (t.projectId || (parent && parent.projectId)));
    if (p) {
      project = p.title;
    }
  } catch (e) {
    // no permission or no projects: leave it empty
  }
  let tagTitles = [];
  try {
    const tags = await PluginAPI.getAllTags();
    tagTitles = tags.filter((x) => tagIds.includes(x.id)).map((x) => x.title);
  } catch (e) {
    // same
  }
  const subtasks = tasks
    .filter((x) => (t.subTaskIds || []).includes(x.id))
    .map((x) => (x.isDone ? "[x] " : "[ ] ") + x.title);
  return {
    id: t.id,
    titulo: parent ? parent.title + " > " + t.title : t.title,
    notas: ((parent && parent.notes ? parent.notes + "\n" : "") + (t.notes || "")).slice(0, 1500),
    proyecto: project,
    etiquetas: tagTitles,
    subtareas: subtasks,
    estimado_min: Math.round((t.timeEstimate || 0) / MS_MIN),
    gastado_min: Math.round((t.timeSpent || 0) / MS_MIN),
    hecha: !!t.isDone,
  };
}

async function writeState(eventName) {
  state.event = eventName;
  const output = {
    ts: Date.now(),
    evento: eventName,
    foco: state.focus,
    foco_desde: state.focusSince,
    duracion_min: state.durationMin,
    descanso_min: state.breakMin,
    trackeando: state.taskId !== null,
    sesiones_completas: state.completedSessions,
    modo_foco: state.focusMode,
    trackeando_desde: state.trackingSince,
    tarea: await taskData(state.taskId || state.lastTaskId),
  };
  const r = await PluginAPI.executeNodeScript({ script: SCRIPT, args: [JSON.stringify(output)], timeout: 5000 });
  if (!r || !r.success) {
    console.warn("[vigilante-bridge] could not write the state", r && r.error);
  }
}

PluginAPI.registerHook("currentTaskChange", async (e) => {
  const next = e && e.current ? e.current.id : null;
  if (next !== state.taskId) {
    state.taskId = next;
    state.trackingSince = Date.now();
    if (next !== null) {
      state.lastTaskId = next;
    }
    await writeState(next === null ? "tarea_pausada" : "tarea");
  }
});

PluginAPI.registerHook("taskComplete", async () => {
  await writeState("tarea_completada");
});

PluginAPI.registerHook("action", async (a) => {
  // The hook may give the action itself or wrap it: accept both shapes
  let action = a;
  if (a && a.action && a.action.type) {
    action = a.action;
  }
  const type = action && action.type;
  if (type === "[FocusMode] Complete Session" || type === "[FocusMode] End Flowtime Session") {
    state.completedSessions = state.completedSessions + 1;
  }
  if (type === "[FocusMode] Set Mode" && action.mode) {
    state.focusMode = action.mode;
  }
  const next = ACTIONS[type];
  if (next === undefined) {
    return;
  }
  if (next !== state.focus) {
    state.focus = next;
    state.focusSince = Date.now();
  }
  // Session or break length, if the action carries it (ms)
  const dur = action.duration || (action.payload && action.payload.duration);
  if (typeof dur === "number" && dur > 0) {
    if (next === "descanso") {
      state.breakMin = Math.round(dur / MS_MIN);
    } else if (next === "sesion") {
      state.durationMin = Math.round(dur / MS_MIN);
    }
  }
  if (next === "sesion") {
    state.breakMin = null;
  }
  await writeState(type);
});

// ---------------------------------------------------------------------------
// Command channel: Claude (or any local script) writes
//   ~/.local/state/vigilante/sp_comandos.json  = [ {op, ...}, ... ]
// and the plugin runs them with the official API every 5 s. Results go to
// sp_resultados.json and "exportar" writes sp_export.json.
// Ops (wire names stay Spanish: they are the file format): addTag {title, color?} | addProject {title} |
//      addTask {title, notes?, proyecto?, etiquetas?[], estimado_min?, dueDay?, padre?} |
//      updateTask {taskId, cambios{}} | startTask {taskId} | exportar |
//      startFocus {taskId, modo: "Pomodoro"|"Countdown", minutos} | stopFocus |
//      moverTiempo {desde, dia, hacia: [{taskId, ms}]}
// "padre" (parent) can be a real task id or "ref:<ref>" of an addTask in the same batch.
// ---------------------------------------------------------------------------
const READ_COMMANDS = `
const fs = require('fs');
const path = require('path');
const os = require('os');
const filePath = path.join(os.homedir(), '.local', 'state', 'vigilante', 'sp_comandos.json');
if (!fs.existsSync(filePath)) {
  return null;
}
const text = fs.readFileSync(filePath, 'utf8');
fs.renameSync(filePath, filePath + '.procesado');
return text;
`;

const WRITE_FILE = `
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

async function saveFile(name, data) {
  await PluginAPI.executeNodeScript({ script: WRITE_FILE, args: [name, JSON.stringify(data, null, 1)], timeout: 5000 });
}

function idOf(r) {
  // Some API calls return the id, others the whole object
  if (typeof r === "string") {
    return r;
  }
  if (r && r.id) {
    return r.id;
  }
  return null;
}

async function exportAll() {
  const tasks = await PluginAPI.getTasks();
  const projects = await PluginAPI.getAllProjects();
  const tags = await PluginAPI.getAllTags();
  const projectName = {};
  projects.forEach((p) => { projectName[p.id] = p.title; });
  const tagName = {};
  tags.forEach((t) => { tagName[t.id] = t.title; });
  await saveFile("sp_export.json", {
    ts: Date.now(),
    proyectos: projects.map((p) => ({ id: p.id, titulo: p.title })),
    etiquetas: tags.map((t) => ({ id: t.id, titulo: t.title })),
    tareas: tasks.map((t) => ({
      id: t.id, titulo: t.title, hecha: !!t.isDone, proyecto: projectName[t.projectId] || "",
      etiquetas: (t.tagIds || []).map((x) => tagName[x] || x), padre: t.parentId || null,
      notas: (t.notes || "").slice(0, 500), estimado_min: Math.round((t.timeEstimate || 0) / MS_MIN),
      gastado_min: Math.round((t.timeSpent || 0) / MS_MIN), dueDay: t.dueDay || null,
      tiempo_por_dia_min: Object.fromEntries(Object.entries(t.timeSpentOnDay || {})
        .map(([d, ms]) => [d, Math.round(ms / MS_MIN)])),
    })),
  });
}

async function runCommand(c, refs) {
  if (c.op === "exportar") {
    await exportAll();
    return "ok";
  }
  if (c.op === "addTag") {
    const existing = (await PluginAPI.getAllTags()).find((t) => t.title === c.title);
    if (existing) {
      return existing.id;
    }
    return idOf(await PluginAPI.addTag({ title: c.title, color: c.color || "#4da3ff" }));
  }
  if (c.op === "addProject") {
    const existing = (await PluginAPI.getAllProjects()).find((p) => p.title === c.title);
    if (existing) {
      return existing.id;
    }
    return idOf(await PluginAPI.addProject({ title: c.title }));
  }
  if (c.op === "addTask") {
    const data = { title: c.title };
    if (c.notes) {
      data.notes = c.notes;
    }
    if (c.estimado_min) {
      data.timeEstimate = c.estimado_min * MS_MIN;
    }
    if (c.dueDay) {
      data.dueDay = c.dueDay;
    }
    if (c.proyecto) {
      const p = (await PluginAPI.getAllProjects()).find((x) => x.title === c.proyecto);
      if (p) {
        data.projectId = p.id;
      }
    }
    if (c.etiquetas && c.etiquetas.length) {
      const tags = await PluginAPI.getAllTags();
      data.tagIds = c.etiquetas.map((n) => {
        const t = tags.find((x) => x.title === n);
        return t ? t.id : null;
      }).filter((x) => x);
    }
    if (c.padre) {
      data.parentId = c.padre.startsWith("ref:") ? refs[c.padre.slice(4)] : c.padre;
    }
    const id = idOf(await PluginAPI.addTask(data));
    if (c.ref) {
      refs[c.ref] = id;
    }
    return id;
  }
  if (c.op === "moverTiempo") {
    // Move tracked time of one day from a task (e.g. "General") to other tasks (its siblings).
    // c = {desde, dia: "YYYY-MM-DD", hacia: [{taskId, ms}]}
    const tasks = await PluginAPI.getTasks();
    const source = tasks.find((x) => x.id === c.desde);
    if (!source) {
      throw new Error("no existe la tarea origen");
    }
    const available = (source.timeSpentOnDay || {})[c.dia] || 0;
    let total = 0;
    for (const h of c.hacia) {
      const t = tasks.find((x) => x.id === h.taskId);
      let ms = Math.max(0, Math.round(h.ms || 0));
      if (total + ms > available) {
        ms = Math.max(0, available - total);
      }
      if (!t || ms === 0) {
        continue;
      }
      const days = Object.assign({}, t.timeSpentOnDay || {});
      days[c.dia] = (days[c.dia] || 0) + ms;
      await PluginAPI.updateTask(t.id, { timeSpentOnDay: days, timeSpent: (t.timeSpent || 0) + ms });
      total = total + ms;
    }
    const sourceDays = Object.assign({}, source.timeSpentOnDay || {});
    sourceDays[c.dia] = Math.max(0, available - total);
    await PluginAPI.updateTask(source.id, { timeSpentOnDay: sourceDays,
      timeSpent: Math.max(0, (source.timeSpent || 0) - total) });
    return Math.round(total / MS_MIN) + " min movidos";
  }
  if (c.op === "startFocus") {
    // Start SP's own focus timer on a task: mode ("modo") "Pomodoro" (SP handles breaks and cycles)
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

let busy = false;
async function checkCommands() {
  if (busy) {
    return;
  }
  busy = true;
  try {
    const r = await PluginAPI.executeNodeScript({ script: READ_COMMANDS, timeout: 5000 });
    if (r && r.success && typeof r.result === "string") {
      const commands = JSON.parse(r.result);
      const results = [];
      const refs = {};
      for (const c of commands) {
        try {
          results.push({ op: c.op, title: c.title, ok: true, resultado: await runCommand(c, refs) });
        } catch (e) {
          results.push({ op: c.op, title: c.title, ok: false, error: String(e && e.message ? e.message : e) });
        }
      }
      await saveFile("sp_resultados.json", { ts: Date.now(), resultados: results });
      const okCount = results.filter((x) => x.ok).length;
      PluginAPI.showSnack({ msg: "Claude: " + okCount + "/" + results.length + " ✔", type: "SUCCESS" });
    }
  } catch (e) {
    console.warn("[vigilante-bridge] commands:", e);
  }
  busy = false;
}

const interval = setInterval(checkCommands, 5000);

// When the plugin is replaced/disabled, stop polling: otherwise the old version keeps
// reading the command file next to the new one
if (PluginAPI.onUnload) {
  PluginAPI.onUnload(() => {
    clearInterval(interval);
  });
}

if (PluginAPI.onReady) {
  PluginAPI.onReady(() => {
    writeState("inicio");
  });
}
