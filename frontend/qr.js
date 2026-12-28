/*
 * QR codes: scan the code of a room to occupy it or to free it, and make the codes for the doors.
 *
 * Chrome can read QR codes by itself. Safari on the iPhone and Firefox cannot, so for them the page loads a small reader
 * (vendor/jsQR.js). The picture of the camera never leaves the phone.
 */
(() => {
  const TAB = "tab-qr";
  const NEXT = { occupy: "Point the camera at the code of the room you want to occupy.", free: "Point the camera at the code of the room you want to free.", fault: "Point the camera at the code of the room in which something is broken.", open: "Point the camera at the code of a room." };
  const MODES = { occupy: "scanCheckIn", free: "useRoom", fault: "useRoom", open: "tab-qr" }; // what to do after the scan: who may
  const results = [];
  let mode = null;
  let stream = null;
  let making = { building: "", room: null }; // the code that is shown

  // ---- reading a code ---------------------------------------------------------
  let reader = null;

  function loadScript(src) {
    return new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = src;
      script.onload = resolve;
      script.onerror = () => { script.remove(); reject(new Error("The reader for QR codes could not be loaded. Check the connection and try again.")); };
      document.head.append(script);
    });
  }

  async function ownReader() {
    if (!window.jsQR) await loadScript("/static/vendor/jsQR.js");
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    return async (picture, sizes = [640]) => {
      const [w, h] = [picture.videoWidth || picture.width, picture.videoHeight || picture.height];
      for (const size of sizes) {
        const scale = Math.min(1, size / Math.max(w, h));
        [canvas.width, canvas.height] = [Math.round(w * scale), Math.round(h * scale)];
        ctx.drawImage(picture, 0, 0, canvas.width, canvas.height);
        const seen = window.jsQR(ctx.getImageData(0, 0, canvas.width, canvas.height).data, canvas.width, canvas.height);
        if (seen?.data) return seen.data;
      }
      return "";
    };
  }

  async function makeReader() {
    const formats = await window.BarcodeDetector?.getSupportedFormats?.().catch(() => []);
    if (!formats?.includes("qr_code")) return ownReader();
    const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
    return async (picture, sizes) => {
      try {
        return (await detector.detect(picture))[0]?.rawValue || "";
      } catch (_err) { // some computers say they can, and then cannot
        reader = await ownReader();
        return reader(picture, sizes);
      }
    };
  }

  // ---- the camera ---------------------------------------------------------------
  const note = (text) => { $("qrStatus").textContent = text; };
  const wait = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });

  function stopCamera(text = "The camera is off.") {
    stream?.getTracks().forEach((track) => track.stop());
    stream = null;
    $("qrVideo").srcObject = null;
    $("qrVideo").classList.add("hidden");
    $("btnStopScan").classList.add("hidden");
    $("btnStartScan").classList.remove("hidden");
    note(text);
  }

  actions.startScan = async () => {
    if (!navigator.mediaDevices?.getUserMedia) {
      return note("The camera only works when the address begins with https. Take a picture of the code instead, or type the room code.");
    }
    note("Starting the camera...");
    reader ||= await makeReader();
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
    } catch (_err) {
      return note("The camera is not available. Allow it in your browser, take a picture of the code, or type the room code.");
    }
    const mine = stream;
    const video = $("qrVideo");
    video.srcObject = mine;
    video.classList.remove("hidden");
    $("btnStartScan").classList.add("hidden");
    $("btnStopScan").classList.remove("hidden");
    await video.play().catch(() => undefined);
    note(NEXT[mode]);
    watch(mine, video);
    return undefined;
  };
  actions.stopScan = () => stopCamera();

  /** Look at the picture a few times a second, until a code is found, the camera is stopped, or somebody leaves the section. */
  async function watch(mine, video) {
    while (stream === mine) {
      if (state.section !== TAB || document.hidden) return stopCamera();
      const code = video.readyState >= 2 ? await reader(video).catch(() => "") : "";
      if (code && stream === mine) {
        stopCamera("");
        await scanned(code).catch((err) => told(err.message, true));
        return note("");
      }
      await wait(200);
    }
    return undefined;
  }

  $("qrPicture").addEventListener("change", async (e) => {
    const [file] = e.target.files;
    e.target.value = "";
    if (!file) return;
    try {
      note("Reading the picture...");
      reader ||= await makeReader();
      const code = await reader(await createImageBitmap(file), [1000, 640, 1800]);
      if (!code) throw new Error("There is no readable QR code in this picture. Go closer, and hold the phone still.");
      await scanned(code);
      note("");
    } catch (err) {
      note("");
      told(err.message, true);
    }
  });

  onSubmit("qrTypedForm", async ({ code }, form) => {
    const sp = window.doorScan.roomOf(code);
    if (mode === "free" && sp?.now && !await ask(`Free ${sp.code} now?`, `${sp.now.title} ends for today, and others can use the room.`, "Free the room")) return;
    await scanned(code);
    form.reset();
  });

  // ---- what happens after the scan --------------------------------------------------
  function told(text, wrong = false) {
    results.unshift({ text, wrong, at: new Date().toISOString() });
    results.length = Math.min(results.length, 6);
    drawResults();
  }
  function drawResults() {
    fill("qrResults", results.map((r) => `<li class="${r.wrong ? "is-wrong" : ""}"><span>${esc(r.text)}</span> <span class="muted small">${esc(clock(r.at))}</span></li>`).join(""));
  }

  async function scanned(code) {
    $("qrTypedForm").querySelector(".form-msg")?.remove(); // the last answer was about something else
    if (/[?&]attend=/.test(code)) return told(await window.checkInToClass(code)); // the code of a class, not of a door
    const sp = window.doorScan.remember(code);
    if (mode === "open") return window.openRoom(sp.space_id);
    if (mode === "fault") return reportBroken(sp, code);
    if (mode === "occupy") {
      if (sp.live_state === "MAINTENANCE_ACTIVE") throw new Error(`${sp.code} is closed for repair.`);
      await send("POST", "/api/v1/connectors/qr-scan", { qr_payload: code, action: sp.now ? "CHECK_IN" : "CLAIM_ADHOC" });
      await refreshState();
      const now = roomById(sp.space_id);
      return told(now.now ? `${sp.code} is occupied: ${now.now.title}, until ${clock(now.now.end_time)}.`
        : `${sp.code} is occupied${may("useRoom") ? ". Free it when you leave." : " for one hour at most."}`);
    }
    await send("POST", "/api/v1/connectors/qr-scan", { qr_payload: code, action: "EARLY_RELEASE" });
    return freed(sp);
  }

  async function freed(sp, more = "") {
    await refreshState();
    const { next } = roomById(sp.space_id);
    told(`${sp.code} is free${next ? ` until ${when(next.start_time)} (${next.title})` : ""}.${more}`);
  }

  function reportBroken(sp, code) {
    askForm(`Free ${sp.code} and report a fault`, `
      <label class="full">What is broken? <textarea name="description" rows="3" maxlength="1000" required autofocus></textarea></label>
      <p class="muted full">All staff read this. Please write about the room, not about people.</p>
      <label class="check full"><input type="checkbox" name="urgent" /> It is urgent</label>`, "Free the room and report it", async (f) => {
      const { ticket_id: ticket } = await send("POST", "/api/v1/work-orders/report", { space_id: sp.space_id, description: f.description, urgent: Boolean(f.urgent) });
      await send("POST", "/api/v1/connectors/qr-scan", { qr_payload: code, action: "EARLY_RELEASE" });
      await freed(sp, ` The fault is reported as ${ticket}.`);
    });
  }

  function choose(what) {
    mode = what;
    document.querySelectorAll('#qrModes [data-act="scanMode"]').forEach((pill) => pill.setAttribute("aria-pressed", String(pill.dataset.mode === mode)));
    if (stream) note(NEXT[mode]);
  }
  actions.scanMode = ({ mode: what }) => choose(what);

  // ---- making codes ------------------------------------------------------------------
  const code = (id, kind) => withRole(`/api/v1/connectors/qr-plaque/${encodeURIComponent(id)}.${kind}`);
  actions.printDoorCode = () => openTab(code(making.room, "svg"));
  actions.saveDoorCode = () => download(code(making.room, "png"), `qr-code-${roomById(making.room).code}.png`);
  actions.printDoorCodes = () => openTab(withRole(`/api/v1/connectors/qr-plaques/sheet.html${making.building ? `?building_id=${encodeURIComponent(making.building)}` : ""}`));
  /** From a room: its code, ready to print. */
  actions.qrOfRoom = ({ id }) => {
    making = { building: "", room: id };
    openSection(TAB, { focus: true });
    $("qrMaker").scrollIntoView({ block: "nearest" });
  };

  function drawMaker() {
    if (making.building && !buildingById(making.building)) making.building = "";
    const rooms = state.data.spaces.filter((s) => !making.building || s.building_id === making.building);
    if (!rooms.some((s) => s.space_id === making.room)) making.room = rooms[0]?.space_id || null;
    fillSelect("qrBuilding", [["", "All buildings"], ...buildingOptions()]);
    $("qrBuilding").value = making.building;
    fillSelect("qrRoom", roomOptions(rooms));
    $("qrRoom").value = making.room;
    const sp = roomById(making.room);
    const src = sp ? code(sp.space_id, "svg") : "";
    if ($("qrPreview").getAttribute("src") !== src) $("qrPreview").setAttribute("src", src);
    $("qrPreview").alt = sp ? `QR code for the door of ${sp.code}` : "";
    $("btnPrintAll").textContent = making.building ? `Print all ${rooms.length} codes of ${buildingById(making.building).name}` : `Print the codes of all ${rooms.length} rooms`;
    const only = ["localhost", "127.0.0.1"].includes(location.hostname);
    fill("qrAddress", only
      ? `These codes open <code>${esc(location.origin)}</code>, which works on this computer alone. Print them for the doors when OmniSpace runs at its final address.`
      : `The codes open <code>${esc(location.origin)}</code>. If this address ever changes, print them again.`);
    $("qrAddress").classList.toggle("warning", only);
  }
  $("qrBuilding").addEventListener("change", (e) => { making = { building: e.target.value, room: null }; drawMaker(); });
  $("qrRoom").addEventListener("change", (e) => { making.room = e.target.value; drawMaker(); });

  // ---- the section ----------------------------------------------------------------------
  sections[TAB] = () => {
    if (!mode || !may(MODES[mode])) choose(Object.keys(MODES).find((m) => may(MODES[m])));
    if (state.data.spaces.length && may("doorCodes")) drawMaker();
    drawResults();
  };
})();
