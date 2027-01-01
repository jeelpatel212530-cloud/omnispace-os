/*
 * The campus from its own map: send the picture, look at the places that were found in it, correct them, and add what is right.
 * The server finds and checks (backend/campus_maps.py). Nothing is stored before "Add the places".
 */
(() => {
  let found = null; // what the server said
  let picture = ""; // the address of the picture in this browser
  let kinds = [];
  const svg = () => $("campusMapPicture");
  const rows = () => [...$("campusMapPlaces").querySelectorAll("tr[data-n]")];
  const rowOf = (n) => $("campusMapPlaces").querySelector(`tr[data-n="${n}"]`);
  const kindOf = (kind) => kinds.find((k) => k.kind === kind);

  function forget() {
    if (picture) URL.revokeObjectURL(picture);
    found = null;
    picture = "";
    $("campusMapFound").classList.add("hidden");
  }

  onSubmit("campusMapForm", async (f, form) => {
    const file = $("campusMapFile").files[0];
    if (!file) throw new Error("Choose the picture of the map first.");
    if (file.size > 10e6) throw new Error("This picture is too large. At most 10 MB, please.");
    say(form, "Looking for the buildings and reading their names. This takes up to a minute.");
    if (!kinds.length) kinds = [{ kind: "building", title: "Building", outdoor: false }, ...await api(`/api/v1/campus/${here()}/place-kinds`)];
    const next = await send("POST", `/api/v1/campus/${here()}/map/read`, { filename: file.name, file_base64: await readFile(file, "readAsDataURL"), long: Number(f.long) || 0 });
    forget();
    found = next;
    picture = URL.createObjectURL(file);
    show();
    return `${plural(found.places.length, "place")} found. Compare them with the map.`;
  });

  function show() {
    const [wide, high] = found.size;
    const line = (shape) => shape.map((p) => p.join(",")).join(" ");
    $("campusMapFound").classList.remove("hidden");
    svg().setAttribute("viewBox", `0 0 ${wide} ${high}`);
    svg().style.setProperty("--line", Math.max(wide, high) / 500);
    svg().innerHTML = `<image href="${esc(picture)}" width="${wide}" height="${high}" />${found.places.map((p) => `<polygon points="${line(p.shape)}" data-act="campusMapPlace" data-n="${p.n}"><title>${esc(p.name || "No name")}</title></polygon>`).join("")}`;
    fill("campusMapNotes", found.notes.map((n) => `<li>${esc(n)}</li>`).join(""));
    $("campusMapPlaces").innerHTML = `<table class="table"><thead><tr><th>Add</th><th>Name</th><th>What it is</th><th>Floors</th><th>Size</th></tr></thead><tbody>${found.places.map(row).join("")}</tbody></table>`;
    rows().forEach(fit);
    count();
  }

  const row = (p) => `<tr data-n="${p.n}"><td><input type="checkbox" name="add" aria-label="Add ${esc(p.name || "this place")}" ${p.name ? "checked" : ""} /></td>
    <td><input name="name" maxlength="120" aria-label="Name" value="${esc(p.name)}" placeholder="No name could be read" ${p.there ? "disabled" : ""} />${p.there ? '<span class="muted small">Is in your campus already. It moves to its place on the map.</span>' : ""}</td>
    <td><select name="kind" aria-label="What it is" ${p.there ? "disabled" : ""}>${kinds.map((k) => `<option value="${k.kind}" ${k.kind === p.kind ? "selected" : ""}>${esc(k.title)}</option>`).join("")}</select>
      <input name="kind_name" maxlength="60" aria-label="Your word for it" placeholder="Your word for it" value="${esc(p.kind_name)}" /></td>
    <td>${p.there ? "" : `<input name="floors" type="number" min="1" max="60" aria-label="Floors" value="${p.floors || 1}" />`}</td>
    <td class="tight">${p.w ? `${Math.round(p.w)} × ${Math.round(p.d)} m` : ""}</td></tr>`;

  const field = (tr, name) => tr.querySelector(`[name="${name}"]`);
  function fit(tr) {
    const kind = kindOf(field(tr, "kind").value);
    field(tr, "floors")?.classList.toggle("hidden", kind.outdoor);
    field(tr, "kind_name").classList.toggle("hidden", kind.kind !== "other");
    svg().querySelector(`[data-n="${tr.dataset.n}"]`).classList.toggle("is-left-out", !field(tr, "add").checked);
  }
  function count() {
    const n = rows().filter((tr) => field(tr, "add").checked).length;
    $("campusMapAdd").textContent = n ? `Put ${plural(n, "place")} into the 3D campus` : "Nothing is ticked";
    $("campusMapAdd").disabled = !n;
  }
  function choose(n, from = "") {
    svg().querySelectorAll(".is-chosen").forEach((e) => e.classList.remove("is-chosen"));
    rows().forEach((tr) => tr.classList.toggle("is-strong", tr.dataset.n === String(n)));
    svg().querySelector(`[data-n="${n}"]`)?.classList.add("is-chosen");
    if (from !== "list") {
      rowOf(n)?.scrollIntoView({ block: "nearest" });
      field(rowOf(n), "name").focus({ preventScroll: true });
    }
  }
  actions.campusMapPlace = ({ n }) => choose(n);
  $("campusMapPlaces").addEventListener("focusin", (e) => { const tr = e.target.closest("tr[data-n]"); if (tr) choose(tr.dataset.n, "list"); });
  $("campusMapPlaces").addEventListener("input", (e) => {
    const tr = e.target.closest("tr[data-n]");
    if (!tr) return;
    if (e.target.name === "name") field(tr, "add").checked = Boolean(e.target.value.trim()); // who writes a name in wants the place
    fit(tr);
    count();
  });
  actions.campusMapForget = () => { forget(); $("campusMapForm").reset(); };
  actions.campusMapAdd = async () => {
    const places = rows().filter((tr) => field(tr, "add").checked).map((tr) => ({
      name: field(tr, "name").value.trim(), kind: field(tr, "kind").value, kind_name: field(tr, "kind_name").value.trim(), floors: Number(field(tr, "floors")?.value) || 1, shape: found.places[Number(tr.dataset.n)].shape, there: found.places[Number(tr.dataset.n)].there,
    }));
    const { added, moved } = await send("POST", `/api/v1/campus/${here()}/map/add`, { size: found.size, metre: found.metre, places, roads: found.roads, north: Number($("campusMapNorth").value) });
    forget();
    $("campusMapForm").reset();
    return changed(`${[added && `${plural(added, "place")} added`, moved && `${plural(moved, "place")} moved`].filter(Boolean).join(", ")}. The 3D campus shows them where they stand on the map.`);
  };
})();
