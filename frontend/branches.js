/*
 * Branches: all places of the organisation on one map and in one list, each with its own time. Opening one shows its rooms, classes and
 * people; everything else on the page is then about that branch. The rules are in backend/branches.py. The outlines of the countries and
 * their time zones come from world.json, from our own server, so nobody outside learns who looks at which place.
 */
(() => {
  const TAB = "tab-branches";
  const url = (rest = "") => `/api/v1/branches/${here()}${rest}`;
  const WEEK = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  let found = null; // the last answer
  let world = null;
  let near = null; // the branches of the dot that was pressed

  // ---- times: each branch by its own clock ---------------------------------
  const inZone = (zone, options) => new Intl.DateTimeFormat("en-GB", { timeZone: zone, ...options }).format(new Date());
  const clockThere = (b) => inZone(b.timezone, { hour: "2-digit", minute: "2-digit" });
  const hourThere = (b) => Number(clockThere(b).slice(0, 2));
  const isDay = (b) => hourThere(b) >= 7 && hourThere(b) < 19;
  function timeThere(b) {
    const mine = found.branches.find((x) => x.tenant_id === state.tenantId);
    const apart = mine && b !== mine ? b.utc_offset - mine.utc_offset : 0;
    const hours = `${Math.floor(Math.abs(apart) / 60)}${Math.abs(apart) % 60 ? `:${String(Math.abs(apart) % 60).padStart(2, "0")}` : ""}`;
    return `${inZone(b.timezone, { weekday: "long" })}, <strong>${clockThere(b)}</strong>${apart ? ` <span class="muted">(${hours} h ${apart > 0 ? "ahead of" : "behind"} ${esc(mine.name)})</span>` : ""}`;
  }

  async function load() {
    world ||= await fetch("/static/world.json", { cache: "force-cache" }).then((res) => (res.ok ? res.json() : Promise.reject(new Error("The map could not be loaded."))));
    const asked = state.tenantId;
    const answer = await api(url());
    if (asked !== state.tenantId) return false;
    found = answer;
    return true;
  }

  async function draw() {
    if (!(await load())) return;
    const open = found.branches.filter((b) => !b.closed);
    const countries = [...new Set(open.map((b) => b.country_name).filter(Boolean))].sort();
    $("branchesCount").textContent = open.length > 1 ? `${plural(open.length, "branch", "branches")} in ${plural(countries.length, "country", "countries")}` : "";
    $("btnAddBranch").classList.toggle("hidden", !found.may_add);
    $("btnMoveBuilding").classList.toggle("hidden", !(found.may_manage && open.length > 1 && state.data.buildings.length));
    fillSelect("branchCountry", [["", "All countries"], ...countries.map((c) => [c, c])]);
    $("branchFilters").classList.toggle("hidden", open.length < 6);
    const main = found.branches[0];
    fill("branchesFirst", open.length > 1 || !found.may_manage ? "" : `<div class="notice"><h3>${main.country ? "Add your first branch" : "First say where you are"}</h3>
      <p>${main.country ? `${esc(main.name)} is in ${esc(main.country_name)}. Every branch you add gets its own buildings, departments, people and local time. People change between them here.`
    : "A branch is a campus in another place, also in another country. So that times are right everywhere, OmniSpace needs the country and time zone of your main campus."}</p>
      <button type="button" class="btn primary" data-act="${main.country ? "addBranch" : "editBranch"}" data-id="${esc(main.tenant_id)}">${main.country ? "Add a branch" : "Enter country and time zone"}</button></div>`);
    $("branchMapCard").classList.toggle("hidden", open.length < 2);
    drawMap();
    drawList();
  }

  // ---- the map ----------------------------------------------------------------
  function drawMap() {
    const map = $("branchMap");
    if (!found || !map.clientWidth) return;
    const unit = 3600 / map.clientWidth; // one pixel on the screen, in tenths of a degree
    const dots = [];
    for (const b of found.branches.filter((x) => !x.closed && x.on_map)) {
      const [x, y] = [b.on_map[1] * 10, Math.max(-830, Math.min(570, -b.on_map[0] * 10))];
      const dot = dots.find((d) => Math.hypot(d.x - x, d.y - y) < 24 * unit);
      if (dot) dot.those.push(b);
      else dots.push({ x, y, those: [b] });
    }
    const drawnDots = dots.map(({ x, y, those }) => {
      const isHere = those.some((b) => b.tenant_id === state.tenantId);
      const names = those.length > 4 ? `${those.slice(0, 3).map((b) => b.name).join(", ")} and ${those.length - 3} more` : those.map((b) => b.name).join(", ");
      const r = (those.length > 1 ? 13 : 9) * unit;
      return `<g class="branch-dot ${isDay(those[0]) ? "is-day" : "is-night"} ${isHere ? "is-here" : ""}" role="button" tabindex="0" aria-label="${esc(names)}" data-ids="${esc(those.map((b) => b.tenant_id).join(" "))}">
        <title>${esc(names)}${those.length === 1 ? `, ${clockThere(those[0])}` : ""}</title><circle cx="${x}" cy="${y}" r="${20 * unit}" class="branch-touch" /><circle cx="${x}" cy="${y}" r="${r}" stroke-width="${2 * unit}" />
        ${those.length > 1 ? `<text x="${x}" y="${y}" font-size="${12 * unit}" text-anchor="middle" dominant-baseline="central">${those.length}</text>` : ""}</g>`;
    }).join("");
    fill(map, `<path class="land" d="${world.land}" />${drawnDots}`);
  }
  function pressDot(target) {
    const dot = target.closest?.(".branch-dot");
    if (!dot) return false;
    near = dot.dataset.ids.split(" ");
    drawList();
    $("branchList").scrollIntoView({ block: "nearest", behavior: "smooth" });
    return true;
  }
  $("branchMap").addEventListener("click", (e) => pressDot(e.target));
  $("branchMap").addEventListener("keydown", (e) => { if (["Enter", " "].includes(e.key) && pressDot(e.target)) e.preventDefault(); });
  let resizing = 0;
  window.addEventListener("resize", () => {
    clearTimeout(resizing);
    resizing = setTimeout(() => { if (state.section === TAB) drawMap(); }, 150);
  });

  // ---- the list -----------------------------------------------------------------
  const ROLE_THERE = { VISITOR: "You may look around" };
  function card(b) {
    const isHere = b.tenant_id === state.tenantId;
    const marks = [isHere && '<span class="badge AVAILABLE">You are here</span>', b.is_main && found.branches.length > 1 && '<span class="badge plain">Main branch</span>', b.closed && '<span class="badge MAINTENANCE_ACTIVE">Closed</span>'].filter(Boolean).join(" ");
    const inside = [plural(b.buildings, "building"), plural(b.rooms, "room"), ...(b.people === undefined ? [] : [plural(b.people, "person", "people")]), ...(b.computers ? [`${plural(b.computers, "computer")} of its own connected`] : [])];
    const more = b.departments.length > 4 ? ` and ${b.departments.length - 4} more` : "";
    const id = `data-id="${esc(b.tenant_id)}"`;
    const actionsHere = [
      !isHere && b.may_open && `<button type="button" class="btn small primary" data-act="openBranch" ${id}>Open</button>`,
      b.server && `<a class="btn small primary" href="${esc(safeUrl(b.server))}" target="_blank" rel="noopener">Open on its own server</a>`,
      (found.may_manage || (isHere && b.my_role === "CENTRAL_ADMIN")) && `<button type="button" class="btn small" data-act="editBranch" ${id}>Change</button>`,
      found.may_manage && !b.is_main && `<button type="button" class="btn small ${b.closed ? "" : "danger"}" data-act="closeBranch" ${id}>${b.closed ? "Open it again" : "Close"}</button>`,
    ].filter(Boolean).join("");
    return `<li class="branch-card ${isHere ? "is-here" : ""}"><h3>${esc(b.name)}</h3>${marks ? `<div>${marks}</div>` : ""}
      <div class="muted">${esc([b.address, b.city !== b.name && b.city, b.country_name].filter(Boolean).join(", ") || "Nobody has entered where it is")}</div>
      <div>${timeThere(b)}</div>${b.no_classes_today ? `<div class="muted">No classes today: ${esc(b.no_classes_today)}</div>` : ""}
      ${b.server ? "" : `<div>${esc(inside.join(" · "))}</div>`}${b.departments.length ? `<div class="muted">${esc(b.departments.slice(0, 4).join(", "))}${more}</div>` : ""}
      ${!b.may_open && !b.server && !isHere ? '<div class="muted">Not open to visitors from other branches</div>' : ROLE_THERE[b.my_role] && !isHere ? `<div class="muted">${ROLE_THERE[b.my_role]}</div>` : ""}
      ${actionsHere ? `<div class="inline-actions">${actionsHere}</div>` : ""}</li>`;
  }
  const SHOWN = 60; // cards at once; with more branches than that somebody looks for one by its name
  function drawList() {
    if (!found) return;
    const text = $("branchSearch").value.trim().toLowerCase();
    const country = $("branchCountry").value;
    const those = found.branches.filter((b) => (!near || near.includes(b.tenant_id)) && (!country || b.country_name === country)
      && (!text || [b.name, b.city, b.country_name, b.address, ...b.departments].join(" ").toLowerCase().includes(text)));
    $("branchesNear").classList.toggle("hidden", !near);
    fill("branchList", found.branches.length < 2 && !found.branches[0].country ? "" : those.slice(0, SHOWN).map(card).join("") || '<li class="muted">No branch fits. Try another word.</li>');
    $("branchesMore").textContent = those.length > SHOWN ? `${those.length - SHOWN} more. Search for a name or choose a country.` : "";
  }
  $("branchSearch").addEventListener("input", drawList);
  $("branchCountry").addEventListener("change", drawList);
  actions.allBranches = () => { near = null; drawList(); };

  // ---- opening one ------------------------------------------------------------------
  /** From here on the page is about that branch. The choice stays until this tab of the browser is closed. */
  async function openBranch(id, name = "", section = "tab-command") {
    const card = found?.branches.find((b) => b.tenant_id === id);
    near = null;
    await window.chooseInstitution(id);
    if (state.tenantId !== id || !state.data) return "";
    openSection(section);
    return `You are in ${card?.name || state.data.branch?.name || name} now. It is ${clock(new Date())} there.`;
  }
  window.openBranch = openBranch;
  actions.openBranch = ({ id, name }) => {
    document.querySelectorAll("dialog.window[open]").forEach((d) => d.close());
    return openBranch(id, name);
  };

  // ---- adding and changing --------------------------------------------------------------
  const countryOptions = (chosen) => [["", "Choose"], ...Object.entries(world.countries).map(([code, c]) => [code, c.name]).sort((a, b) => a[1].localeCompare(b[1]))]
    .map(([code, name]) => `<option value="${code}"${code === chosen ? " selected" : ""}>${esc(name)}</option>`).join("");
  function zoneOptions(country, chosen) {
    const zones = Object.keys(world.countries[country]?.zones || {});
    if (chosen && !zones.includes(chosen)) zones.unshift(chosen);
    return (zones.length === 1 ? "" : '<option value="">Choose</option>') + zones.map((z) => `<option value="${esc(z)}"${z === chosen ? " selected" : ""}>${esc(z.split("/").slice(1).join(", ").replace(/_/g, " ") || z)} (${inZone(z, { hour: "2-digit", minute: "2-digit" })} now)</option>`).join("");
  }
  function fields(b, isNew) {
    const off = b.rest_days || [6];
    return `<label>Name <input name="name" required maxlength="80" value="${esc(b.name || "")}" placeholder="For example: London" /></label><label>City <input name="city" maxlength="80" value="${esc(b.city || "")}" /></label>
      <label>Country <select name="country" required>${countryOptions(b.country)}</select></label><label>Time zone <select name="timezone" required>${zoneOptions(b.country, b.country ? b.timezone : "")}</select></label>
      <label class="full">Address <input name="address" maxlength="300" value="${esc(b.address || "")}" /></label>
      <fieldset class="full"><legend>Days of the week without classes</legend><div class="checks">${WEEK.map((d, n) => `<label class="check"><input type="checkbox" name="rest" value="${n}"${off.includes(n) ? " checked" : ""} /> ${d}</label>`).join("")}</div></fieldset>
      ${isNew ? `<label class="full">Email of its admin <input name="admin_email" type="email" maxlength="200" placeholder="Leave it empty to look after it yourself" /></label>
        <label class="check full"><input type="checkbox" name="same_departments" checked /> Begin with the same departments as the main branch</label>` : ""}
      ${b.is_main ? '<label class="check full"><input type="checkbox" name="lends_computers"' + (b.lends_computers === false ? "" : " checked") + " /> Our connected computers may do the heavy work of the other branches too</label>"
    : `<label class="check full"><input type="checkbox" name="visitors"${b.visitors === false ? "" : " checked"} /> People of the other branches may look around: rooms, timetable, directions, 3D</label>`}
      <details class="full"><summary>Position on the map${b.is_main ? "" : ", own server"}</summary><div class="form-grid">
        <label>Latitude <input name="latitude" inputmode="decimal" value="${esc(b.latitude ?? "")}" placeholder="51.51" /></label><label>Longitude <input name="longitude" inputmode="decimal" value="${esc(b.longitude ?? "")}" placeholder="-0.13" /></label>
        <small class="full">Without it the branch stands at the main city of its time zone.</small>
        ${b.is_main ? "" : `<label class="full">Address of its own server <input name="server" type="url" value="${esc(b.server || "")}" placeholder="https://" /></label><small class="full">If this branch runs OmniSpace on a server of its own, everything about it stays there, and its card here only leads to it.</small>`}</div></details>`;
  }
  const number = (text) => (String(text).trim() === "" ? null : Number(String(text).replace(",", ".")));
  function details(f, form, b) {
    const [latitude, longitude] = [number(f.latitude), number(f.longitude)];
    if ([latitude, longitude].some(Number.isNaN)) throw new Error("Write the position in numbers, for example 51.51 and -0.13.");
    return {
      name: f.name, city: f.city, country: f.country, timezone: f.timezone, address: f.address, latitude, longitude, rest_days: [...form.querySelectorAll("[name=rest]:checked")].map((i) => Number(i.value)),
      ...(b.is_main ? { lends_computers: Boolean(f.lends_computers) } : { visitors: Boolean(f.visitors), server: f.server || "" }),
    };
  }
  function branchForm(b, title, button, work) {
    const dialog = askForm(title, fields(b, !b.tenant_id), button, work);
    const { country, timezone } = dialog.querySelector("form").elements;
    country.addEventListener("change", () => { timezone.innerHTML = zoneOptions(country.value, ""); });
  }
  actions.addBranch = async () => {
    await load();
    branchForm({}, "Add a branch", "Add it", async (f, form) => {
      const made = await api(url(), { method: "POST", body: JSON.stringify({ ...details(f, form, {}), admin_email: f.admin_email, same_departments: Boolean(f.same_departments) }) });
      await refreshState();
      await draw();
      return `${made.name} is added.${f.admin_email ? " Its admin can sign in now with that address." : ""} Open it to add its buildings and rooms.`;
    });
  };
  actions.editBranch = async ({ id }) => {
    await load();
    const b = found.branches.find((x) => x.tenant_id === id);
    branchForm(b, `Change ${b.name}`, "Save", async (f, form) => {
      const body = details(f, form, b);
      const save = (more = {}) => api(url(`/${encodeURIComponent(id)}`), { method: "PATCH", body: JSON.stringify({ ...body, ...more }) });
      let saved;
      try {
        saved = await save();
      } catch (err) {
        if (err.status !== 409 || !/keep the time on the clock/.test(err.message)) throw err;
        const keep = await whichStays(b, body.timezone);
        if (keep === null) throw new Error("Nothing was saved.");
        saved = await save({ keep_clock: keep });
      }
      await refreshState();
      await draw();
      return `${saved.name} is saved.${saved.classes_moved ? ` ${plural(saved.classes_moved, "coming class", "coming classes")} kept the time on the clock.` : ""}`;
    });
  };
  /** Another time zone, and classes are in the timetable already. true: 10:00 stays 10:00. false: the moment stays. null: neither. */
  function whichStays(b, zone) {
    return new Promise((resolve) => {
      const dialog = openDialog(`<h2>What happens to the classes that are in the timetable?</h2><p>${esc(b.name)} gets another time zone (${esc(zone)}).</p>
        <div class="inline-actions"><button type="button" class="btn primary" data-keep="1" autofocus>A class at 10:00 stays at 10:00</button><button type="button" class="btn" data-keep="0">It stays at the same moment, so the clock shows another time</button>
        <button type="button" class="btn" data-close>Cancel</button></div>`, "Classes in the timetable");
      let keep = null;
      dialog.querySelectorAll("[data-keep]").forEach((button) => button.addEventListener("click", () => { keep = button.dataset.keep === "1"; dialog.close(); }));
      dialog.addEventListener("close", () => resolve(keep));
    });
  }
  actions.closeBranch = async ({ id }) => {
    const b = found.branches.find((x) => x.tenant_id === id);
    if (!b.closed && !(await ask(`Close ${b.name}?`, "Its people cannot get in any more, and nobody sees it. Nothing is deleted, and you can open it again.", "Close it"))) return "";
    const done = await api(url(`/${encodeURIComponent(id)}/closed`), { method: "POST", body: JSON.stringify({ closed: !b.closed }) });
    if (done.closed && state.tenantId === id) await window.chooseInstitution(state.authUser.tenant_id);
    else await refreshState();
    await draw();
    return done.closed ? `${done.name} is closed.${done.coming_classes ? ` It still had ${plural(done.coming_classes, "coming class", "coming classes")}.` : ""}` : `${done.name} is open again.`;
  };
  actions.moveBuilding = () => {
    const others = found.branches.filter((b) => b.tenant_id !== state.tenantId && !b.closed && !b.server);
    askForm("Move a building to another branch", `<label>Building <select name="building_id">${buildingOptions().map(([v, t]) => `<option value="${esc(v)}">${esc(t)}</option>`).join("")}</select></label>
      <label>Goes to <select name="to">${others.map((b) => `<option value="${esc(b.tenant_id)}">${esc(b.name)}</option>`).join("")}</select></label>
      <p class="muted full">Its floors, rooms, equipment and drawings go with it. Past classes and repairs stay in the records here. Nothing may be booked in it.</p>`, "Move it", async (f) => {
      await api(url("/move-building"), { method: "POST", body: JSON.stringify(f) });
      await refreshState();
      await draw();
      return "The building is moved.";
    });
  };

  // ---- the name at the top -----------------------------------------------------------------
  function drawButton() {
    const button = $("branchButton");
    const there = state.data?.branch;
    button.classList.toggle("hidden", !there?.several || !may(TAB));
    if (there?.several) fill(button, `<span class="branch-name">${esc(there.name)}</span> <span class="branch-clock">${clock(new Date())}</span>`);
    button.setAttribute("aria-label", there?.several ? `Branch ${there.name}. Change to another one` : "");
  }
  window.drawBranchButton = drawButton;
  setInterval(() => {
    if (document.hidden) return;
    drawButton();
    if (state.section === TAB && found && !document.querySelector("dialog.window[open]")) { drawMap(); drawList(); }
  }, 30000);

  document.addEventListener("institution-changed", () => { found = null; near = null; });
  sections[TAB] = draw;
})();
