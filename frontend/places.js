/*
 * Other places of the campus: a playground, parking, a sports complex, hostels, a cafe ... They are shown with the buildings in
 * buildings.js; here is the form that adds or changes one. What kinds there are comes from the server (backend/amenities.py).
 */
window.places = (() => {
  const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  let kinds = [];

  /** "Swimming pool · open now" */
  const words = ({ place }) => [place.title, place.open_now === null ? "" : place.open_now ? "open now" : "closed now"].filter(Boolean).join(" · ");
  const kindOf = (kind) => kinds.find((k) => k.kind === kind) || kinds.at(-1);

  const fields = (b, isNew) => `
    <label>What is it? <select name="kind" autofocus>${kinds.map((k) => `<option value="${k.kind}" ${k.kind === b.kind ? "selected" : ""}>${esc(k.title)}</option>`).join("")}</select></label>
    <label data-own>Your word for it <input name="kind_name" maxlength="60" value="${esc(b.kind_name)}" placeholder="For example: Observatory" /></label>
    <label>Name <input name="name" value="${esc(b.name)}" required maxlength="120" placeholder="As people here call it" /></label>
    <label><span data-holds></span> <input name="holds" type="number" min="1" max="100000" value="${esc(b.holds)}" /></label>
    ${isNew ? `<label data-units><span></span> <input name="units" type="number" min="0" max="60" value="0" /><small>They are added at once and can be booked. You can change each one afterwards.</small></label>
      <label data-floors>Floors <input name="floors_count" type="number" min="1" max="60" value="1" required /></label>` : ""}
    <fieldset class="full"><legend>When is it open? Leave it empty if you do not know.</legend>
      <div class="form-grid"><label>From <input name="opens" type="time" value="${esc(b.opens)}" /></label><label>Until <input name="closes" type="time" value="${esc(b.closes)}" /><small>Twice the same time means day and night.</small></label></div>
      <div class="checks">${DAYS.map((d, n) => `<label class="check"><input type="checkbox" name="day" value="${n}" ${!b.open_days || b.open_days.includes(n) ? "checked" : ""} /> ${d}</label>`).join("")}</div></fieldset>
    <label class="full">Map position <input name="position" value="${esc(typeof b.latitude === "number" ? `${b.latitude}, ${b.longitude}` : "")}" placeholder="23.03650, 72.54620" />
      <small>In Google Maps, press and hold on the place and copy the two numbers. Or stand there: <button type="button" class="link" data-act="positionHere">take the position of this device</button></small></label>
    <label class="full">Where is the entrance? <input name="entrance_landmark" value="${esc(b.entrance_landmark)}" placeholder="For example: behind the library" /></label>
    <label class="full">Step-free access <input name="accessibility_notes" value="${esc(b.accessibility_notes)}" placeholder="For example: ramp at the north gate" />
      <small>Only what you have checked. People in wheelchairs rely on it.</small></label>
    ${isNew ? "" : tagField(b.labels)}`;

  /** Only what this kind of place has. */
  function fit(form) {
    const kind = kindOf(form.elements.kind.value);
    const show = (name, on) => form.querySelector(`[data-${name}]`)?.classList.toggle("hidden", !on);
    show("own", kind.kind === "other");
    show("units", Boolean(kind.unit));
    show("floors", !kind.outdoor);
    form.elements.kind_name.required = kind.kind === "other";
    form.querySelector("[data-holds]").textContent = `For how many ${kind.holds}?`;
    if (kind.unit && form.elements.units) form.querySelector("[data-units] span").textContent = `How many (${kind.unit.toLowerCase()} 1, 2 …)?`;
  }

  function body(f, form) {
    const { position, day: _day, kind_name: own, labels, ...rest } = f;
    const kind = kindOf(f.kind);
    const days = [...form.querySelectorAll("[name=day]:checked")].map((i) => Number(i.value));
    return {
      ...rest, ...(labels === undefined ? {} : { labels: tagsOf(labels) }), ...window.places.position(position), kind_name: own || null, holds: f.holds ? Number(f.holds) : null, opens: f.opens || null, closes: f.closes || null,
      open_days: f.opens && days.length < 7 ? days : null,
      ...("units" in f ? { units: kind.unit ? Number(f.units || 0) : 0, floors_count: Number(f.floors_count || 1) } : {}),
    };
  }

  async function ask(title, b, button, work) {
    if (!kinds.length) kinds = await api(`/api/v1/campus/${here()}/place-kinds`);
    const dialog = askForm(title, fields(b, !b.building_id), button, async (f, form) => work(body(f, form)));
    const form = dialog.querySelector("form");
    form.elements.kind.addEventListener("change", () => fit(form));
    fit(form);
  }
  actions.addPlace = ({ area, name, kind, holds }) => ask("Add another place", { kind: { cafeteria: "canteen" }[kind] || kind || "playground", name, holds }, "Add the place", async (made) => {
    const res = await send("POST", `/api/v1/campus/${here()}/buildings`, { ...made, ...(area ? { from_area: area } : {}) });
    window.places.show(res.building.building_id);
    return changed(`${res.building.name} is added.${made.latitude === null ? " Enter its map position later, so that maps can lead people there." : ""}`);
  });
  const edit = (b) => ask(`Change ${b.name}`, b, "Save", async (made) => {
    const res = await send("PATCH", `/api/v1/campus/${here()}/buildings/${encodeURIComponent(b.building_id)}`, made);
    return changed(`${res.name} is saved.`);
  });
  return { words, edit };
})();
