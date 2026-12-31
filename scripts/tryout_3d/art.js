/*
 * Pictures of an institution that does not exist, for the file to try the 3D view with and for the tests: Blue Kestrel University.
 * Drawn here, so nothing in it belongs to anybody else. `canvasOf(w, h)` gives a canvas.
 */
const kestrelArt = (canvasOf) => {
  const NAVY = "#17355c", SUN = "#f3a63b", SKY = "#7fb6d9", SAND = "#f4ead8";
  const FONT = "system-ui, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif";
  const draw = (w, h, how) => { const c = canvasOf(w, h); const g = c.getContext("2d"); how(g, w, h); return c; };
  /** A bird of three curves over a low sun. */
  function bird(g, x, y, s, wing = NAVY, sun = SUN) {
    g.save(); g.translate(x, y); g.scale(s, s);
    g.fillStyle = sun; g.beginPath(); g.arc(0, 12, 26, Math.PI, 0); g.fill();
    g.fillStyle = wing;
    g.beginPath(); g.moveTo(-50, -26); g.quadraticCurveTo(-18, -34, 0, -4); g.quadraticCurveTo(18, -34, 50, -26); g.quadraticCurveTo(22, -14, 6, 14); g.lineTo(0, 30); g.lineTo(-6, 14); g.quadraticCurveTo(-22, -14, -50, -26); g.fill();
    g.fillStyle = "#ffffff"; g.beginPath(); g.moveTo(-40, -25); g.quadraticCurveTo(-16, -26, 0, 2); g.quadraticCurveTo(16, -26, 40, -25); g.quadraticCurveTo(16, -20, 0, 8); g.quadraticCurveTo(-16, -20, -40, -25); g.globalAlpha = 0.22; g.fill(); g.globalAlpha = 1;
    g.restore();
  }
  const words = (g, text, x, y, size, color, weight = 700, align = "left") => { g.fillStyle = color; g.font = `${weight} ${size}px ${FONT}`; g.textAlign = align; g.textBaseline = "alphabetic"; g.fillText(text, x, y); g.textAlign = "left"; };
  const logo = draw(760, 260, (g) => { bird(g, 130, 130, 1.75); words(g, "Blue Kestrel", 250, 122, 58, NAVY, 800); words(g, "University", 250, 186, 50, "#4b6a8f", 500); });
  const hills = (g, w, h, top) => { const s = g.createLinearGradient(0, 0, 0, h); s.addColorStop(0, "#bfe0f0"); s.addColorStop(1, "#fbe9c9"); g.fillStyle = s; g.fillRect(0, 0, w, h); for (const [n, color] of [[0, "#8fb7a4"], [1, "#5f927f"], [2, "#33665c"]]) { g.fillStyle = color; g.beginPath(); g.moveTo(0, h); for (let x = 0; x <= w; x += 8) g.lineTo(x, h * (top + n * 0.11) + Math.sin(x / (90 - n * 18) + n * 2) * h * 0.045); g.lineTo(w, h); g.fill(); } };
  const river = draw(900, 600, (g, w, h) => { hills(g, w, h, 0.5); g.fillStyle = "#dff1f8"; g.beginPath(); g.moveTo(w * 0.42, h * 0.74); g.bezierCurveTo(w * 0.62, h * 0.8, w * 0.3, h * 0.88, w * 0.5, h); g.lineTo(w * 0.86, h); g.bezierCurveTo(w * 0.5, h * 0.88, w * 0.72, h * 0.8, w * 0.46, h * 0.74); g.fill(); bird(g, w * 0.7, h * 0.24, 1.1, NAVY, "rgba(243,166,59,.9)"); });
  const fair = draw(600, 840, (g, w, h) => { g.fillStyle = SUN; g.fillRect(0, 0, w, h); for (let n = 0; n < 9; n += 1) { g.fillStyle = n % 2 ? "#e98a2f" : "#f7bd66"; g.beginPath(); g.moveTo(w / 2, h * 0.62); g.arc(w / 2, h * 0.62, h, Math.PI + (n * Math.PI) / 9, Math.PI + ((n + 1) * Math.PI) / 9); g.fill(); } g.fillStyle = NAVY; g.fillRect(0, h * 0.62, w, h * 0.38); bird(g, w / 2, h * 0.4, 2.7, NAVY, "#fff4df"); words(g, "Open day", w / 2, h * 0.74, 64, "#ffffff", 800, "center"); words(g, "Walk in, look around, ask", w / 2, h * 0.81, 27, SAND, 500, "center"); words(g, "Every Saturday in March", w / 2, h * 0.9, 38, SUN, 700, "center"); });
  const reading = draw(600, 840, (g, w, h) => { g.fillStyle = "#e9f1ee"; g.fillRect(0, 0, w, h); let x = 60; for (const [n, wide] of [46, 62, 38, 70, 52, 44, 66, 40, 50].entries()) { const tall = 260 + ((n * 97) % 150); g.fillStyle = [NAVY, "#33665c", SUN, "#a4452c", SKY][n % 5]; g.fillRect(x, 560 - tall, wide - 6, tall); g.fillStyle = "rgba(255,255,255,.7)"; g.fillRect(x + 8, 560 - tall + 30, wide - 22, 10); x += wide; } g.fillStyle = "#8a6a4a"; g.fillRect(40, 560, w - 80, 18); words(g, "Read a book", 60, 670, 78, NAVY, 800); words(g, "for no reason", 60, 750, 62, "#33665c", 500); });
  const first = draw(960, 540, (g, w, h) => { const s = g.createLinearGradient(0, 0, 0, h); s.addColorStop(0, "#17355c"); s.addColorStop(1, "#4f7fa8"); g.fillStyle = s; g.fillRect(0, 0, w, h); bird(g, w / 2, h * 0.36, 2.2, "#ffffff"); words(g, "Welcome to Blue Kestrel", w / 2, h * 0.76, 58, "#ffffff", 800, "center"); });
  return { logo, river, fair, reading, first };
};
