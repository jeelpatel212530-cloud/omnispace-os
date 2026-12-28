/*
 * A plan of a building in 3D, drawn on a canvas without a library, by the computer or phone that shows it. Used for planning
 * (building_plans.js) and by everybody who looks for a room (way.js).
 */
const planView = (() => {
  const WALKS = ["corridor", "lobby"];
  const SHAFTS = ["stairs", "lift", "washroom"];
  const COLORS = { corridor: [51, 65, 85], lobby: [71, 85, 105], stairs: [148, 163, 184], lift: [148, 163, 184], washroom: [14, 116, 144], wet_lab: [180, 83, 9], computer_lab: [124, 58, 237], auditorium: [190, 24, 93], library: [21, 128, 61], canteen: [194, 65, 12], office: [100, 116, 139] };
  const MOVES = { left: [-0.2, 0], right: [0.2, 0], up: [0, 0.12], down: [0, -0.12], closer: [0, 0, 1.2], further: [0, 0, 1 / 1.2] };

  function doorEnds(p, door) {
    const along = "NS".includes(door.side);
    const a = (along ? p.x : p.y) + door.at;
    const across = along ? p.y + (door.side === "S" ? p.d : 0) : p.x + (door.side === "E" ? p.w : 0);
    return along ? [a, across, a + door.w, across] : [across, a, across, a + door.w];
  }
  const inside = ([x, y], points) => points.reduce((is, [ax, ay], n) => { const [bx, by] = points[(n + 1) % points.length]; return (ay > y) !== (by > y) && x < ((bx - ax) * (y - ay)) / (by - ay) + ax ? !is : is; }, false);

  /*
   * `scene` says what is there now: {parts, storey, floors, size, only: a floor or 0 for all, chosen: id, isWrong, lines: [{floor, points}]}.
   * `press` gets the part that somebody pressed, or null.
   */
  function solid(canvas, scene, press) {
    const look = { yaw: -0.6, pitch: 0.75, zoom: 1, apart: 1 };
    let faces = []; // what is on the canvas, for pressing on it
    function draw() {
      const { parts: all, storey: high, floors: count, size: { w, d }, only = 0, chosen = "", isWrong = () => false, lines = [] } = scene();
      const box = canvas.getBoundingClientRect();
      const ratio = window.devicePixelRatio || 1;
      canvas.width = box.width * ratio;
      canvas.height = box.height * ratio;
      const g = canvas.getContext("2d");
      g.setTransform(ratio, 0, 0, ratio, 0, 0);
      g.clearRect(0, 0, box.width, box.height);
      const lift = high * (1 + look.apart * 1.6);
      const tall = ((only ? 1 : count) - 1) * lift + high;
      const [cy, sy, cp, sp] = [Math.cos(look.yaw), Math.sin(look.yaw), Math.cos(look.pitch), Math.sin(look.pitch)];
      const reach = Math.hypot(w, d);
      const scale = Math.min(box.width / reach, box.height / (reach * sp + tall * cp)) * 0.92 * look.zoom;
      const depth = (x, y) => (x - w / 2) * sy + (y - d / 2) * cy;
      const flat = (x, y, z) => [box.width / 2 + ((x - w / 2) * cy - (y - d / 2) * sy) * scale, box.height / 2 + depth(x, y) * sp * scale - (z - tall / 2) * cp * scale];
      const path = (points) => { g.beginPath(); points.forEach(([x, y], n) => (n ? g.lineTo(x, y) : g.moveTo(x, y))); };
      const area = (points, color) => { path(points); g.closePath(); g.fillStyle = color; g.fill(); g.stroke(); };
      faces = [];
      for (let f = only || 1; f <= (only || count); f += 1) {
        const z = only ? 0 : (f - 1) * lift;
        const parts = all.filter((p) => p.floor === f).sort((a, b) => depth(a.x + a.w / 2, a.y + a.d / 2) - depth(b.x + b.w / 2, b.y + b.d / 2));
        for (const p of parts) {
          const walk = WALKS.includes(p.kind);
          const color = isWrong(p) ? [220, 38, 38] : COLORS[p.kind] || [37, 99, 235];
          const tone = (k) => `rgb(${color.map((c) => Math.round(Math.min(255, c * k))).join()})`;
          const top = z + (walk ? 0.1 : high * 0.55);
          const corners = [[p.x, p.y], [p.x + p.w, p.y], [p.x + p.w, p.y + p.d], [p.x, p.y + p.d]];
          g.lineWidth = p.id === chosen ? 2.5 : 0.8;
          g.strokeStyle = p.id === chosen ? "#fde047" : "#020617";
          if (!walk) {
            for (let n = 0; n < 4; n += 1) {
              const [a, b] = [corners[n], corners[(n + 1) % 4]];
              const [nx, ny] = [[0, -1], [1, 0], [0, 1], [-1, 0]][n];
              if (nx * sy + ny * cy > 0) area([flat(...a, z), flat(...b, z), flat(...b, top), flat(...a, top)], tone(n % 2 ? 0.6 : 0.75));
            }
          }
          const roof = corners.map((c) => flat(...c, top));
          area(roof, tone(1));
          faces.push([p, roof]);
          g.strokeStyle = "#fb923c";
          g.lineWidth = 3;
          for (const door of p.doors) {
            const [x1, y1, x2, y2] = doorEnds(p, door);
            if (door.out) { g.strokeStyle = "#4ade80"; }
            const visible = { N: -cy, S: cy, W: -sy, E: sy }[door.side] > 0;
            if (visible || door.out) { path([flat(x1, y1, z + 0.1), flat(x2, y2, z + 0.1)]); g.stroke(); }
          }
          const wide = Math.hypot(roof[1][0] - roof[0][0], roof[1][1] - roof[0][1]);
          if (wide > 26 && !walk) {
            g.fillStyle = "#f8fafc";
            g.font = `${Math.min(13, Math.max(9, wide / 5))}px system-ui, sans-serif`;
            g.textAlign = "center";
            g.fillText(p.code || p.name, (roof[0][0] + roof[2][0]) / 2, (roof[0][1] + roof[2][1]) / 2 + 4, wide);
          }
        }
        for (const line of lines.filter((l) => l.floor === f)) { // over the walls, so that it is seen everywhere
          path(line.points.map(([x, y]) => flat(x, y, z + 0.2)));
          g.strokeStyle = "#fde047";
          g.lineWidth = 4;
          g.lineJoin = "round";
          g.stroke();
          const [x, y] = flat(...line.points[0], z + 0.2);
          g.beginPath();
          g.arc(x, y, 5, 0, Math.PI * 2);
          g.fillStyle = "#fde047";
          g.fill();
        }
      }
    }
    function turn(yaw, pitch, zoom = 1) {
      look.yaw += yaw;
      look.pitch = Math.max(0.15, Math.min(1.5, look.pitch + pitch));
      look.zoom = Math.max(0.5, Math.min(5, look.zoom * zoom));
      draw();
    }
    let turning = null;
    canvas.addEventListener("pointerdown", (e) => { turning = { x: e.clientX, y: e.clientY, far: 0 }; canvas.setPointerCapture(e.pointerId); });
    canvas.addEventListener("pointermove", (e) => {
      if (!turning) return;
      const [dx, dy] = [e.clientX - turning.x, e.clientY - turning.y];
      turning = { x: e.clientX, y: e.clientY, far: turning.far + Math.abs(dx) + Math.abs(dy) };
      turn(dx * 0.008, dy * 0.006);
    });
    canvas.addEventListener("pointerup", (e) => {
      const far = turning?.far ?? 9;
      turning = null;
      if (far > 5) return;
      const box = canvas.getBoundingClientRect();
      const hit = faces.findLast(([, points]) => inside([e.clientX - box.left, e.clientY - box.top], points));
      press(hit ? hit[0] : null);
    });
    canvas.addEventListener("pointercancel", () => { turning = null; });
    canvas.addEventListener("keydown", (e) => {
      const move = { ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down", "+": "closer", "=": "closer", "-": "further" }[e.key];
      if (move) { e.preventDefault(); turn(...MOVES[move]); }
    });
    return { draw, look, move: (name) => { turn(...MOVES[name]); } };
  }
  return { WALKS, SHAFTS, doorEnds, solid };
})();
