/* Tasks of several steps, and everything that waits for a yes. backend/supervisor.py works through them, one request for each step. */
"use strict";

(() => {
  const TAB = "tab-tasks";
  const address = (rest = "") => `/api/v1/tasks/${here()}${rest}`;
  const STATUS = {
    ASKING: ["Needs an answer from you", "WARNING"], QUEUED: ["Going on", "plain"], RUNNING: ["Working", "plain"], NEEDS_YES: ["Needs a yes", "WARNING"],
    DONE: ["Done", "AVAILABLE"], FAILED: ["Stopped", "CRITICAL"], CANCELLED: ["Cancelled", "plain"],
  };
  const MARK = { DONE: ["✓", "done"], RUNNING: ["…", "working"], FAILED: ["✕", "stopped"], DECLINED: ["–", "not wanted"], OPEN: ["○", "later"] };
  const EXAMPLES = ["Generate next month's exam timetable", "Optimize classroom utilization next week", "Allocate rooms for 200 students tomorrow from 10 am to 12 pm", "Create a new academic building with five floors and 6 classrooms on each floor", "Generate an institutional performance report"];
  const LEVELS = { READ: "looks something up", DRAFT: "makes a draft", CHECK: "checks", CHANGE: "changes the campus" };
  let tasks = [];
  const working = new Set();

  const steps = (t) => `<ol class="steps">${t.steps.map((s) => {
    const [sign, name] = MARK[s.status] || MARK.OPEN;
    return `<li class="${s.status === "OPEN" ? "is-later" : ""}"><span class="mark" aria-hidden="true">${sign}</span><div><span class="sr-only">${name}: </span><strong>${esc(s.title)}</strong> <span class="muted small">${esc(s.role)}, ${LEVELS[s.kind]}</span>
      ${s.text ? `<div>${esc(s.text)}</div>` : ""}${s.notes?.length ? `<ul>${s.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}</div>
      <span class="muted small">${s.seconds ? `${s.seconds} s` : ""}${s.tries > 1 ? `, ${s.tries} tries` : ""}</span></li>`;
  }).join("")}</ol>`;
  const act = (t, action, text, kind = "") => `<button type="button" class="btn ${kind}" data-act="${action}" data-id="${esc(t.task_id)}">${text}</button>`;
  const change = (t) => t.steps.find((s) => s.kind === "CHANGE");
  const report = (r) => `<div class="card"><h4>${esc(r.title)}</h4><p class="muted">${r.made_at ? esc(when(r.made_at)) : ""}</p>${r.sections.map((s) => `<h4>${esc(s.title)}</h4><div class="table-wrap"><table class="table"><tbody>${s.rows.map(([a, b]) => `<tr><th scope="row">${esc(a)}</th><td>${esc(b)}</td></tr>`).join("")}</tbody></table></div>`).join("")}
    ${r.remarks.map((x) => `<p>${esc(x)}</p>`).join("")}<p class="muted">Every number is counted from the data of OmniSpace. No language model has written any of it.</p></div>`;

  function card(t) {
    const [status, look] = t.status === "QUEUED" && t.in_line ? ["Waiting in line: other tasks are working", "plain"] : STATUS[t.status];
    const open = ["ASKING", "QUEUED", "RUNNING", "NEEDS_YES"].includes(t.status);
    const missing = t.status !== "ASKING" ? "" : `<form class="form-grid task-answer" data-id="${esc(t.task_id)}">${t.asks.map((a) => `<label class="${a.type === "text" ? "full" : ""}">${esc(a.title)} <input name="${esc(a.name)}" type="${a.type}" required />${a.missing ? "" : ' <span class="muted small">This was not understood or is not possible.</span>'}</label>`).join("")}
      <div class="full"><button type="submit" class="btn primary">Go on</button></div></form>`;
    const wait = t.status !== "NEEDS_YES" ? "" : `<div class="notice"><p><strong>${esc(change(t).title)}?</strong> So far there are only drafts.${t.mine ? "" : ` Asked by ${esc(t.made_by)}.`}</p>
      <div class="inline-actions">${act(t, "taskYes", "Yes, do it", "primary")}${act(t, "taskNo", "No, only keep the draft")}</div></div>`;
    return `<section class="card" data-task="${esc(t.task_id)}"><div class="card-head"><h3>${esc(t.title)}</h3><span class="badge ${look}">${status}</span></div>
      ${t.text ? `<p>“${esc(t.text)}”</p>` : ""}${t.why ? `<p>${esc(t.why)}</p>` : ""}${missing}${t.steps.length ? steps(t) : ""}${wait}${t.report ? report(t.report) : ""}
      <div class="inline-actions">${t.page && t.steps.some((s) => s.kind !== "CHANGE" && s.status === "DONE") && may(t.page) ? `<button type="button" class="btn small" data-act="taskPage" data-page="${esc(t.page)}">Look at it on its page</button>` : ""}
        ${t.report ? act(t, "taskPrint", "Print or save as PDF", "small") : ""}${open && t.status !== "ASKING" && t.mine && !working.has(t.task_id) && t.status !== "NEEDS_YES" ? act(t, "taskGo", "Go on", "small") : ""}
        ${open ? act(t, "taskCancel", "Cancel", "small") : t.mine ? act(t, "taskDelete", "Remove from the list", "small") : ""}
        <span class="muted small">${esc(when(t.made_at))}${t.read_by !== "rules" ? `, understood by ${esc(t.read_by)}` : ""}${t.used.model_calls ? `, ${plural(t.used.model_calls, "call")} to a language model` : ""}</span></div></section>`;
  }
  function show(t) {
    const n = tasks.findIndex((x) => x.task_id === t.task_id);
    if (n < 0) tasks.unshift(t);
    else tasks[n] = t;
    drawList();
  }
  const answers = () => [...$("taskList").querySelectorAll(".task-answer")];
  function drawList() {
    // Another task may be finished while somebody is still writing an answer: what is written stays, and so does the cursor.
    const written = new Map(answers().map((f) => [f.dataset.id, Object.fromEntries(new FormData(f))]));
    const at = document.activeElement?.closest?.(".task-answer") ? [document.activeElement.form.dataset.id, document.activeElement.name] : null;
    fill("taskList", tasks.map(card).join("") || '<p class="muted">No tasks yet.</p>');
    for (const f of answers()) {
      for (const [name, value] of Object.entries(written.get(f.dataset.id) || {})) if (f.elements[name] && value) f.elements[name].value = value;
      if (at?.[0] === f.dataset.id && at[1]) f.elements[at[1]]?.focus();
    }
  }

  async function draw() {
    const found = await api(address());
    tasks = found.tasks;
    drawList();
    $("taskWaitingCard").classList.toggle("hidden", !found.waiting.length);
    fill("taskWaiting", found.waiting.map((w) => `<li><span>${esc(w.title)}${w.since ? ` <span class="muted small">${esc(when(w.since))}</span>` : ""}</span><button type="button" class="btn small" data-act="taskPage" data-page="${esc(w.page)}">Look at it</button></li>`).join(""));
    fill("taskExamples", EXAMPLES.map((e) => `<button type="button" class="pill" data-act="taskExample" data-text="${esc(e)}">${esc(e)}</button>`).join(""));
    for (const t of tasks) if (t.mine && ["QUEUED", "RUNNING"].includes(t.status)) work(t.task_id);
  }

  /** Works through the steps: take one, do it, and so on until it is done or somebody has to say something. */
  async function work(id) {
    if (working.has(id)) return;
    working.add(id);
    const at = here();
    let lost = 0;
    try {
      for (;;) {
        if (here() !== at) return;
        try {
          let t = await send("POST", address(`/${encodeURIComponent(id)}/step`), {});
          show(t);
          if (t.token) {
            t = await send("POST", address(`/${encodeURIComponent(id)}/step`), { token: t.token });
            show(t);
          } else if (["QUEUED", "RUNNING"].includes(t.status)) await new Promise((r) => setTimeout(r, 4000)); // others are working, or another window does it
          lost = 0;
          if (!["QUEUED", "RUNNING"].includes(t.status)) break;
        } catch (err) {
          lost += 1;
          if (lost > 3) throw err; // the button "Go on" stays
          await new Promise((r) => setTimeout(r, 2000 * lost));
        }
      }
    } finally {
      working.delete(id);
      if (here() === at) drawList();
    }
  }
  let asked = null; // what was sent without an answer yet. The same text again keeps its key, so a lost answer makes no second task
  const start = async (text) => {
    const to = address();
    if (asked?.text !== text || asked.to !== to) asked = { text, to, key: crypto.randomUUID() };
    const t = await send("POST", to, { text, key: asked.key });
    asked = null;
    show(t);
    if (t.status === "QUEUED") work(t.task_id).catch((err) => toast(err.message, true));
  };
  const one = (id, what) => send("POST", address(`/${encodeURIComponent(id)}/${what}`), {});

  onSubmit("taskForm", async (f, form) => { await start(f.text); form.reset(); });
  $("taskList").addEventListener("submit", (e) => {
    e.preventDefault();
    const form = e.target.closest(".task-answer");
    if (!form) return;
    busy(form.querySelector("[type=submit]"), async () => {
      try {
        const t = await send("POST", address(`/${encodeURIComponent(form.dataset.id)}/answer`), { args: Object.fromEntries(new FormData(form)) });
        show(t);
        if (t.status === "QUEUED") work(t.task_id).catch((err) => toast(err.message, true));
      } catch (err) { say(form, err.message, true); }
    });
  });
  actions.startTask = async ({ text }) => { await openSection(TAB); await start(text); };
  actions.taskExample = ({ text }) => { $("taskForm").elements.text.value = text; $("taskForm").elements.text.focus(); };
  actions.taskPage = ({ page }) => openSection(page);
  actions.taskGo = ({ id }) => { work(id).catch((err) => toast(err.message, true)); };
  actions.taskYes = async ({ id }) => {
    const t = tasks.find((x) => x.task_id === id);
    if (!(await ask(`${change(t).title}?`, t.steps.filter((s) => s.kind === "CHECK").map((s) => s.text).join(" "), "Yes, do it"))) return "";
    show(await one(id, "yes"));
    refreshState();
    return "Done.";
  };
  actions.taskNo = async ({ id }) => { show(await one(id, "no")); };
  actions.taskCancel = async ({ id }) => { show(await one(id, "cancel")); };
  actions.taskDelete = async ({ id }) => { await api(address(`/${encodeURIComponent(id)}`), { method: "DELETE" }); tasks = tasks.filter((t) => t.task_id !== id); drawList(); };
  actions.taskPrint = ({ id }) => printSheet(report(tasks.find((t) => t.task_id === id).report));
  sections[TAB] = draw;
  document.addEventListener("institution-changed", () => { tasks = []; drawList(); });
})();
