/*
 * What is written and drawn on boards, posters and room signs in the detailed 3D view. Every picture is drawn here with lines, shapes and
 * plain text and shows nothing real, except the signs: they have the names and numbers from the plan.
 */
const buildingPictures = (() => {
  const [WIDE, HIGH] = [2048, 1024];
  const HAND = "'Segoe Print', 'Bradley Hand', 'Comic Sans MS', 'Noteworthy', cursive, sans-serif";
  const PRINT = "system-ui, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif";
  /** Where each picture is on the sheet: [x, y, wide, high]. */
  const CELLS = { chalk: [0, 0, 1020, 316], marker: [1024, 0, 1024, 316], slide: [0, 320, 636, 356], notices: [640, 320, 508, 288], table: [1152, 320, 508, 296], food: [1664, 320, 252, 346],
    planets: [0, 680, 252, 344], leaf: [256, 680, 252, 344], chart: [512, 680, 252, 344], keys: [768, 680, 252, 344], waves: [1024, 680, 252, 344], safety: [1280, 680, 252, 344], read: [1536, 680, 252, 344], hills: [1792, 680, 252, 344] };
  const chance = (seed) => { let s = seed; return () => { s = (s * 16807) % 2147483647; return s / 2147483647; }; };

  const DRAW = {
    chalk(g, w, h) {
      const next = chance(5);
      g.fillStyle = "#2d5a49"; g.fillRect(0, 0, w, h);
      for (let n = 0; n < 60; n += 1) { g.fillStyle = `rgba(225, 240, 230, ${0.012 + next() * 0.02})`; g.beginPath(); g.ellipse(next() * w, next() * h, 60 + next() * 140, 14 + next() * 26, -0.3 + next() * 0.6, 0, 7); g.fill(); } // wiped with a cloth
      g.fillStyle = "#eef4ee"; g.strokeStyle = "#eef4ee"; g.lineWidth = 3;
      g.font = `34px ${HAND}`; g.fillText("Motion in a straight line", 34, 52);
      g.beginPath(); g.moveTo(34, 64); g.lineTo(430, 66); g.stroke();
      g.font = `30px ${HAND}`; ["v = u + a t", "s = u t + ½ a t²", "v² = u² + 2 a s"].forEach((t, n) => g.fillText(t, 48, 116 + n * 52));
      g.strokeStyle = "#f4e29a"; g.strokeRect(36, 184, 250, 50);
      g.strokeStyle = "#eef4ee"; g.beginPath(); g.moveTo(500, 70); g.lineTo(500, 262); g.lineTo(740, 262); g.moveTo(492, 82); g.lineTo(500, 68); g.lineTo(508, 82); g.moveTo(727, 254); g.lineTo(742, 262); g.lineTo(727, 270); g.stroke();
      g.strokeStyle = "#9fd4ee"; g.beginPath(); g.moveTo(500, 222); g.lineTo(712, 98); g.stroke();
      g.font = `24px ${HAND}`; g.fillText("v", 474, 84); g.fillText("t", 748, 272); g.fillStyle = "#9fd4ee"; g.fillText("slope = a", 566, 122);
      g.fillStyle = "#f4b8a8"; g.font = `28px ${HAND}`; g.fillText("Homework", 800, 70); g.fillStyle = "#eef4ee"; g.font = `25px ${HAND}`; ["1.  3 a, b", "2.  5", "3.  draw the graph"].forEach((t, n) => g.fillText(t, 800, 114 + n * 42));
    },
    marker(g, w, h) {
      g.fillStyle = "#f7f9f8"; g.fillRect(0, 0, w, h);
      g.fillStyle = "rgba(120, 150, 170, 0.06)"; for (let n = 0; n < 9; n += 1) g.fillRect(n * 120, 40 + ((n * 53) % 170), 150, 22);
      g.lineWidth = 4; g.font = `34px ${HAND}`; g.fillStyle = "#1d4ed8"; g.fillText("Plan for today", 36, 54);
      g.fillStyle = "#111827"; g.font = `28px ${HAND}`; ["1. Look at the results", "2. What do we change?", "3. Who does what"].forEach((t, n) => g.fillText(t, 44, 108 + n * 48));
      const boxes = [["ask", 470, 60, "#b91c1c"], ["build", 640, 60, "#15803d"], ["test", 810, 60, "#1d4ed8"]];
      boxes.forEach(([t, x, y, c], n) => { g.strokeStyle = c; g.strokeRect(x, y, 116, 62); g.fillStyle = c; g.fillText(t, x + 24, y + 42); if (n < 2) { g.strokeStyle = "#111827"; g.beginPath(); g.moveTo(x + 120, y + 31); g.lineTo(x + 164, y + 31); g.lineTo(x + 154, y + 23); g.moveTo(x + 164, y + 31); g.lineTo(x + 154, y + 39); g.stroke(); } });
      g.strokeStyle = "#111827"; g.beginPath(); g.moveTo(868, 126); g.bezierCurveTo(850, 200, 560, 200, 528, 130); g.lineTo(520, 146); g.moveTo(528, 130); g.lineTo(544, 140); g.stroke(); g.fillStyle = "#6b7280"; g.fillText("again", 670, 222);
      [44, 80, 62, 110, 132].forEach((v, n) => { g.fillStyle = "#93c5fd"; g.fillRect(488 + n * 34, 296 - v * 0.5, 24, v * 0.5); });
    },
    slide(g, w, h) {
      const sky = g.createLinearGradient(0, 0, w, h); sky.addColorStop(0, "#12324f"); sky.addColorStop(1, "#1f6b7a"); g.fillStyle = sky; g.fillRect(0, 0, w, h);
      g.fillStyle = "#ffffff"; g.font = `700 40px ${PRINT}`; g.fillText("How plants store light", 40, 78); g.fillStyle = "#a8e0d8"; g.font = `22px ${PRINT}`; g.fillText("Part 2 of 6", 42, 112);
      g.fillStyle = "#e5eef5"; g.font = `24px ${PRINT}`; ["Leaves take in light", "Water comes from the roots", "Sugar keeps the energy"].forEach((t, n) => { g.beginPath(); g.arc(52, 168 + n * 52, 6, 0, 7); g.fill(); g.fillText(t, 74, 176 + n * 52); });
      g.fillStyle = "#6cc08b"; g.beginPath(); g.moveTo(420, 300); g.bezierCurveTo(400, 170, 500, 130, 600, 130); g.bezierCurveTo(610, 240, 540, 320, 420, 300); g.fill(); g.strokeStyle = "#2f7a52"; g.lineWidth = 5; g.beginPath(); g.moveTo(404, 326); g.quadraticCurveTo(480, 220, 580, 150); g.stroke();
      g.fillStyle = "#f6c453"; g.beginPath(); g.arc(598, 40, 24, 0, 7); g.fill();
    },
    notices(g, w, h) {
      g.fillStyle = "#b98a55"; g.fillRect(0, 0, w, h); const next = chance(9); for (let n = 0; n < 2600; n += 1) { g.fillStyle = next() < 0.5 ? "rgba(90, 58, 28, 0.35)" : "rgba(235, 200, 150, 0.35)"; g.fillRect(next() * w, next() * h, 2, 2); }
      g.strokeStyle = "#6d4a2c"; g.lineWidth = 12; g.strokeRect(6, 6, w - 12, h - 12);
      [[34, 32, 104, 142, "#fdfdf8", "Exam dates", -0.02], [160, 40, 96, 126, "#fff3c4", "Lost: blue bag", 0.03], [280, 28, 120, 84, "#d9ecff", "Library hours", 0.01], [420, 36, 66, 92, "#ffd9d2", "Quiz", -0.04], [286, 132, 92, 122, "#fdfdf8", "Sports day", -0.03], [396, 146, 88, 104, "#e2f5df", "Clubs", 0.03], [44, 192, 122, 70, "#fdfdf8", "Bus times", 0.02], [184, 186, 78, 78, "#ffe49a", "Music, 5 pm", -0.05]].forEach(([x, y, a, b, color, text, turn], n) => {
        g.save(); g.translate(x + a / 2, y + b / 2); g.rotate(turn); g.fillStyle = "rgba(40, 24, 10, 0.35)"; g.fillRect(-a / 2 + 3, -b / 2 + 4, a, b); g.fillStyle = color; g.fillRect(-a / 2, -b / 2, a, b); g.fillStyle = "#1f2937"; g.font = `700 13px ${PRINT}`; g.fillText(text, -a / 2 + 8, -b / 2 + 22, a - 14);
        g.fillStyle = "#94a3b8"; for (let k = 0; -b / 2 + 34 + k * 9 < b / 2 - 8; k += 1) g.fillRect(-a / 2 + 8, -b / 2 + 34 + k * 9, (a - 18) * (0.55 + (((k + n) * 37) % 45) / 100), 3);
        g.fillStyle = ["#d64545", "#2563eb", "#15803d"][n % 3]; g.beginPath(); g.arc(0, -b / 2 + 5, 4.5, 0, 7); g.fill(); g.restore();
      });
    },
    table(g, w, h) { // boxes as in a table of the elements
      g.fillStyle = "#fbfaf5"; g.fillRect(0, 0, w, h); g.fillStyle = "#1f2937"; g.font = `700 20px ${PRINT}`; g.fillText("The elements", 20, 32);
      const names = "H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe".split(" ");
      const colors = ["#f3b0a4", "#f7d08a", "#bfe0a8", "#a9d8e6", "#c9bdea", "#f2c4dc"]; let [c, r] = [0, 0];
      names.forEach((name, n) => { if (n === 1) c = 17; if (n === 4 || n === 12) c = 12; if (n === 2 || n === 10 || n === 18 || n === 36) { r += 1; c = 0; } const [x, y] = [18 + c * 26.4, 50 + r * 44]; g.fillStyle = colors[c < 2 ? c : c < 12 ? 2 : 3 + (Math.floor(c / 2) % 3)]; g.fillRect(x, y, 24.5, 40); g.fillStyle = "#1f2937"; g.font = `700 13px ${PRINT}`; g.fillText(name, x + 4, y + 25); g.font = `8px ${PRINT}`; g.fillText(String(n + 1), x + 4, y + 10); c += 1; });
    },
    planets(g, w, h) {
      const next = chance(3); g.fillStyle = "#0d1530"; g.fillRect(0, 0, w, h); for (let n = 0; n < 160; n += 1) { g.fillStyle = `rgba(255, 255, 255, ${0.3 + next() * 0.6})`; g.fillRect(next() * w, next() * h, 1.5, 1.5); }
      g.fillStyle = "#f6b73c"; g.beginPath(); g.arc(20, 150, 66, 0, 7); g.fill();
      [[100, 7, "#b8a99a"], [120, 11, "#e0b46a"], [146, 12, "#5fa3d8"], [170, 9, "#cf6a4a"], [204, 22, "#d8a878"], [236, 15, "#d9c58c"]].forEach(([d, r, c], n) => { const a = -0.5 + n * 0.23; const [x, y] = [20 + Math.cos(a) * d * 0.98, 150 + Math.sin(a) * d * 1.0]; g.strokeStyle = "rgba(170, 190, 230, 0.3)"; g.lineWidth = 1; g.beginPath(); g.arc(20, 150, d, -1.4, 1.4); g.stroke(); g.fillStyle = c; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill(); });
      g.fillStyle = "#ffffff"; g.font = `800 34px ${PRINT}`; g.fillText("THE SKY", 22, 292); g.font = `15px ${PRINT}`; g.fillStyle = "#b9c6e6"; g.fillText("planets around our sun", 23, 316);
    },
    leaf(g, w, h) {
      g.fillStyle = "#f3efdf"; g.fillRect(0, 0, w, h); g.fillStyle = "#4d8a57"; g.beginPath(); g.moveTo(126, 34); g.bezierCurveTo(230, 90, 220, 210, 126, 262); g.bezierCurveTo(32, 210, 22, 90, 126, 34); g.fill(); g.strokeStyle = "#dcecc8"; g.lineWidth = 4; g.beginPath(); g.moveTo(126, 44); g.lineTo(126, 292); for (let n = 0; n < 6; n += 1) for (const k of [-1, 1]) { g.moveTo(126, 90 + n * 28); g.lineTo(126 + k * (62 - Math.abs(n - 2) * 9), 68 + n * 27); } g.stroke();
      g.strokeStyle = "#374151"; g.lineWidth = 1.5; [[190, 110, 236, 60], [66, 180, 16, 226], [126, 280, 190, 288]].forEach(([a, b, c, d]) => { g.beginPath(); g.moveTo(a, b); g.lineTo(c, d); g.stroke(); }); g.fillStyle = "#1f2937"; g.font = `13px ${PRINT}`; g.fillText("edge", 214, 54); g.fillText("vein", 8, 242); g.fillText("stem", 194, 293); g.font = `800 25px ${PRINT}`; g.fillText("THE LEAF", 22, 328);
    },
    chart(g, w, h) {
      g.fillStyle = "#ffffff"; g.fillRect(0, 0, w, h); g.fillStyle = "#1e3a5f"; g.fillRect(0, 0, w, 62); g.fillStyle = "#ffffff"; g.font = `700 21px ${PRINT}`; g.fillText("Read a chart", 18, 39);
      [60, 96, 74, 130, 108].forEach((v, n) => { g.fillStyle = ["#2a9d8f", "#e9c46a", "#f4a261", "#e76f51", "#457b9d"][n]; g.fillRect(28 + n * 41, 220 - v, 29, v); }); g.strokeStyle = "#334155"; g.lineWidth = 2; g.beginPath(); g.moveTo(20, 76); g.lineTo(20, 220); g.lineTo(236, 220); g.stroke();
      let from = -1.5; [["#2a9d8f", 0.45], ["#e9c46a", 0.3], ["#e76f51", 0.25]].forEach(([c, part]) => { g.fillStyle = c; g.beginPath(); g.moveTo(74, 286); g.arc(74, 286, 42, from, from + part * Math.PI * 2); g.fill(); from += part * Math.PI * 2; }); g.fillStyle = "#94a3b8"; for (let n = 0; n < 6; n += 1) g.fillRect(136, 252 + n * 13, 96 - ((n * 31) % 40), 5);
    },
    keys(g, w, h) { g.fillStyle = "#f5b942"; g.fillRect(0, 0, w, h); g.fillStyle = "#1f2937"; g.font = `800 30px ${PRINT}`; g.fillText("SAVE", 24, 56); g.fillText("YOUR WORK", 24, 92); [["Ctrl", 24, 130, 92], ["S", 132, 130, 60]].forEach(([t, x, y, a]) => { g.fillStyle = "#b9862a"; g.fillRect(x + 4, y + 6, a, 60); g.fillStyle = "#fffaf0"; g.fillRect(x, y, a, 60); g.fillStyle = "#1f2937"; g.font = `700 25px ${PRINT}`; g.fillText(t, x + 16, y + 39); }); g.font = `16px ${PRINT}`; ["Log out when you leave.", "Keep your password to yourself.", "Report what does not work."].forEach((t, n) => g.fillText(t, 24, 246 + n * 28, w - 40)); },
    waves(g, w, h) { const colors = ["#0f4c5c", "#1b6b7a", "#2a8c96", "#58b0ab", "#a5d3c4", "#f1e3c2"]; g.fillStyle = "#f8f0dc"; g.fillRect(0, 0, w, h); colors.slice().reverse().forEach((c, n) => { g.fillStyle = c; g.beginPath(); g.moveTo(0, h); g.lineTo(0, 30 + n * 52); for (let x = 0; x <= w; x += 6) g.lineTo(x, 30 + n * 52 + Math.sin(x / 34 + n * 1.2) * 17); g.lineTo(w, h); g.fill(); }); g.fillStyle = "#e07a5f"; g.beginPath(); g.arc(184, 54, 26, 0, 7); g.fill(); },
    safety(g, w, h) {
      g.fillStyle = "#ffffff"; g.fillRect(0, 0, w, h); g.fillStyle = "#1d5fa8"; g.fillRect(0, 0, w, 70); g.fillStyle = "#ffffff"; g.font = `800 25px ${PRINT}`; g.fillText("LAB SAFETY", 20, 44);
      ["Wear your goggles", "Tie back long hair", "No food or drinks", "Know the exits"].forEach((t, n) => { const y = 112 + n * 58; g.fillStyle = n === 2 ? "#c0261f" : "#1d5fa8"; g.beginPath(); g.arc(42, y, 21, 0, 7); g.fill(); g.strokeStyle = "#ffffff"; g.lineWidth = 4; g.beginPath(); if (n === 0) { g.arc(35, y, 7, 0, 7); g.moveTo(56, y); g.arc(49, y, 7, 0, 7); } else if (n === 2) { g.moveTo(32, y - 10); g.lineTo(52, y + 10); } else if (n === 1) { g.arc(42, y - 2, 9, 3.4, 6); g.moveTo(42, y); g.lineTo(42, y + 12); } else { g.moveTo(30, y); g.lineTo(53, y); g.lineTo(45, y - 8); g.moveTo(53, y); g.lineTo(45, y + 8); } g.stroke(); g.fillStyle = "#1f2937"; g.font = `600 17px ${PRINT}`; g.fillText(t, 76, y + 6, w - 90); });
    },
    read(g, w, h) { g.fillStyle = "#23405c"; g.fillRect(0, 0, w, h); ["#c0563b", "#e9b44c", "#f3ead7", "#4f8a6a", "#8a5a86", "#7fb3cf"].forEach((c, n) => { g.fillStyle = c; g.fillRect(40 + ((n * 23) % 30), 262 - n * 26, 150 + ((n * 41) % 26), 23); }); g.fillStyle = "#f3ead7"; g.font = `800 58px ${PRINT}`; g.fillText("READ", 34, 88); g.font = `17px ${PRINT}`; g.fillText("quiet hours all day", 38, 318); },
    hills(g, w, h) { const sky = g.createLinearGradient(0, 0, 0, h); sky.addColorStop(0, "#f6c9a0"); sky.addColorStop(0.6, "#f3e4cf"); g.fillStyle = sky; g.fillRect(0, 0, w, h); g.fillStyle = "#fff4e0"; g.beginPath(); g.arc(170, 92, 28, 0, 7); g.fill(); [["#a7b8b5", 150, 40, 61], ["#7a9a94", 195, 34, 47], ["#4c766d", 240, 26, 39], ["#294f49", 284, 18, 30]].forEach(([c, y, a, k], n) => { g.fillStyle = c; g.beginPath(); g.moveTo(0, h); for (let x = 0; x <= w; x += 4) g.lineTo(x, y + Math.sin(x / k + n * 2.1) * a * 0.6 + Math.sin(x / (k * 0.4) + n) * a * 0.22); g.lineTo(w, h); g.fill(); }); },
    food(g, w, h) { g.fillStyle = "#2b2622"; g.fillRect(0, 0, w, h); g.fillStyle = "#f6c453"; g.font = `800 36px ${PRINT}`; g.fillText("TODAY", 28, 60); g.fillStyle = "#f3ead7"; g.font = `20px ${HAND}`; ["Rice and dal", "Vegetable curry", "Roti", "Curd", "Fruit", "Tea and coffee"].forEach((t, n) => g.fillText(t, 30, 108 + n * 36)); g.strokeStyle = "#f6c453"; g.lineWidth = 3; g.strokeRect(10, 10, w - 20, h - 20); },
  };
  /** A canvas that is `k` times as fine as what is drawn on it. */
  function finer(canvas, wide, high, k) {
    canvas.width = wide * k;
    canvas.height = high * k;
    const g = canvas.getContext("2d", { willReadFrequently: true });
    g.scale(k, k);
    return g;
  }
  /** Draws all pictures on one canvas. */
  function sheet(canvas, k = 1) {
    const g = finer(canvas, WIDE, HIGH, k);
    for (const [name, [x, y, w, h]] of Object.entries(CELLS)) { g.save(); g.beginPath(); g.rect(x, y, w, h); g.clip(); g.translate(x, y); DRAW[name](g, w, h); g.restore(); }
    return g.getImageData(0, 0, WIDE * k, HIGH * k).data;
  }
  /** The name of the building over its door, five times as wide as high, and its tags under it. */
  function entrance(canvas, [title, tags], k) {
    const g = finer(canvas, 1280, 256, k);
    g.fillStyle = "#1c3a57"; g.fillRect(0, 0, 1280, 256); g.fillStyle = "#f6c453"; g.fillRect(0, 0, 30, 256);
    g.fillStyle = "#ffffff"; g.textAlign = "center"; g.textBaseline = "middle";
    g.font = `800 ${tags ? 128 : 150}px ${PRINT}`; g.fillText(title, 655, tags ? 100 : 134, 1150);
    if (tags) { g.fillStyle = "#cbd9e6"; g.font = `52px ${PRINT}`; g.fillText(tags, 655, 208, 1150); }
    return { data: g.getImageData(0, 0, 1280 * k, 256 * k).data, wide: 1280, high: 256, place: () => [0, 0, 1280, 256] };
  }
  /** The signs beside the doors of one floor: [[number, name]]. Two in a row, 512 by 256 each. */
  function signs(canvas, texts, k = 1) {
    if (texts[0]?.[2] === "entrance") return entrance(canvas, texts[0], k);
    const rows = Math.max(1, Math.ceil(texts.length / 4));
    const g = finer(canvas, 1024, rows * 128, k);
    texts.forEach(([number, name], n) => {
      const [x, y] = [(n % 4) * 256, Math.floor(n / 4) * 128];
      g.fillStyle = "#1c3a57"; g.fillRect(x, y, 256, 128); g.fillStyle = "#f6c453"; g.fillRect(x, y, 10, 128); g.fillStyle = "#ffffff"; g.textBaseline = "middle";
      if (name) { g.font = `800 58px ${PRINT}`; g.fillText(number, x + 28, y + 48, 216); g.font = `24px ${PRINT}`; g.fillStyle = "#cbd9e6"; g.fillText(name, x + 30, y + 98, 212); } else { g.font = `700 34px ${PRINT}`; g.fillText(number, x + 28, y + 64, 216); }
    });
    return { data: g.getImageData(0, 0, 1024 * k, rows * 128 * k).data, wide: 1024, high: rows * 128, place: (n) => [(n % 4) * 256, Math.floor(n / 4) * 128, 256, 128] };
  }
  /** Many small leaves on nothing, 256 by 256, for trees and shrubs. Grey, the colour comes from the plant. */
  function foliage(canvas, k = 1) {
    const g = finer(canvas, 256, 256, k);
    const next = chance(17);
    g.clearRect(0, 0, 256, 256);
    for (let n = 0; n < 210; n += 1) {
      const [a, far] = [next() * Math.PI * 2, Math.sqrt(next()) * 104];
      const light = Math.round(130 + (n / 210) * 95 + next() * 30);
      g.save(); g.translate(128 + Math.cos(a) * far, 128 + Math.sin(a) * far); g.rotate(a + (next() - 0.5) * 1.8); g.fillStyle = `rgb(${light}, ${light}, ${Math.round(light * 0.9)})`;
      g.beginPath(); g.moveTo(-15, 0); g.quadraticCurveTo(-2, -9 - next() * 3, 17, 0); g.quadraticCurveTo(-2, 9 + next() * 3, -15, 0); g.fill();
      g.strokeStyle = "rgba(60, 60, 50, 0.35)"; g.lineWidth = 1; g.beginPath(); g.moveTo(-14, 0); g.lineTo(15, 0); g.stroke(); g.restore();
    }
    const picture = g.getImageData(0, 0, 256 * k, 256 * k);
    for (let n = 0; n < picture.data.length; n += 4) if (!picture.data[n + 3]) picture.data.fill(150, n, n + 3); // no dark edges
    return picture.data;
  }
  return { foliage, WIDE, HIGH, CELLS, sheet, signs };
})();
