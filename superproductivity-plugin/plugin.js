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

// Focus-mode actions -> watcher state (English values: the Python side upgrades the old Spanish ones)
const PLUGIN_VERSION = "0.8.0";  // written to the state file: its absence means the old (Spanish) plugin
const ACTIONS = {
  "[FocusMode] Start Session": "session",
  "[FocusMode] Resume Session": "session",
  "[FocusMode] Complete Break": "session",
  "[FocusMode] Skip Break": "session",
  "[Pomodoro] Start Pomodoro": "session",
  "[FocusMode] Pause Session": "pause",
  "[FocusMode] Start Break": "break",
  "[FocusMode] Complete Session": "break",
  "[FocusMode] Cancel Session": "idle",
  "[FocusMode] End Flowtime Session": "idle",
};

const state = {
  focus: "idle",
  focusSince: Date.now(),
  durationMin: null,  // length of the focus block (min), if SP tells us
  breakMin: null,     // length of the current break (min), if SP tells us
  taskId: null,         // task being tracked right now (null = timer paused)
  lastTaskId: null,  // last tracked task (to keep its info while paused)
  trackingSince: Date.now(),
  completedSessions: 0,  // focus sessions SP completed since SP started (pomodoros / countdowns)
  focusMode: null,        // "Pomodoro" | "Countdown" | "Flowtime" (last one set)
  event: "start",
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
    title: parent ? parent.title + " > " + t.title : t.title,
    notes: ((parent && parent.notes ? parent.notes + "\n" : "") + (t.notes || "")).slice(0, 1500),
    project: project,
    tags: tagTitles,
    subtasks: subtasks,
    estimate_min: Math.round((t.timeEstimate || 0) / MS_MIN),
    spent_min: Math.round((t.timeSpent || 0) / MS_MIN),
    done: !!t.isDone,
  };
}

async function writeState(eventName) {
  state.event = eventName;
  const output = {
    plugin_version: PLUGIN_VERSION,
    ts: Date.now(),
    event: eventName,
    focus: state.focus,
    focus_since: state.focusSince,
    duration_min: state.durationMin,
    break_min: state.breakMin,
    tracking: state.taskId !== null,
    completed_sessions: state.completedSessions,
    focus_mode: state.focusMode,
    tracking_since: state.trackingSince,
    task: await taskData(state.taskId || state.lastTaskId),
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
    await writeState(next === null ? "task_paused" : "task");
  }
});

PluginAPI.registerHook("taskComplete", async () => {
  await writeState("task_completed");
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
    if (next === "break") {
      state.breakMin = Math.round(dur / MS_MIN);
    } else if (next === "session") {
      state.durationMin = Math.round(dur / MS_MIN);
    }
  }
  if (next === "session") {
    state.breakMin = null;
  }
  await writeState(type);
});

// ---------------------------------------------------------------------------
// Command channel: Claude (or any local script) writes
//   ~/.local/state/vigilante/sp_commands.json  = [ {op, ...}, ... ]
// and the plugin runs them with the official API every 5 s. Results go to
// sp_results.json and "export" writes sp_export.json.
// Ops: addTag {title, color?} | addProject {title} |
//      addTask {title, notes?, project?, tags?[], estimate_min?, dueDay?, parent?} |
//      updateTask {taskId, changes{}} | startTask {taskId} | export |
//      startFocus {taskId, mode: "Pomodoro"|"Countdown", minutes} | stopFocus |
//      moveTime {from_task, day, to: [{taskId, ms}]}
// "parent" can be a real task id or "ref:<ref>" of an addTask in the same batch.
// ---------------------------------------------------------------------------
const READ_COMMANDS = `
const fs = require('fs');
const path = require('path');
const os = require('os');
const filePath = path.join(os.homedir(), '.local', 'state', 'vigilante', 'sp_commands.json');
if (!fs.existsSync(filePath)) {
  return null;
}
const text = fs.readFileSync(filePath, 'utf8');
fs.renameSync(filePath, filePath + '.processed');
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
    projects: projects.map((p) => ({ id: p.id, title: p.title })),
    tags: tags.map((t) => ({ id: t.id, title: t.title })),
    tasks: tasks.map((t) => ({
      id: t.id, title: t.title, done: !!t.isDone, project: projectName[t.projectId] || "",
      tags: (t.tagIds || []).map((x) => tagName[x] || x), parent: t.parentId || null,
      notes: (t.notes || "").slice(0, 500), estimate_min: Math.round((t.timeEstimate || 0) / MS_MIN),
      spent_min: Math.round((t.timeSpent || 0) / MS_MIN), dueDay: t.dueDay || null,
      time_per_day_min: Object.fromEntries(Object.entries(t.timeSpentOnDay || {})
        .map(([d, ms]) => [d, Math.round(ms / MS_MIN)])),
    })),
  });
}

async function runCommand(c, refs) {
  if (c.op === "export") {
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
    if (c.estimate_min) {
      data.timeEstimate = c.estimate_min * MS_MIN;
    }
    if (c.dueDay) {
      data.dueDay = c.dueDay;
    }
    if (c.project) {
      const p = (await PluginAPI.getAllProjects()).find((x) => x.title === c.project);
      if (p) {
        data.projectId = p.id;
      }
    }
    if (c.tags && c.tags.length) {
      const tags = await PluginAPI.getAllTags();
      data.tagIds = c.tags.map((n) => {
        const t = tags.find((x) => x.title === n);
        return t ? t.id : null;
      }).filter((x) => x);
    }
    if (c.parent) {
      data.parentId = c.parent.startsWith("ref:") ? refs[c.parent.slice(4)] : c.parent;
    }
    const id = idOf(await PluginAPI.addTask(data));
    if (c.ref) {
      refs[c.ref] = id;
    }
    return id;
  }
  if (c.op === "moveTime") {
    // Move tracked time of one day from a task (e.g. "General") to other tasks (its siblings).
    // c = {from_task, day: "YYYY-MM-DD", to: [{taskId, ms}]}
    const tasks = await PluginAPI.getTasks();
    const source = tasks.find((x) => x.id === c.from_task);
    if (!source) {
      throw new Error("no existe la tarea origen");
    }
    const available = (source.timeSpentOnDay || {})[c.day] || 0;
    let total = 0;
    for (const h of c.to) {
      const t = tasks.find((x) => x.id === h.taskId);
      let ms = Math.max(0, Math.round(h.ms || 0));
      if (total + ms > available) {
        ms = Math.max(0, available - total);
      }
      if (!t || ms === 0) {
        continue;
      }
      const days = Object.assign({}, t.timeSpentOnDay || {});
      days[c.day] = (days[c.day] || 0) + ms;
      await PluginAPI.updateTask(t.id, { timeSpentOnDay: days, timeSpent: (t.timeSpent || 0) + ms });
      total = total + ms;
    }
    const sourceDays = Object.assign({}, source.timeSpentOnDay || {});
    sourceDays[c.day] = Math.max(0, available - total);
    await PluginAPI.updateTask(source.id, { timeSpentOnDay: sourceDays,
      timeSpent: Math.max(0, (source.timeSpent || 0) - total) });
    return Math.round(total / MS_MIN) + " min movidos";
  }
  if (c.op === "startFocus") {
    // Start SP's own focus timer on a task: mode "Pomodoro" (SP handles breaks and cycles)
    // or "Countdown" (one block of N minutes, used for "flow")
    PluginAPI.dispatchAction({ type: "[Task] SetCurrentTask", id: c.taskId });
    PluginAPI.dispatchAction({ type: "[FocusMode] Set Mode", mode: c.mode || "Pomodoro" });
    PluginAPI.dispatchAction({ type: "[FocusMode] Show Overlay" });
    PluginAPI.dispatchAction({ type: "[FocusMode] Start Session", duration: (c.minutes || 25) * MS_MIN });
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
    await PluginAPI.updateTask(c.taskId, c.changes || {});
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
          results.push({ op: c.op, title: c.title, ok: true, result: await runCommand(c, refs) });
        } catch (e) {
          results.push({ op: c.op, title: c.title, ok: false, error: String(e && e.message ? e.message : e) });
        }
      }
      await saveFile("sp_results.json", { ts: Date.now(), results: results });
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
    writeState("start");
  });
}
