/* Which parts of OmniSpace an institution has, its plan with the limits, and its own logo and colour. backend/institution_parts.py decides. */
"use strict";

(() => {
  // ---- logo and colour ----
  let shown = ""; // the institution whose look is on the screen
  function wear(look) {
    document.documentElement.style.setProperty("--primary", look.colour || "#2563eb");
    const img = $("tenantLogo");
    img.classList.toggle("hidden", !look.logo);
    if (look.logo) img.src = look.logo;
    else img.removeAttribute("src");
    $("lookForm").elements.colour.value = look.colour || "#2563eb";
  }
  window.drawLook = async () => {
    const id = state.data ? here() : "";
    if (id === shown) return;
    shown = id;
    try {
      const look = id ? await api(`/api/v1/institution/${id}/look`) : {};
      if (shown === id) wear(look);
    } catch { shown = ""; wear({}); } // the look is never worth an error message
  };
  const saveLook = async (body) => wear(await send("PUT", `/api/v1/institution/${here()}/look`, body));
  onSubmit("lookForm", async (f, form) => {
    const file = form.elements.logo.files[0];
    if (file && file.size > 60000) throw new Error("The logo is too large. 60 KB is the most, so make it smaller first.");
    await saveLook({ colour: f.colour, ...(file ? { logo: await readFile(file, "readAsDataURL") } : {}) });
    form.elements.logo.value = "";
    toast("Saved. Everybody sees it when they open OmniSpace again.");
  });
  actions.lookReset = async () => { await saveLook({ colour: "", logo: "" }); return "Your institution looks like OmniSpace again."; };

  // ---- parts and plan, for the admin ----
  const n = (x) => Number(x).toLocaleString();
  function drawParts(p) {
    fill("partsList", p.parts.map((x) => `<label class="check"><input type="checkbox" name="${esc(x.key)}" ${x.on ? "checked" : ""} ${x.included ? "" : "disabled"} /> ${esc(x.label)}${x.included ? "" : ' <span class="muted small">Not in your plan</span>'}</label>`).join(""));
    const limits = p.limits.filter((l) => l.most !== null);
    fill("planUsed", `${p.name || p.until ? `<p>Your plan: <strong>${esc(p.name || "no name")}</strong>${p.until ? `, until ${esc(dayName(p.until, true))}` : ""}</p>` : ""}
      ${p.ended ? '<p class="notice">Your plan has ended. Everything still works. Please talk to the people who run OmniSpace for you.</p>' : ""}
      ${limits.length ? `<ul class="rows">${limits.map((l) => `<li><span>${esc(l.label)}</span><span>${l.used === null ? "" : `${n(l.used)} of `}${n(l.most)}${l.used >= l.most && l.used !== null ? ' <span class="badge WARNING">Full</span>' : ""}</span></li>`).join("")}</ul>` : '<p class="muted">There are no limits on rooms, people or documents.</p>'}`);
  }
  window.drawParts = async () => { if (may("partsAndPlan")) drawParts(await api(`/api/v1/institution/${here()}/parts`)); };
  onSubmit("partsForm", async (_f, form) => {
    const off = [...form.querySelectorAll("input:not(:disabled):not(:checked)")].map((x) => x.name);
    drawParts(await send("PUT", `/api/v1/institution/${here()}/parts`, { parts_off: off }));
    await refreshState();
    toast("Saved.");
  });

  // ---- the plan of an institution, for the platform owner ----
  actions.institutionPlan = async ({ id, name }) => {
    const address = `/api/v1/plans/${encodeURIComponent(id)}`;
    const p = await api(address);
    askForm(`Plan of ${name}`, `<label>Name of the plan <input name="name" maxlength="60" value="${esc(p.name)}" /></label><label>Until <input name="until" type="date" value="${esc(p.until)}" /></label>
      <fieldset class="full"><legend>Parts</legend><div class="checks">${p.parts.map((x) => `<label class="check"><input type="checkbox" data-part="${esc(x.key)}" ${x.included ? "checked" : ""} /> ${esc(x.label)}</label>`).join("")}</div></fieldset>
      ${p.limits.map((l) => `<label>${esc(l.label)} <input name="most_${esc(l.key)}" type="number" min="0" max="1000000" placeholder="No limit" value="${l.most ?? ""}" /></label>`).join("")}
      <p class="muted full">A limit stops new ones. It never deletes anything. When the plan has ended the admin is told, and nothing is switched off. How much of it is used is only shown to the institution.</p>`, "Save the plan", async (f, form) => {
      const boxes = [...form.querySelectorAll("[data-part]")];
      await send("PUT", address, {
        name: f.name, until: f.until, parts: boxes.every((b) => b.checked) ? null : boxes.filter((b) => b.checked).map((b) => b.dataset.part),
        limits: Object.fromEntries(p.limits.map((l) => [l.key, f[`most_${l.key}`] === "" ? null : Number(f[`most_${l.key}`])])),
      });
      return "The plan is saved.";
    });
  };
})();
