/*
 * The same furniture as in building_furniture.js once more, finely made, for the room in which somebody stands and what is close to it: bent tubes,
 * curved seats, single books, keys, taps. The same size and place as the simple one, so nothing jumps. All of it is calculated here, no model of
 * anybody else is used. Without a browser, too.
 */
const buildingFine = (() => {
  const { Solids, moved } = buildingFurniture;
  const [OAK, WALNUT, BIRCH, STEEL, DARK, WHITE, PALE] = [0xc99c68, 0x7d5232, 0xe2cba2, 0xb4bcc4, 0x23272e, 0xf4f4f1, 0xcfd5da];
  const pick = (seed) => { let s = seed * 7919 + 17; return () => { s = (s * 16807) % 2147483647; return s / 2147483647; }; };
  /** Moved and turned a little: people do not push chairs back in line. */
  function set(s, x, z, angle, draw) {
    const from = s.points.length;
    draw(s);
    const [c, k] = [Math.cos(angle), Math.sin(angle)];
    for (const list of [s.points, s.normals]) for (let n = from; n < list.length; n += 3) { const [a, b] = [list[n], list[n + 2]]; list[n] = a * c + b * k; list[n + 2] = b * c - a * k; if (list === s.points) { list[n] += x; list[n + 2] += z; } }
  }
  const board = (s, x0, y0, z0, x1, y1, z1, color) => s.as("wood").soft(x0, y0, z0, x1, y1, z1, color, 0.006);
  const page = (s, x, y, z, color, wide = 0.21, deep = 0.29, thick = 0.004) => s.as("things").box(x - wide / 2, y, z - deep / 2, x + wide / 2, y + thick, z + deep / 2, color);
  function book(s, x, y, z, color, angle = 0) { set(s, x, z, angle, (t) => t.as("things").box(-0.075, y, -0.11, 0.075, y + 0.003, 0.11, color).box(-0.07, y + 0.003, -0.105, 0.075, y + 0.022, 0.105, 0xece5d4).box(-0.075, y + 0.022, -0.11, 0.075, y + 0.025, 0.11, color).box(-0.078, y, -0.11, -0.072, y + 0.025, 0.11, color)); }
  function pen(s, x, y, z, color) { s.as("gloss").post(x, y + 0.005, z, 0.14, 0.004, color, { axis: "z", sides: 6 }); }
  function cup(s, x, y, z, color) { s.as("gloss").post(x, y, z, 0.095, 0.036, color, { end: 0.04, sides: 16 }).post(x, y + 0.0955, z, 0.001, 0.034, 0x3a2416, { sides: 16 }).tube([[x + 0.038, y + 0.075, z], [x + 0.065, y + 0.07, z], [x + 0.062, y + 0.03, z], [x + 0.036, y + 0.025, z]], 0.005, color, { sides: 6, round: 0.02 }); }
  function laptop(s, x, y, z, turn = 0) {
    set(s, x, z, turn, (t) => {
      t.as("steel").soft(-0.165, y, -0.11, 0.165, y + 0.014, 0.11, 0x9aa1a8, 0.006);
      t.as("things").box(-0.145, y + 0.0141, -0.02, 0.145, y + 0.0155, 0.085, 0x22262c, { faces: "Y" }).box(-0.045, y + 0.0141, -0.095, 0.045, y + 0.0152, -0.035, 0x858c94, { faces: "Y" });
      for (let r = 0; r < 4; r += 1) for (let k = 0; k < 11; k += 1) t.box(-0.14 + k * 0.0257, y + 0.0155, -0.012 + r * 0.024, -0.12 + k * 0.0257, y + 0.018, 0.007 + r * 0.024, 0x3a4048, { faces: "Yz" });
      const first = t.points.length; // the lid leans back
      t.as("steel").box(-0.165, 0, 0, 0.165, 0.215, 0.007, 0x9aa1a8).as("screen").box(-0.155, 0.012, -0.001, 0.155, 0.205, 0, 0x2d6ea8, { faces: "z" });
      t.box(-0.14, 0.03, -0.002, -0.02, 0.185, -0.0015, 0xf3f6f9, { faces: "z" }).box(0.0, 0.1, -0.002, 0.14, 0.185, -0.0015, 0xdfe8f2, { faces: "z" }).box(0.0, 0.03, -0.002, 0.14, 0.09, -0.0015, 0xf2c879, { faces: "z" });
      const [c, k] = [Math.cos(0.3), Math.sin(0.3)];
      for (const list of [t.points, t.normals]) for (let n = first; n < list.length; n += 3) { const [h, d] = [list[n + 1], list[n + 2]]; list[n + 1] = h * c - d * k; list[n + 2] = d * c + h * k; if (list === t.points) { list[n + 1] += y + 0.012; list[n + 2] += 0.105; } }
    });
  }
  function monitor(s, x, y, z, wide = 0.56) { // looks towards +z
    const high = wide * 0.58;
    s.as("things").soft(x - wide / 2, y + 0.13, z - 0.02, x + wide / 2, y + 0.13 + high, z + 0.015, DARK, 0.008);
    s.as("screen").box(x - wide / 2 + 0.012, y + 0.145, z + 0.015, x + wide / 2 - 0.012, y + 0.118 + high, z + 0.0165, 0x2f6fa6, { faces: "Z" });
    s.box(x - wide * 0.44, y + 0.17, z + 0.0166, x + wide * 0.1, y + 0.09 + high, z + 0.018, 0xf4f7fa, { faces: "Z" }).box(x - wide * 0.44, y + 0.075 + high, z + 0.0181, x + wide * 0.1, y + 0.09 + high, z + 0.0182, 0x44546a, { faces: "Z" }).box(x + wide * 0.13, y + 0.2 + high * 0.35, z + 0.0166, x + wide * 0.45, y + 0.09 + high, z + 0.018, 0xe3ecf5, { faces: "Z" });
    for (let n = 0; n < 7; n += 1) s.box(x - wide * 0.41, y + 0.05 + high - n * high * 0.09, z + 0.0182, x - wide * (n % 3 ? 0.08 : 0.2), y + 0.057 + high - n * high * 0.09, z + 0.019, n % 4 ? 0x8b98a8 : 0x3567a8, { faces: "Z" });
    for (let n = 0; n < 4; n += 1) s.box(x + wide * (0.17 + n * 0.065), y + 0.22 + high * 0.35, z + 0.0182, x + wide * (0.21 + n * 0.065), y + 0.24 + high * (0.4 + ((n * 7) % 4) * 0.08), z + 0.019, 0x3f8f7a, { faces: "Z" });
    s.box(x - wide / 2 + 0.012, y + 0.145, z + 0.0166, x + wide / 2 - 0.012, y + 0.16, z + 0.018, 0x18222f, { faces: "Z" });
    s.as("steel").box(x - 0.025, y + 0.012, z - 0.045, x + 0.025, y + 0.3, z - 0.02, 0x70777f).soft(x - 0.12, y, z - 0.1, x + 0.12, y + 0.012, z + 0.08, 0x70777f, 0.005);
  }
  function keyboard(s, x, y, z) { // for somebody who sits at +z
    s.as("things").soft(x - 0.21, y, z - 0.07, x + 0.21, y + 0.014, z + 0.07, 0x2b3038, 0.004);
    for (let r = 0; r < 5; r += 1) for (let k = 0; k < 15; k += 1) s.box(x - 0.2 + k * 0.0268, y + 0.014, z - 0.06 + r * 0.0245, x - 0.179 + k * 0.0268, y + 0.019, z - 0.04 + r * 0.0245, 0x4a525c, { faces: "YZ" });
  }
  const mouse = (s, x, y, z) => { s.as("gloss").ball(x, y + 0.004, z, 0.03, 0.026, 0.052, 0x2b3038, { rows: 6, sides: 12 }); };
  const HAIR = 0.002;
  /** The front of a cupboard or drawer: a panel with a shadow line around it and a handle. */
  function front(s, x0, y0, x1, y1, z, color, handle = "side") {
    s.as([WHITE, 0xe7ecee].includes(color) ? "gloss" : "wood").box(x0 + HAIR, y0 + HAIR, z, x1 - HAIR, y1 - HAIR, z + 0.016, color, { faces: "xXyYZ" }).as("steel");
    if (handle === "top") s.tube([[(x0 + x1) / 2 - 0.06, y1 - 0.05, z + 0.016], [(x0 + x1) / 2 - 0.06, y1 - 0.05, z + 0.04], [(x0 + x1) / 2 + 0.06, y1 - 0.05, z + 0.04], [(x0 + x1) / 2 + 0.06, y1 - 0.05, z + 0.016]], 0.005, STEEL, { sides: 6, round: 0.01 });
    else { const x = handle === "left" ? x0 + 0.04 : x1 - 0.04; const y = y0 + (y1 - y0) * 0.55; s.tube([[x, y - 0.08, z + 0.016], [x, y - 0.08, z + 0.042], [x, y + 0.08, z + 0.042], [x, y + 0.08, z + 0.016]], 0.005, STEEL, { sides: 6, round: 0.01 }); }
  }
  function chair(s, color, frame = DARK) {
    s.as("steel");
    for (const k of [-1, 1]) {
      s.tube([[k * 0.195, 0.012, -0.2], [k * 0.19, 0.435, -0.185], [k * 0.19, 0.44, 0.17], [k * 0.185, 0.86, 0.245]], 0.011, frame);
      s.tube([[k * 0.19, 0.435, 0.08], [k * 0.2, 0.012, 0.225]], 0.011, frame);
      s.tube([[k * 0.193, 0.2, -0.193], [k * 0.196, 0.2, 0.17]], 0.007, frame, { sides: 6 });
    }
    s.tube([[-0.19, 0.43, 0.1], [0.19, 0.43, 0.1]], 0.009, frame, { sides: 6 }).tube([[-0.19, 0.43, -0.12], [0.19, 0.43, -0.12]], 0.009, frame, { sides: 6 });
    s.as("things");
    for (const x of [-0.195, 0.195]) for (const z of [-0.2, 0.222]) s.post(x, 0, z, 0.03, 0.015, 0x15181c, { sides: 8 });
    s.as("gloss").plate((u, v) => [(u - 0.5) * (0.42 - 0.03 * v), 0.462 - 0.022 * Math.sin(Math.PI * u) * (0.5 + v / 2) - 0.03 * Math.max(0, 0.25 - v) ** 2 * 8 + 0.01 * (2 * u - 1) ** 2, -0.21 + v * 0.42], 8, 7, 0.012, color);
    s.plate((u, v) => [(u - 0.5) * (0.4 - 0.05 * v ** 2), 0.6 + v * 0.29, 0.193 + v * 0.055 + 0.035 * (1 - (2 * u - 1) ** 2) - 0.012], 8, 5, 0.012, color);
  }
  function officeChair(s, color = 0x2a3038) {
    s.as("things");
    for (let n = 0; n < 5; n += 1) {
      const a = (n / 5) * Math.PI * 2;
      const [x, z] = [Math.sin(a), Math.cos(a)];
      s.as("steel").tube([[x * 0.03, 0.1, z * 0.03], [x * 0.16, 0.095, z * 0.16], [x * 0.28, 0.065, z * 0.28]], 0.015, 0x6d747c);
      s.as("things").post(x * 0.28 - 0.016, 0.028, z * 0.28, 0.032, 0.028, 0x16191d, { axis: "x", sides: 10 });
    }
    s.as("steel").post(0, 0.08, 0, 0.18, 0.032, 0x6d747c, { sides: 12 }).post(0, 0.26, 0, 0.17, 0.018, STEEL, { sides: 10 }).as("things").box(-0.09, 0.415, -0.12, 0.09, 0.435, 0.14, 0x16191d);
    s.as("cloth").plate((u, v) => [(u - 0.5) * 0.48, 0.47 - 0.035 * Math.max(0, 0.3 - v) ** 2 * 6 + 0.02 * (2 * u - 1) ** 2, -0.24 + v * 0.46], 9, 8, 0.045, color, { puff: 0.02 });
    s.as("things").tube([[0, 0.42, 0.1], [0, 0.44, 0.27], [0, 0.72, 0.29]], 0.018, 0x16191d);
    s.as("cloth").plate((u, v) => [(u - 0.5) * (0.45 - 0.07 * v ** 3), 0.56 + v * 0.53, 0.25 - 0.045 * Math.sin(v * Math.PI) + v * 0.04 - 0.05 * (2 * u - 1) ** 2 + 0.02], 9, 9, 0.03, color, { puff: 0.014 });
    s.as("things");
    for (const k of [-1, 1]) s.tube([[k * 0.2, 0.43, 0.02], [k * 0.285, 0.44, 0.03], [k * 0.285, 0.63, 0.02]], 0.013, 0x16191d).soft(k * 0.285 - 0.032, 0.63, -0.15, k * 0.285 + 0.032, 0.655, 0.13, 0x24282f, 0.012);
  }
  /** Square steel legs with a frame under the top. */
  function steelLegs(s, x, z0, z1, high, color = DARK) {
    s.as("steel");
    for (const k of [-1, 1]) s.box(k * x - 0.015, 0.01, z0, k * x + 0.015, high, z0 + 0.03, color, { faces: "xXzZ" }).box(k * x - 0.015, 0.01, z1 - 0.03, k * x + 0.015, high, z1, color, { faces: "xXzZ" }).box(k * x - 0.013, high - 0.04, z0, k * x + 0.013, high - 0.002, z1, color).box(k * x - 0.012, 0.1, z0 + 0.03, k * x + 0.012, 0.125, z1 - 0.03, color);
    s.box(-x, high - 0.04, z0, x, high - 0.002, z0 + 0.025, color);
  }
  const BOOKS = [0x8e2f2c, 0x2d557f, 0xc99434, 0x35694c, 0x5c4376, 0xddd4c0, 0x24324a, 0xa5562a, 0x6f7a80, 0x274a45, 0xb8a27c, 0x7c2242];
  function shelf(s, seed) {
    const next = pick(seed);
    const wood = 0x8a5c3a;
    s.as("wood");
    s.box(-0.47, 0.06, -0.012, 0.47, 2.0, 0.012, wood, { faces: "zZ" });
    for (const x of [-0.5, 0.472]) s.soft(x, 0, -0.29, x + 0.028, 2.06, 0.29, wood, 0.004);
    s.soft(-0.505, 2.04, -0.3, 0.505, 2.075, 0.3, wood, 0.006).box(-0.472, 0, -0.26, 0.472, 0.07, 0.26, 0x4f3423, { faces: "zZ" });
    for (let n = 0; n < 5; n += 1) s.box(-0.472, n * 0.39 + 0.07, -0.28, 0.472, n * 0.39 + 0.095, 0.28, wood);
    for (let n = 0; n < 5; n += 1) for (const side of [-1, 1]) {
      const y = n * 0.39 + 0.095;
      let x = -0.465;
      const end = 0.3 + next() * 0.16;
      let [color, tall, deep] = [0, 0, 0];
      let row = 0;
      while (x < end) {
        if (row <= 0) { color = BOOKS[Math.floor(next() * BOOKS.length)]; tall = 0.19 + next() * 0.11; deep = 0.13 + next() * 0.06; row = next() < 0.35 ? 3 + Math.floor(next() * 5) : 1; } // some stand there as a series
        const wide = 0.018 + next() * 0.03 * (row > 1 ? 0.3 : 1);
        const high = row > 1 ? tall : tall + (next() - 0.5) * 0.03;
        const back = 0.27 - 0.02 - next() * 0.02;
        const [z0, z1] = side > 0 ? [back - deep, back] : [-back, -back + deep];
        s.as("things").box(x, y, z0, x + wide - 0.0015, y + high, z1, color, { faces: `xX${side > 0 ? "Z" : "z"}` }).box(x + 0.002, y, z0, x + wide - 0.0035, y + high - 0.004, z1 - side * 0.004, 0xe9e1cf, { faces: "Y" });
        const face = side > 0 ? "Z" : "z";
        const at = side > 0 ? [z1, z1 + 0.0006] : [z0 - 0.0006, z0];
        s.box(x + 0.002, y + 0.02, at[0], x + wide - 0.0035, y + 0.05, at[1], 0xf1ede2, { faces: face }); // the label of the library
        if (next() < 0.6) s.box(x + 0.003, y + high * 0.62, at[0], x + wide - 0.0045, y + high * (0.7 + next() * 0.15), at[1], next() < 0.5 ? 0xd9b45c : 0xf0e8d6, { faces: face });
        x += wide;
        row -= 1;
      }
      if (next() < 0.35) { // a few lie beside them
        let h = y;
        for (let k = 0; k < 3; k += 1) { const t = 0.02 + next() * 0.02; if (x + 0.17 < 0.47) s.as("things").box(x + 0.02, h, side > 0 ? 0.06 : -0.24, x + 0.16, h + t, side > 0 ? 0.24 : -0.06, BOOKS[Math.floor(next() * BOOKS.length)]); h += t; }
      }
    }
  }
  function tap(s, x, y, z, k = 1) { s.as("steel").post(x, y, z, 0.03, 0.02, 0xd5dbe0, { sides: 12 }).tube([[x, y + 0.02, z], [x, y + 0.26, z], [x, y + 0.27, z + k * 0.13], [x, y + 0.19, z + k * 0.14]], 0.009, 0xd5dbe0, { round: 0.07 }).tube([[x + 0.012, y + 0.05, z], [x + 0.05, y + 0.07, z]], 0.005, 0xd5dbe0, { sides: 6 }); }
  /** A leaf with a fold in the middle, from its stem outwards. */
  function leaf(s, x, y, z, turn, lift, long, wide, color) {
    const [c, k] = [Math.cos(turn), Math.sin(turn)];
    s.plate((u, v) => { const w = wide * Math.sin(Math.PI * Math.min(1, v * 0.92 + 0.06)) ** 0.8 * (u - 0.5); const out = long * v * Math.cos(lift * (1 - v)); const up = long * v * Math.sin(lift) - long * 0.55 * v * v + Math.abs(u - 0.5) * wide * 0.35; return [x + c * out - k * w, y + up, z + k * out + c * w]; }, 2, 5, 0.0015, color);
  }

  const FINE = {
    chair: (s) => chair(s, 0x2b67ad), red_chair: (s) => chair(s, 0xc24d36), green_chair: (s) => chair(s, 0x3f8765), dark_chair: (s) => chair(s, 0x39424e, STEEL), office_chair: (s) => officeChair(s),
    stool(s) {
      s.as("wood").post(0, 0.62, 0, 0.035, 0.165, OAK, { sides: 24 }).as("steel");
      for (let n = 0; n < 4; n += 1) { const a = (n / 4) * Math.PI * 2 + 0.8; const [x, z] = [Math.sin(a), Math.cos(a)]; s.tube([[x * 0.1, 0.62, z * 0.1], [x * 0.19, 0, z * 0.19]], 0.011, 0x4b525a); }
      const ring = Array.from({ length: 17 }, (_, n) => [Math.sin((n / 16) * Math.PI * 2) * 0.165, 0.22, Math.cos((n / 16) * Math.PI * 2) * 0.165]);
      s.tube(ring, 0.007, 0x4b525a, { sides: 6, round: 0.01 });
    },
    desk_for_two(s) {
      board(s, -0.6, 0.705, -0.47, 0.6, 0.735, -0.03, OAK);
      steelLegs(s, 0.56, -0.44, -0.06, 0.705);
      s.as("wood").box(-0.55, 0.44, -0.435, 0.55, 0.69, -0.42, BIRCH).box(-0.54, 0.58, -0.4, 0.54, 0.592, -0.1, BIRCH); // a shelf for bags
      set(s, -0.3, -0.22, 0.08, (t) => { page(t, 0, 0.736, 0, 0xf6f7f4, 0.3, 0.21, 0.008); t.box(-0.001, 0.744, -0.1, 0.001, 0.7445, 0.1, 0xb9bdc2, { faces: "Y" }); for (let n = 0; n < 9; n += 1) t.box(-0.14, 0.7441, -0.085 + n * 0.018, -0.03 - ((n * 5) % 4) * 0.012, 0.7443, -0.082 + n * 0.018, 0x4a5f8a, { faces: "Y" }); });
      pen(s, -0.1, 0.736, -0.26, 0x2f5ea8);
      book(s, 0.34, 0.736, -0.25, 0x2f6b8f, -0.15); book(s, 0.35, 0.761, -0.25, 0xb5662f, 0.1);
      set(s, -0.3, 0.17, 0.04, FINE.chair); set(s, 0.31, 0.185, -0.06, FINE.chair); // the next row begins 0.95 m behind
    },
    exam_desk(s) {
      board(s, -0.32, 0.705, -0.45, 0.32, 0.735, -0.03, BIRCH);
      steelLegs(s, 0.28, -0.42, -0.06, 0.705);
      page(s, -0.05, 0.736, -0.22, WHITE); for (let n = 0; n < 12; n += 1) s.box(-0.14, 0.7402, -0.33 + n * 0.019, 0.02 + ((n * 3) % 4) * 0.007, 0.7404, -0.3275 + n * 0.019, 0x6a7280, { faces: "Y" });
      pen(s, 0.13, 0.736, -0.28, 0x1f2937);
      set(s, 0, 0.27, 0.04, FINE.dark_chair);
    },
    computer_desk(s) {
      s.as("gloss").soft(-0.47, 0.705, -0.5, 0.47, 0.735, 0.08, 0xe3ded2, 0.005);
      for (const x of [-0.45, 0.45]) s.box(x - 0.012, 0, -0.48, x + 0.012, 0.705, 0.04, 0xe3ded2);
      s.box(-0.44, 0.3, -0.47, 0.44, 0.7, -0.455, 0xe3ded2);
      monitor(s, 0, 0.735, -0.33); keyboard(s, -0.02, 0.736, -0.12); mouse(s, 0.27, 0.736, -0.1);
      s.as("things").soft(0.18, 0.735, -0.19, 0.37, 0.738, 0.0, 0x39424e, 0.001);
      s.soft(0.27, 0.04, -0.42, 0.43, 0.46, 0.0, 0x1c2026, 0.008).as("screen").box(0.3, 0.4, 0.0005, 0.31, 0.41, 0.0015, 0x7fd0ff, { faces: "Z" }).as("things");
      for (let n = 0; n < 8; n += 1) s.box(0.3, 0.1 + n * 0.022, 0.0005, 0.4, 0.11 + n * 0.022, 0.0015, 0x31373f, { faces: "Z" });
      s.tube([[0.1, 0.74, -0.4], [0.1, 0.6, -0.47], [0.34, 0.5, -0.44]], 0.004, 0x15181c, { sides: 5 });
      set(s, 0.02, 0.36, 0.18, (t) => officeChair(t, 0x33506e));
    },
    lecture_seat(s) {
      s.as("wood").soft(-0.273, 0.72, -0.5, 0.273, 0.745, -0.2, OAK, 0.005).box(-0.272, 0.3, -0.5, 0.272, 0.72, -0.482, 0xb98a58).as("steel").box(-0.272, 0, -0.5, -0.25, 0.72, -0.25, 0x343b44);
      s.as("cloth").plate((u, v) => [(u - 0.5) * 0.48, 0.455 - 0.03 * Math.max(0, 0.3 - v) ** 2 * 6, -0.03 + v * 0.43], 7, 6, 0.045, 0x2a5a96, { puff: 0.018 });
      s.plate((u, v) => [(u - 0.5) * 0.48, 0.52 + v * 0.42, 0.37 + v * 0.05 - 0.02 * Math.sin(v * Math.PI) - 0.02 * (2 * u - 1) ** 2], 7, 6, 0.035, 0x2a5a96, { puff: 0.014 });
      s.as("wood").plate((u, v) => [(u - 0.5) * 0.49, 0.5 + v * 0.45, 0.415 + v * 0.05 - 0.02 * (2 * u - 1) ** 2], 5, 2, 0.01, 0xb98a58);
      s.as("steel").box(-0.03, 0, 0.12, 0.03, 0.42, 0.3, 0x343b44).box(-0.06, 0, 0.08, 0.06, 0.012, 0.34, 0x343b44);
    },
    cinema_seat(s) {
      s.as("cloth").plate((u, v) => [(u - 0.5) * 0.46, 0.42 - 0.03 * Math.max(0, 0.3 - v) ** 2 * 6, -0.25 + v * 0.46], 7, 6, 0.09, 0x9a2233, { puff: 0.03 });
      s.plate((u, v) => [(u - 0.5) * 0.46, 0.44 + v * 0.58, 0.21 + v * 0.06 - 0.02 * Math.sin(v * Math.PI) - 0.02 * (2 * u - 1) ** 2], 7, 8, 0.06, 0x8c1c2c, { puff: 0.022 });
      for (const x of [-0.26, 0.26]) { s.as("things").soft(x - 0.022, 0, -0.2, x + 0.022, 0.6, 0.24, 0x26201f, 0.01); s.as("wood").soft(x - 0.03, 0.6, -0.22, x + 0.03, 0.63, 0.14, WALNUT, 0.01); }
    },
    teacher_desk(s) {
      board(s, -0.76, 0.725, -0.36, 0.76, 0.76, 0.36, WALNUT);
      s.as("wood").box(-0.72, 0.12, 0.29, 0.72, 0.725, 0.31, WALNUT).box(-0.73, 0, -0.33, -0.7, 0.725, 0.33, WALNUT).box(0.7, 0, -0.33, 0.73, 0.725, 0.33, WALNUT);
      s.box(0.3, 0.1, -0.3, 0.7, 0.725, 0.28, WALNUT, { faces: "xzy" });
      for (let n = 0; n < 3; n += 1) moved(s, 0.5, -0.3, (t) => front(t, -0.2, 0.12 + n * 0.2, 0.2, 0.31 + n * 0.2, 0, 0x8a5c3a, "top"), true);
      laptop(s, -0.12, 0.76, 0.02);
      cup(s, 0.42, 0.76, 0.12, 0xb5473a); book(s, -0.55, 0.76, 0.05, 0x35694c, 0.2); book(s, -0.55, 0.785, 0.05, 0x24324a, -0.05); page(s, 0.2, 0.761, -0.12, WHITE); pen(s, 0.32, 0.761, -0.2, 0xb91c1c);
      set(s, 0.05, -0.66, Math.PI + 0.25, (t) => officeChair(t));
    },
    office_desk(s) {
      board(s, -0.8, 0.715, -0.4, 0.8, 0.75, 0.4, OAK);
      s.as("gloss").box(0.4, 0.06, -0.36, 0.76, 0.7, 0.32, WHITE); for (const [a, b] of [[0.07, 0.36], [0.37, 0.53], [0.54, 0.695]]) moved(s, 0.58, 0.32, (t) => front(t, -0.18, a, 0.18, b, 0, WHITE, "top"));
      s.as("steel").box(-0.78, 0.01, -0.36, -0.74, 0.04, 0.36, 0x3b424a).box(-0.775, 0.04, -0.03, -0.745, 0.715, 0.03, 0x3b424a);
      monitor(s, 0, 0.75, -0.2, 0.62); keyboard(s, 0, 0.751, 0.12); mouse(s, 0.29, 0.751, 0.13);
      cup(s, -0.55, 0.75, 0.02, 0x3a6ea5); page(s, -0.42, 0.751, 0.18, WHITE); book(s, 0.6, 0.75, -0.05, 0x8e2f2c, 0.1); book(s, 0.6, 0.775, -0.05, 0xc99434, -0.1);
      s.as("things").post(-0.66, 0.75, -0.25, 0.1, 0.038, 0x2b3038, { sides: 14 }); for (let n = 0; n < 5; n += 1) s.tube([[-0.66 + (n - 2) * 0.008, 0.76, -0.25], [-0.66 + (n - 2) * 0.017, 0.92, -0.25 + ((n * 3) % 5 - 2) * 0.01]], 0.0035, [0x2563eb, 0xb91c1c, 0x111827, 0xf0b429, 0x15803d][n], { sides: 5 });
      set(s, 0.04, 0.66, -0.2, (t) => officeChair(t));
    },
    lab_bench(s) {
      s.as("gloss").soft(-1.2, 0.87, -0.6, 1.2, 0.905, 0.6, 0x2c3137, 0.006).as("gloss").box(-1.14, 0.1, -0.44, 1.14, 0.87, 0.44, WHITE).box(-1.1, 0, -0.38, 1.1, 0.1, 0.38, 0x3b424a);
      for (let n = 0; n < 4; n += 1) for (const back of [false, true]) { const x = -0.855 + n * 0.57; moved(s, back ? -x : x, back ? -0.44 : 0.44, (t) => { front(t, -0.28, 0.12, 0.28, 0.66, 0, 0xe7ecee, n % 2 ? "left" : "side"); front(t, -0.28, 0.67, 0.28, 0.86, 0, 0xe7ecee, "top"); }, back); }
      s.as("steel").box(-0.22, 0.9055, -0.16, 0.22, 0.907, 0.16, 0xc9d0d6, { faces: "Y" }).as("things").box(-0.19, 0.907, -0.13, 0.19, 0.9075, 0.13, 0x59626b, { faces: "Y" });
      tap(s, 0, 0.905, -0.2);
      for (const [x, z, color, k] of [[-0.75, 0.22, 0x59b8a8, 1], [0.86, -0.12, 0xe0a24a, 0.8], [0.55, 0.3, 0x5a7fd0, 0.9]]) s.as("glass").post(x, 0.905, z, 0.1 * k, 0.055 * k, 0xdfeef2, { end: 0.016 * k, sides: 18 }).post(x, 0.905 + 0.1 * k, z, 0.05 * k, 0.016 * k, 0xdfeef2, { sides: 14 }).as("gloss").post(x, 0.907, z, 0.045 * k, 0.052 * k, color, { end: 0.034 * k, sides: 18 }); // flasks
      for (const [x, z, h] of [[0.7, -0.28, 0.11], [-0.4, 0.4, 0.08]]) s.as("glass").post(x, 0.905, z, h, 0.035, 0xdfeef2, { sides: 18 }).as("gloss").post(x, 0.907, z, h * 0.5, 0.033, 0xa9d4ea, { sides: 18 });
      s.as("wood").box(0.35, 0.95, -0.42, 0.6, 0.96, -0.36, OAK).box(0.35, 0.905, -0.42, 0.6, 0.915, -0.36, OAK).box(0.35, 0.905, -0.42, 0.36, 0.96, -0.36, OAK).box(0.59, 0.905, -0.42, 0.6, 0.96, -0.36, OAK);
      for (let n = 0; n < 5; n += 1) s.as("glass").post(0.39 + n * 0.042, 0.916, -0.39, 0.13, 0.009, 0xdfeef2, { sides: 10 }).as("gloss").post(0.39 + n * 0.042, 0.918, -0.39, 0.035 + ((n * 3) % 4) * 0.014, 0.0075, [0xd64545, 0xe0a24a, 0x59b8a8, 0x5a7fd0, 0x8a5a86][n], { sides: 10 });
      for (const [x, z, turn] of [[-0.8, -0.3, 0], [0.95, 0.3, Math.PI]]) set(s, x, z, turn, (t) => { // a microscope
        t.as("things").soft(-0.07, 0.905, -0.1, 0.07, 0.93, 0.1, DARK, 0.01).as("gloss").tube([[0, 0.93, 0.07], [0, 1.1, 0.075], [0, 1.2, 0.02]], 0.018, WHITE).as("things").box(-0.055, 1.0, -0.075, 0.055, 1.01, 0.05, DARK);
        t.as("gloss").tube([[0, 1.05, -0.02], [0, 1.22, -0.02]], 0.022, WHITE, { sides: 10 }).tube([[0, 1.21, -0.02], [0, 1.31, -0.09]], 0.014, DARK, { sides: 10 }).as("steel").tube([[0, 1.015, -0.02], [0, 1.06, -0.02]], 0.009, STEEL, { sides: 8 }).post(-0.05, 1.0, 0.07, 0.1, 0.018, DARK, { axis: "x", sides: 12 });
      });
      page(s, -0.15, 0.906, 0.42, WHITE); pen(s, 0.02, 0.906, 0.36, 0x2f5ea8);
      for (const x of [-0.6, 0.6]) for (const z of [-0.85, 0.85]) moved(s, x + (z > 0 ? 0.05 : -0.04), z, FINE.stool);
    },
    lab_cupboard(s) {
      s.as("gloss").box(-0.6, 0.08, -0.3, 0.6, 0.9, 0.28, WHITE).box(-0.57, 0, -0.28, 0.57, 0.08, 0.22, 0x3b424a).as("gloss").soft(-0.61, 0.9, -0.3, 0.61, 0.935, 0.32, 0x2c3137, 0.006);
      for (const [a, b, k] of [[-0.6, 0, "side"], [0, 0.6, "left"]]) front(s, a, 0.09, b, 0.89, 0.28, 0xe7ecee, k);
      s.as("gloss").box(-0.6, 0.935, -0.3, 0.6, 2.1, -0.28, PALE).box(-0.6, 2.08, -0.3, 0.6, 2.1, 0.05, WHITE); for (const y of [1.35, 1.72]) s.box(-0.58, y, -0.28, 0.58, y + 0.018, 0.03, WHITE); for (const x of [-0.6, 0.58]) s.box(x, 1.3, -0.3, x + 0.02, 2.1, 0.05, WHITE);
      const next = pick(5);
      for (const y of [0.935, 1.368, 1.738]) for (let x = -0.5; x < 0.52; x += 0.09 + next() * 0.06) { const [h, r] = [0.1 + next() * 0.12, 0.022 + next() * 0.018]; s.as(next() < 0.5 ? "glass" : "gloss").post(x, y, -0.14 + next() * 0.06, h, r, [0x8a5a2c, 0xdfeef2, 0xf4f4f1, 0x3a7d9c, 0xd9d2b0][Math.floor(next() * 5)], { sides: 12 }).as("things").post(x, y + h, -0.13, 0.02, r * 0.55, 0x2b3038, { sides: 10 }); }
    },
    shelf: (s) => shelf(s, 3), shelf_2: (s) => shelf(s, 8), shelf_3: (s) => shelf(s, 21),
    round_table(s) {
      s.as("wood").post(0, 0.705, 0, 0.03, 0.55, BIRCH, { sides: 40 }).as("steel").post(0, 0.02, 0, 0.685, 0.035, 0x4b525a, { sides: 14 }).post(0, 0, 0, 0.02, 0.3, 0x4b525a, { sides: 28 });
      laptop(s, 0.02, 0.735, -0.22, Math.PI); cup(s, -0.25, 0.735, 0.12, 0xf0b429); page(s, 0.12, 0.736, 0.27, WHITE); book(s, -0.12, 0.736, 0.33, 0x5c4376, 0.4);
      for (const [x, z, a] of [[0, 0.78, 0.1], [0, -0.78, Math.PI - 0.15], [0.78, 0, Math.PI / 2 + 0.1], [-0.78, 0, -Math.PI / 2 + 0.12]]) set(s, x, z, a, FINE.green_chair);
    },
    reading_table(s) {
      board(s, -1.0, 0.705, -0.5, 1.0, 0.74, 0.5, OAK);
      s.as("wood"); for (const x of [-0.94, 0.94]) for (const z of [-0.44, 0.44]) s.soft(x - 0.03, 0, z - 0.03, x + 0.03, 0.705, z + 0.03, WALNUT, 0.006);
      for (const z of [-0.44, 0.44]) s.box(-0.92, 0.62, z - 0.012, 0.92, 0.705, z + 0.012, WALNUT); for (const x of [-0.94, 0.94]) s.box(x - 0.012, 0.62, -0.42, x + 0.012, 0.705, 0.42, WALNUT);
      for (const x of [-0.5, 0.5]) { // reading lamps of brass with green shades
        s.as("steel").post(x, 0.74, 0, 0.015, 0.07, 0xb8924a, { sides: 20 }).post(x, 0.755, 0, 0.27, 0.008, 0xb8924a, { sides: 10 });
        s.as("gloss").plate((u, v) => { const a = (v - 0.5) * 2.5; return [x - 0.17 + u * 0.34, 1.02 + Math.cos(a) * 0.075, Math.sin(a) * 0.075]; }, 1, 10, 0.004, 0x1f6148).as("screen").post(x - 0.14, 1.045, 0, 0.28, 0.014, 0xfff1cf, { axis: "x", sides: 10 });
      }
      set(s, -0.62, 0.24, 0.1, (t) => { page(t, 0, 0.741, 0, 0xf6f1e4, 0.3, 0.2, 0.014); for (const k of [-1, 1]) for (let n = 0; n < 9; n += 1) t.box(k * 0.075 - 0.055, 0.7551, -0.08 + n * 0.018, k * 0.075 + 0.055 - ((n * 3) % 4) * 0.008, 0.7553, -0.077 + n * 0.018, 0x8a8a86, { faces: "Y" }); t.box(-0.001, 0.755, -0.1, 0.001, 0.7556, 0.1, 0x9a958a, { faces: "Y" }); });
      book(s, 0.68, 0.74, -0.28, 0x8e2f2c, 0.3); book(s, 0.67, 0.765, -0.28, 0x2d557f, 0.15); book(s, 0.68, 0.79, -0.29, 0xc99434, 0.4); laptop(s, 0.05, 0.74, 0.27, Math.PI + 0.05 - Math.PI); page(s, 0.35, 0.741, 0.28, WHITE); pen(s, 0.5, 0.741, 0.22, 0x1f2937); page(s, -0.1, 0.741, -0.28, 0xf6f1e4);
      const lean = [0.1, -0.06, 0.16, 0.05, -0.14, 0.08];
      [-0.66, 0, 0.66].forEach((x, n) => { set(s, x + lean[n] * 0.2, 0.72 + Math.abs(lean[n]) * 0.4, lean[n], FINE.dark_chair); set(s, x, -0.72 - Math.abs(lean[n + 3]) * 0.4, Math.PI + lean[n + 3], FINE.dark_chair); });
    },
    canteen_table(s) {
      s.as("gloss").soft(-0.6, 0.715, -0.4, 0.6, 0.75, 0.4, WHITE, 0.01).as("steel").post(0, 0.03, 0, 0.685, 0.035, STEEL, { sides: 14 }).soft(-0.32, 0, -0.27, 0.32, 0.03, 0.27, 0x8b939b, 0.01);
      for (const [x, z, a] of [[-0.29, 0.18, 0.05], [0.3, -0.19, Math.PI - 0.06]]) set(s, x, z, a, (t) => {
        t.as("steel").soft(-0.18, 0.75, -0.13, 0.18, 0.757, 0.13, 0xc9d0d6, 0.004); // a steel tray with its bowls
        for (const [bx, bz, color] of [[-0.11, -0.06, 0xd9a441], [0, -0.06, 0x6b8f3a], [0.11, -0.06, 0xf3ecd8]]) t.as("steel").post(bx, 0.757, bz, 0.028, 0.034, 0xd5dbe0, { end: 0.045, sides: 18 }).as("things").post(bx, 0.7835, bz, 0.0022, 0.042, color, { sides: 18 });
        t.as("things").post(-0.07, 0.757, 0.06, 0.008, 0.055, 0xdcb47a, { sides: 18 }).ball(0.08, 0.76, 0.055, 0.06, 0.035, 0.045, 0xfaf6ea, { rows: 5, sides: 12, rough: 0.08 });
      });
      for (const [x, z] of [[0.05, 0.22], [-0.03, -0.24]]) s.as("steel").post(x, 0.75, z, 0.1, 0.03, 0xd5dbe0, { end: 0.034, sides: 16 });
      s.as("glass").post(0.02, 0.75, 0, 0.17, 0.045, 0xdfeef2, { sides: 18 }).as("gloss").post(0.02, 0.752, 0, 0.12, 0.042, 0xb9dcec, { sides: 18 });
      for (const [x, z, a] of [[-0.3, 0.62, 0.08], [0.32, 0.6, -0.2], [-0.3, -0.6, Math.PI + 0.1], [0.3, -0.64, Math.PI - 0.12]]) set(s, x, z, a, FINE.red_chair);
    },
    counter(s) {
      s.as("wood").box(-0.6, 0.08, -0.28, 0.6, 0.94, 0.28, 0x9a5a34).as("steel").box(-0.6, 0, -0.24, 0.6, 0.08, 0.24, 0x59626b).soft(-0.605, 0.94, -0.34, 0.605, 0.98, 0.36, 0xc9d0d6, 0.008);
      for (let n = 0; n < 6; n += 1) s.as("wood").box(-0.597 + n * 0.2, 0.1, 0.28, -0.403 + n * 0.2, 0.92, 0.292, n % 2 ? 0xa9683f : 0xb5744a);
      s.as("glass").plate((u, v) => { const a = v * 1.2; return [-0.58 + u * 1.16, 0.98 + Math.sin(a) * 0.4, 0.24 - (1 - Math.cos(a)) * 0.35]; }, 1, 8, 0.006, 0xd6eaf0).as("steel"); for (const x of [-0.58, 0.58]) s.tube([[x, 0.98, 0.2], [x, 1.33, 0.02], [x, 1.33, -0.2], [x, 0.98, -0.24]], 0.008, 0xc9d0d6);
      for (const [x, color] of [[-0.38, 0xd9a441], [0, 0x7c9238], [0.38, 0xb5532f]]) s.as("steel").box(x - 0.17, 0.98, -0.26, x + 0.17, 1.03, 0.1, 0xb4bcc4).as("things").sheet([x - 0.15, 1.031, -0.24], [0.3, 0, 0], [0, 0, 0.32], 6, 6, [0, 1, 0], color, (p) => [p[0], p[2]], (p) => { const k = 0.75 + 0.35 * Math.abs(Math.sin(p[0] * 61) * Math.cos(p[2] * 47)); return [k, k, k]; }).as("steel").tube([[x + 0.05, 1.04, -0.05], [x + 0.12, 1.12, -0.28]], 0.006, 0xd5dbe0, { sides: 6 });
      s.as("steel").tube([[-0.6, 0.86, 0.42], [0.6, 0.86, 0.42]], 0.016, 0xd5dbe0, { sides: 10 }).tube([[0, 0.86, 0.42], [0, 0.86, 0.28]], 0.01, 0xd5dbe0);
    },
    bed(s) {
      s.as("steel"); // an iron bed as in a hostel
      for (const [z, high] of [[-1.0, 0.92], [0.97, 0.62]]) { s.tube([[-0.45, 0, z], [-0.45, high, z], [0.45, high, z], [0.45, 0, z]], 0.018, 0x3f4a55, { sides: 10, round: 0.1 }); for (let n = 1; n < 6; n += 1) s.tube([[-0.45 + n * 0.15, 0.3, z], [-0.45 + n * 0.15, high, z]], 0.008, 0x3f4a55, { sides: 6 }); s.tube([[-0.45, 0.3, z], [0.45, 0.3, z]], 0.012, 0x3f4a55); }
      for (const x of [-0.45, 0.45]) s.box(x - 0.015, 0.27, -1.0, x + 0.015, 0.32, 0.97, 0x3f4a55);
      s.as("cloth").soft(-0.44, 0.32, -0.96, 0.44, 0.47, 0.94, 0xf1efe9, 0.05);
      s.plate((u, v) => { const w = (u - 0.5) * 1.04; const over = Math.max(0, Math.abs(w) - 0.4); return [Math.sign(w) * Math.min(Math.abs(w), 0.44 + over * 0.2), 0.505 - over * 1.6 + 0.008 * Math.sin(v * 23 + u * 9) * (1 - Math.abs(u - 0.5)), -0.32 + v * 1.27]; }, 14, 14, 0.028, 0x3a7a9f, { puff: 0.006 });
      s.plate((u, v) => { const w = (u - 0.5) * 1.02; const over = Math.max(0, Math.abs(w) - 0.4); return [Math.sign(w) * Math.min(Math.abs(w), 0.445 + over * 0.2), 0.522 - over * 1.6, -0.34 + v * 0.18]; }, 14, 2, 0.02, 0xf4f4f1);
      s.plate((u, v) => [(u - 0.5) * 0.62, 0.54 - 0.03 * (2 * u - 1) ** 2 + 0.01 * Math.sin(u * 14), -0.92 + v * 0.38], 10, 8, 0.03, WHITE, { puff: 0.05 });
      s.as("things").box(-0.3, 0.02, -0.4, 0.25, 0.2, 0.1, 0x7a3b34).as("steel").tube([[-0.1, 0.2, 0.09], [-0.1, 0.23, 0.09], [0.05, 0.23, 0.09], [0.05, 0.2, 0.09]], 0.006, DARK, { round: 0.02 }); // a trunk under it
    },
    double_bed(s) {
      s.as("wood").soft(-0.84, 0.1, -1.0, 0.84, 0.3, 1.02, WALNUT, 0.01).as("cloth"); for (const x of [-0.475, 0.475]) s.soft(x - 0.47, 0.1, -1.08, x + 0.47, 1.15, -1.0, 0x6d5a4d, 0.03);
      s.soft(-0.8, 0.3, -0.98, 0.8, 0.52, 1.0, WHITE, 0.05);
      s.plate((u, v) => { const w = (u - 0.5) * 2.0; const over = Math.max(0, Math.abs(w) - 0.76); return [Math.sign(w) * Math.min(Math.abs(w), 0.82 + over * 0.12), 0.565 - over * 1.35 + 0.01 * Math.sin(v * 19 + u * 11), -0.35 + v * 1.38]; }, 20, 14, 0.04, 0x86566a, { puff: 0.01 });
      for (const x of [-0.4, 0.4]) { s.plate((u, v) => [x + (u - 0.5) * 0.68, 0.58 + v * 0.02, -0.95 + v * 0.42], 10, 8, 0.03, WHITE, { puff: 0.06 }); s.plate((u, v) => [x + (u - 0.5) * 0.42, 0.66 + v * 0.22, -0.62 - v * 0.2], 8, 6, 0.03, 0xc9a86a, { puff: 0.045 }); }
      for (const x of [-1.1, 1.1]) { s.as("wood").soft(x - 0.2, 0.04, -1.0, x + 0.2, 0.45, -0.62, OAK, 0.008); moved(s, x, -0.62, (t) => { front(t, -0.19, 0.06, 0.19, 0.24, 0, OAK, "top"); front(t, -0.19, 0.25, 0.19, 0.44, 0, OAK, "top"); }); s.as("gloss").post(x, 0.45, -0.8, 0.18, 0.06, 0x35694c, { end: 0.03, sides: 18 }).as("screen").post(x, 0.64, -0.8, 0.18, 0.13, 0xffe9c0, { end: 0.09, sides: 24 }); }
    },
    wardrobe(s) {
      s.as("wood").box(-0.5, 0.06, -0.3, 0.5, 1.98, 0.28, OAK).box(-0.48, 0, -0.28, 0.48, 0.06, 0.24, 0x5a3c26).soft(-0.515, 1.98, -0.3, 0.515, 2.01, 0.31, OAK, 0.006);
      front(s, -0.5, 0.07, 0, 1.97, 0.28, OAK, "side"); front(s, 0, 0.07, 0.5, 1.97, 0.28, OAK, "left");
      s.as("things").box(-0.3, 2.01, -0.2, 0.25, 2.27, 0.16, 0x3a5a7a);
    },
    study_desk(s) {
      board(s, -0.5, 0.715, -0.28, 0.5, 0.745, 0.28, OAK);
      s.as("wood").box(-0.5, 0, -0.27, -0.475, 0.715, 0.27, OAK).box(0.18, 0.06, -0.27, 0.5, 0.71, 0.25, OAK); for (let n = 0; n < 3; n += 1) moved(s, 0.34, 0.25, (t) => front(t, -0.16, 0.08 + n * 0.21, 0.16, 0.285 + n * 0.21, 0, BIRCH, "top"));
      laptop(s, -0.12, 0.745, 0.0, Math.PI); [0x8e2f2c, 0x2d557f, 0xc99434, 0x35694c, 0x5c4376, 0x24324a].forEach((color, n) => s.as("things").box(0.2 + n * 0.035, 0.745, -0.25, 0.232 + n * 0.035, 0.94 + ((n * 7) % 5) * 0.012, -0.09, color));
      s.as("steel").post(-0.38, 0.745, -0.17, 0.015, 0.06, DARK, { sides: 18 }).tube([[-0.38, 0.76, -0.17], [-0.42, 1.0, -0.2], [-0.33, 1.14, -0.08]], 0.007, DARK).as("gloss").post(-0.33, 1.06, -0.07, 0.08, 0.06, 0xd8a13a, { end: 0.02, sides: 18 }); cup(s, 0.12, 0.745, 0.12, 0x35694c);
      set(s, -0.12, 0.48, 0.15, FINE.dark_chair);
    },
    sofa(s) {
      const color = 0x486784;
      s.as("cloth").soft(-0.92, 0.1, -0.36, 0.92, 0.28, 0.38, 0x3f5a74, 0.03);
      for (const x of [-0.44, 0.44]) { s.plate((u, v) => [x + (u - 0.5) * 0.86, 0.35, -0.4 + v * 0.6], 10, 8, 0.09, color, { puff: 0.03 }); s.plate((u, v) => [x + (u - 0.5) * 0.86, 0.42 + v * 0.43, 0.2 + v * 0.1], 10, 8, 0.1, color, { puff: 0.035 }); }
      for (const x of [-0.95, 0.95]) s.soft(x - 0.1, 0.1, -0.4, x + 0.1, 0.6, 0.4, 0x3f5a74, 0.045);
      s.soft(-0.88, 0.1, 0.32, 0.88, 0.8, 0.41, 0x3f5a74, 0.03);
      s.plate((u, v) => [-0.66 + (u - 0.5) * 0.4, 0.43 + v * 0.36, 0.0 + v * 0.14], 8, 8, 0.03, 0xd8a13a, { puff: 0.055 });
      s.as("wood"); for (const x of [-0.85, 0.85]) for (const z of [-0.3, 0.32]) s.post(x, 0, z, 0.1, 0.018, WALNUT, { end: 0.026, sides: 10 });
    },
    low_table(s) { board(s, -0.5, 0.37, -0.3, 0.5, 0.4, 0.3, WALNUT); for (const x of [-0.44, 0.44]) for (const z of [-0.24, 0.24]) s.post(x, 0, z, 0.37, 0.014, WALNUT, { end: 0.022, sides: 10 }); book(s, -0.15, 0.4, 0, 0xa5562a, 0.2); cup(s, 0.2, 0.4, 0.05, WHITE); },
    plant(s) {
      s.as("gloss").post(0, 0, 0, 0.36, 0.13, 0xe9e4da, { end: 0.18, sides: 28 }).post(0, 0.36, 0, 0.012, 0.187, 0xe9e4da, { sides: 28 }).as("things").post(0, 0.3725, 0, 0.001, 0.17, 0x3b2a1e, { sides: 20 });
      const next = pick(4);
      s.as("leaves");
      for (let n = 0; n < 34; n += 1) { const a = n * 2.39996; const h = 0.42 + (n / 34) * 0.62; leaf(s, Math.cos(a) * 0.03, h, Math.sin(a) * 0.03, a, 1.15 - (n / 34) * -0.2 + next() * 0.15, 0.24 + next() * 0.12, 0.08 + next() * 0.04, [0x4f7d3a, 0x5f8f45, 0x3f6d33, 0x6f9a4c][n % 4]); }
      s.as("things"); for (const [x, z] of [[0, 0], [0.03, 0.02], [-0.03, 0.01]]) s.tube([[x, 0.36, z], [x * 1.5, 1.0, z * 1.5]], 0.008, 0x6a5a3a, { sides: 6 });
    },
    bench(s) { s.as("wood"); for (let n = 0; n < 4; n += 1) s.soft(-0.75, 0.425, -0.2 + n * 0.102, 0.75, 0.455, -0.106 + n * 0.102, OAK, 0.008); s.as("steel"); for (const x of [-0.6, 0.6]) s.tube([[x, 0.01, -0.18], [x, 0.415, -0.16], [x, 0.415, 0.16], [x, 0.01, 0.18]], 0.014, 0x343b44, { sides: 8 }); s.tube([[-0.6, 0.4, 0], [0.6, 0.4, 0]], 0.012, 0x343b44); },
    treadmill(s) {
      s.as("things").soft(-0.4, 0.05, -0.85, 0.4, 0.17, 0.85, 0x2b3038, 0.03).box(-0.27, 0.17, -0.6, 0.27, 0.178, 0.82, 0x101317); for (let z = -0.5; z < 0.8; z += 0.3) s.box(-0.27, 0.1781, z, 0.27, 0.1785, z + 0.01, 0x3b424a, { faces: "Y" });
      s.as("steel"); for (const k of [-1, 1]) s.tube([[k * 0.36, 0.15, -0.72], [k * 0.36, 1.12, -0.62], [k * 0.35, 1.1, -0.1]], 0.022, 0x9aa3ad, { sides: 10, round: 0.1 });
      s.as("things").soft(-0.37, 1.1, -0.74, 0.37, 1.4, -0.62, 0x2b3038, 0.03).as("screen").box(-0.17, 1.16, -0.6195, 0.17, 1.35, -0.6185, 0x1d6f8f, { faces: "Z" }).box(-0.15, 1.18, -0.6184, 0.0, 1.26, -0.618, 0x7fe0c0, { faces: "Z" }).box(0.03, 1.22, -0.6184, 0.15, 1.33, -0.618, 0xf0b429, { faces: "Z" });
    },
    server_rack(s) {
      s.as("things").box(-0.3, 0.03, -0.45, 0.3, 2.05, 0.43, 0x1a1e24).as("steel"); for (const x of [-0.29, 0.27]) s.box(x, 0.05, 0.43, x + 0.02, 2.03, 0.455, 0x3b424a);
      const next = pick(9);
      for (let y = 0.1; y < 1.95; y += 0.049) { const kind = next(); s.as(kind < 0.4 ? "steel" : "things").box(-0.268, y, 0.43, 0.268, y + 0.044, 0.448, kind < 0.4 ? 0x7a828b : 0x2b3038); if (kind > 0.75) for (let n = 0; n < 12; n += 1) s.as("screen").box(-0.24 + n * 0.028, y + 0.008, 0.4485, -0.222 + n * 0.028, y + 0.012, 0.449, next() < 0.7 ? 0x4ade80 : 0x2b3038, { faces: "Z" }).as("things").box(-0.24 + n * 0.028, y + 0.016, 0.4485, -0.22 + n * 0.028, y + 0.034, 0.449, 0x0c0f13, { faces: "Z" }); else s.as("screen").box(0.2, y + 0.018, 0.4485, 0.208, y + 0.026, 0.449, 0x4ade80, { faces: "Z" }).box(0.22, y + 0.018, 0.4485, 0.228, y + 0.026, 0.449, next() < 0.5 ? 0x4aa3ff : 0xf0b429, { faces: "Z" }); }
      for (let n = 0; n < 7; n += 1) s.as("gloss").tube([[-0.2 + n * 0.05, 0.4 + n * 0.17, 0.45], [-0.24 + n * 0.05, 0.36 + n * 0.17, 0.475], [0.27, 0.5 + n * 0.12, 0.47], [0.275, 0.2, 0.47]], 0.0035, [0x2563eb, 0xf0b429, 0x4ade80, 0xd64545][n % 4], { sides: 5 });
    },
    toilet(s) {
      cubicle(s, true);
      s.as("gloss").plate((u, v) => { const a = u * Math.PI * 2; const r = 0.1 + 0.09 * Math.max(0, v) ** 1.6; return [Math.sin(a) * r, 0.02 + v * 0.36, -0.2 + Math.cos(a) * r * 1.35 + (1 - v) * -0.05]; }, 24, 8, 0.012, WHITE);
      s.plate((u, v) => { const a = u * Math.PI * 2; const r = 0.13 + v * 0.065; return [Math.sin(a) * r, 0.4, -0.2 + Math.cos(a) * r * 1.35]; }, 24, 2, 0.02, 0xfafafa).as("things").post(0, 0.25, -0.2, 0.002, 0.13, 0xb9dcec, { sides: 18 });
      s.as("gloss").soft(-0.2, 0.42, -0.72, 0.2, 0.8, -0.54, WHITE, 0.03).soft(-0.21, 0.8, -0.73, 0.21, 0.835, -0.53, WHITE, 0.012).as("steel").post(0, 0.835, -0.63, 0.008, 0.025, 0xd5dbe0, { sides: 14 });
      s.as("things").post(0.36, 0.7, -0.3, 0.11, 0.05, 0xf6f6f2, { axis: "x", sides: 18 }).as("steel").tube([[0.455, 0.72, -0.3], [0.35, 0.7, -0.3]], 0.006, STEEL).as("steel").tube([[-0.42, 0.5, -0.6], [-0.42, 0.62, -0.6], [-0.4, 0.62, -0.5]], 0.008, 0xd5dbe0); // paper, and the hand shower that is usual here
    },
    basin(s) {
      s.as("gloss").soft(-0.42, 0.8, -0.26, 0.42, 0.835, 0.24, 0x3d444c, 0.008);
      s.plate((u, v) => { const a = u * Math.PI * 2; const r = 0.06 + 0.94 * Math.max(0, v) ** 0.6; return [Math.sin(a) * 0.23 * r, 0.78 + 0.1 * Math.max(0, v) ** 1.8, 0.0 + Math.cos(a) * 0.17 * r]; }, 28, 8, 0.012, WHITE);
      tap(s, 0, 0.835, -0.21); s.as("steel").post(0, 0.782, 0, 0.004, 0.02, 0x9aa3ad, { sides: 14 }).tube([[0, 0.78, 0], [0, 0.55, 0], [0, 0.52, -0.1], [0, 0.55, -0.22]], 0.017, 0xc9d0d6);
      s.as("mirror").box(-0.35, 1.13, -0.245, 0.35, 1.93, -0.242, 0xeef4f6, { faces: "Z" }).as("steel").box(-0.365, 1.115, -0.25, 0.365, 1.945, -0.246, 0x8b939b, { faces: "xXyYZ" });
      s.as("gloss").post(0.32, 0.835, -0.14, 0.13, 0.03, 0xe8b7a0, { sides: 14 }).post(0.32, 0.965, -0.14, 0.035, 0.009, WHITE, { sides: 8 });
    },
    reception(s) {
      s.as("wood").soft(-1.1, 0, -0.35, 1.1, 1.05, 0.2, WALNUT, 0.008); for (let n = 0; n < 22; n += 1) s.box(-1.08 + n * 0.0985, 0.1, 0.2, -1.02 + n * 0.0985, 0.98, 0.222, 0xb98a58); // slats in front
      s.as("gloss").soft(-1.15, 1.05, -0.4, 1.15, 1.09, 0.27, 0xece8de, 0.01).as("things").box(-1.08, 0, 0.2, 1.08, 0.08, 0.21, 0x2b3038);
      moved(s, -0.25, -0.12, (t) => monitor(t, 0, 1.09, 0, 0.5), true); s.as("leaves"); for (let n = 0; n < 9; n += 1) leaf(s, 0.9, 1.2, -0.05, n * 0.7, 1.2, 0.16, 0.05, 0x4f7d3a); s.as("gloss").post(0.9, 1.09, -0.05, 0.11, 0.04, WHITE, { end: 0.055, sides: 18 }); page(s, 0.35, 1.091, 0.05, WHITE); book(s, 0.6, 1.09, 0.02, 0x2d557f, 0.1);
      set(s, 0, -0.78, Math.PI + 0.2, (t) => officeChair(t));
    },
    lectern(s) { s.as("wood").soft(-0.28, 0.06, -0.2, 0.28, 1.05, 0.2, WALNUT, 0.008).soft(-0.33, 0, -0.25, 0.33, 0.06, 0.25, 0x5c3a24, 0.008).plate((u, v) => [(u - 0.5) * 0.66, 1.06 + v * 0.14, -0.26 + v * 0.5], 1, 1, 0.025, WALNUT); page(s, 0, 1.14, -0.02, WHITE, 0.2, 0.2); s.as("things").tube([[0.2, 1.1, 0.2], [0.2, 1.32, 0.18], [0.14, 1.42, 0.02]], 0.006, DARK).ball(0.135, 1.43, 0.0, 0.017, 0.017, 0.025, 0x15181c, { rows: 6, sides: 10 }).as("steel").box(-0.12, 0.55, 0.2, 0.12, 0.79, 0.206, 0xc9a24a); },
    store_shelf(s) {
      s.as("steel"); for (const x of [-0.57, 0.57]) for (const z of [-0.22, 0.22]) s.box(x - 0.018, 0, z - 0.018, x + 0.018, 2.05, z + 0.018, 0x3f6f9e, { faces: "xXzZ" });
      for (const y of [0.15, 0.75, 1.35, 1.95]) s.box(-0.6, y, -0.25, 0.6, y + 0.03, 0.25, 0xaab2ba);
      const next = pick(12);
      for (const y of [0.18, 0.78, 1.38]) for (let x = -0.56; x < 0.42;) { const [w, h, d] = [0.18 + next() * 0.22, 0.18 + next() * 0.26, 0.3 + next() * 0.12]; if (x + w > 0.57) break; const color = [0xc49a6c, 0xb58a5c, 0xd3ac7f, 0x4f7f9e][Math.floor(next() * 4)]; s.as("cloth").box(x, y, -d / 2, x + w, y + h, d / 2, color).as("things").box(x + w / 2 - 0.025, y + 0.001, -d / 2 - 0.001, x + w / 2 + 0.025, y + h + 0.001, d / 2 + 0.001, 0xddc9a6, { faces: "YzZ" }).box(x + w * 0.1, y + h * 0.2, d / 2 + 0.0015, x + w * 0.4, y + h * 0.45, d / 2 + 0.002, WHITE, { faces: "Z" }); x += w + 0.02 + next() * 0.06; }
    },
  };
  // On the walls and under the ceiling. Those on a wall look towards -z, the wall is at z = 0; `high` in decorate() is where their y = 0 is.
  Object.assign(FINE, {
    clock(s) { s.as("gloss").post(0, 0, -0.035, 0.035, 0.16, 0x23272e, { axis: "z", sides: 32 }).as("things").post(0, 0, -0.0362, 0.001, 0.146, WHITE, { axis: "z", sides: 32 }); for (let n = 0; n < 12; n += 1) { const a = (n / 12) * Math.PI * 2; s.box(Math.sin(a) * 0.125 - 0.004, Math.cos(a) * 0.125 - 0.004, -0.0374, Math.sin(a) * 0.125 + 0.004, Math.cos(a) * 0.125 + 0.004, -0.0365, 0x23272e, { faces: "z" }); } s.tube([[0, 0, -0.039], [0.05, 0.05, -0.039]], 0.004, 0x23272e, { sides: 4 }).tube([[0, 0, -0.04], [-0.095, 0.045, -0.04]], 0.003, 0x23272e, { sides: 4 }); },
    fan(s) {
      s.as("steel").post(0, -0.34, 0, 0.34, 0.012, 0xded7c8, { sides: 10 }).as("gloss").post(0, -0.06, 0, 0.06, 0.05, 0xe9e2d2, { end: 0.07, sides: 18 }).post(0, -0.44, 0, 0.1, 0.1, 0xe9e2d2, { end: 0.075, sides: 24 }).post(0, -0.46, 0, 0.02, 0.06, 0xb8924a, { end: 0.1, sides: 24 });
      for (let n = 0; n < 3; n += 1) set(s, 0, 0, (n / 3) * Math.PI * 2 + 0.4, (t) => t.plate((u, v) => [(u - 0.5) * (0.11 + 0.05 * v), -0.4 + (u - 0.5) * 0.025, 0.09 + v * 0.53], 2, 4, 0.004, 0xe9e2d2));
    },
    air_conditioner(s) { s.as("gloss").soft(-0.44, 0, -0.21, 0.44, 0.29, 0, 0xf6f6f3, 0.04).as("things").box(-0.39, 0.03, -0.2112, 0.39, 0.075, -0.205, 0x3b424a, { faces: "z" }); for (let n = 0; n < 3; n += 1) s.box(-0.39, 0.036 + n * 0.014, -0.214, 0.39, 0.04 + n * 0.014, -0.2115, 0xd5d9dc); s.as("screen").box(0.3, 0.13, -0.2106, 0.35, 0.145, -0.2102, 0x4ade80, { faces: "z" }); },
    switches(s) { s.as("gloss").soft(-0.07, -0.045, -0.012, 0.07, 0.045, 0, 0xf6f6f3, 0.004); for (let n = 0; n < 4; n += 1) s.box(-0.056 + n * 0.029, -0.02, -0.016, -0.034 + n * 0.029, 0.02, -0.012, 0xffffff); },
    extinguisher(s) { s.as("gloss").post(0, 0, -0.1, 0.42, 0.075, 0xc0261f, { sides: 20 }).post(0, 0.42, -0.1, 0.05, 0.075, 0xc0261f, { end: 0.025, sides: 20 }).as("steel").post(0, 0.47, -0.1, 0.05, 0.02, 0x23272e, { sides: 10 }).box(-0.012, 0.51, -0.17, 0.012, 0.525, -0.06, 0x23272e).as("things").tube([[0, 0.49, -0.12], [0.1, 0.47, -0.13], [0.09, 0.15, -0.12]], 0.011, 0x15181c).box(-0.055, 0.14, -0.178, 0.055, 0.29, -0.165, 0xf4f1e6, { faces: "z" }); },
    bin(s) { s.as("gloss").post(0, 0, 0, 0.5, 0.13, 0x2f6b4a, { end: 0.17, sides: 24 }).post(0, 0.5, 0, 0.05, 0.178, 0x285c40, { end: 0.15, sides: 24 }).as("things").post(0, 0.551, 0, 0.001, 0.1, 0x101317, { sides: 20 }); },
    exit_sign(s) { s.as("screen").box(-0.2, 0, -0.03, 0.2, 0.16, 0, 0x1f9d57); },
  });
  const FANS = ["classroom", "exam_hall", "canteen", "hostel_room"];
  const COOLED = ["office", "computer_lab", "server_room", "boardroom", "seminar_room", "guest_room", "lecture_hall", "library"];
  const POSTERS = { classroom: ["planets", "table", "leaf", "chart"], computer_lab: ["chart", "keys", "waves"], wet_lab: ["safety", "table", "leaf"], library: ["read", "hills", "planets"], study_room: ["hills", "waves"], office: ["hills", "chart"], hostel_room: ["planets", "hills", "waves"], guest_room: ["hills"], seminar_room: ["waves", "hills"],
    boardroom: ["hills", "waves"], canteen: ["food", "hills"], lobby: ["hills", "waves"], corridor: ["notices", "planets", "notices", "leaf"], lecture_hall: ["waves", "planets"] };
  const TALL = /shelf|cupboard|wardrobe|rack|toilet|basin|box/;
  /**
   * What hangs in a room: {things: [{name, x, y, turn, high}], pictures: [{name or text, along, at, look: 1 or -1, from, to, low, high}], curtains: [{along, at, look, from, to, low, high, color}]}.
   * It keeps away from doors, windows, the board at the front and high furniture.
   */
  function decorate(part, walls, high, seed, standing = []) {
    const { THICK, OUT, frontOf } = buildingShapes;
    const [things, pictures, curtains] = [[], [], []];
    const front = frontOf(part);
    const mine = walls.filter((w) => w.a === part || w.b === part).map((w) => { const look = w.b === part ? 1 : -1; return { w, look, at: w.side ? w.at : w.at + (look * THICK.inside) / 2, isFront: w.along === (front === "N" || front === "S") && look === ((front === "N" || front === "W") ? 1 : -1) }; });
    const turnOf = ({ w, look }) => (w.along ? (look > 0 ? Math.PI : 0) : look > 0 ? -Math.PI / 2 : Math.PI / 2);
    const place = (m, t, away = 0) => (m.w.along ? { x: t, y: m.at + m.look * away } : { x: m.at + m.look * away, y: t });
    const hang = (name, m, t, h) => things.push({ name, ...place(m, t), turn: turnOf(m), high: h });
    /** Free pieces of a wall between these heights. */
    const free = (m, low, top) => { const list = []; let start = m.w.from + 0.15; for (const o of [...m.w.openings.filter((q) => q.low < top && q.high > low), { from: m.w.to - 0.15, to: m.w.to }]) { if (o.from - start > 0.2) list.push([start + 0.12, o.from - 0.12]); start = o.to; } return list; };
    const clear = (m, t, half) => { const p = place(m, t, 0.3); return !standing.some((s) => TALL.test(s.name) && Math.hypot(s.x - p.x, s.y - p.y) < half + 0.75); };
    const usual = part.kind === "corridor";

    // posters and notices
    const names = POSTERS[part.kind] || [];
    let n = seed;
    let left = usual ? 14 : 4;
    for (const m of names.length ? mine : []) {
      if (m.isFront && !usual) continue;
      for (const [a, b] of free(m, 1.1, 2.1)) {
        const count = Math.min(usual ? 1 : 2, Math.floor((b - a) / 1.6));
        for (let k = 0; k < count && left > 0; k += 1) {
          const t = a + ((b - a) * (k + 0.5)) / count;
          const name = names[n % names.length];
          n += 1;
          const [half, low, top] = name === "notices" ? [0.75, 1.1, 1.95] : name === "table" ? [0.6, 1.25, 1.95] : [0.31, 1.15, 2.0];
          if (b - a < half * 2 + 0.1 || !clear(m, t, half)) continue;
          pictures.push({ name, along: m.w.along, at: m.at, look: m.look, from: t - half, to: t + half, low, high: top });
          left -= 1;
        }
      }
    }
    // the clock over the board, air conditioning, fans
    const board = mine.find((m) => m.isFront);
    if (board && ["classroom", "exam_hall", "computer_lab", "wet_lab", "seminar_room"].includes(part.kind) && high > 2.75) { const t = (part[board.w.along ? "x" : "y"] + part[board.w.along ? "w" : "d"] / 2); if (t > board.w.from + 0.2 && t < board.w.to - 0.2) hang("clock", board, t, 2.48); }
    if (COOLED.includes(part.kind) && high > 3) {
      let wanted = Math.min(4, Math.ceil((part.w * part.d) / 55));
      for (const m of [...mine].sort((p, q) => Boolean(p.w.side) - Boolean(q.w.side))) for (const [a, b] of free(m, 2.62, 2.95)) for (let t = (a + b) / 2 - Math.floor((b - a) / 9) * 2.5; t < b - 0.5 && wanted > 0; t += 5) if (t > a + 0.5) { hang("air_conditioner", m, t, high - 0.6); wanted -= 1; }
    }
    if (FANS.includes(part.kind) && high > 2.9) { const [c, r] = [Math.max(1, Math.round(part.w / 3) - 1), Math.max(1, Math.round(part.d / 3) - 1)]; for (let i = 0; i < c; i += 1) for (let j = 0; j < r; j += 1) things.push({ name: "fan", x: part.x + (part.w * (i + 1)) / (c + 1), y: part.y + (part.d * (j + 1)) / (r + 1), turn: i + j, high }); }
    // beside the doors: switches inside, the sign of the room outside, a bin and what is needed in a fire along the corridor
    for (const m of mine) for (const o of m.w.openings) {
      if (o.kind !== "door") continue;
      const other = m.w.a === part ? m.w.b : m.w.a;
      const beside = [o.to + 0.28, o.from - 0.28].find((t) => t > m.w.from + 0.25 && t < m.w.to - 0.25 && !m.w.openings.some((q) => t > q.from - 0.22 && t < q.to + 0.22));
      if (beside === undefined) continue;
      if (usual || part.kind === "lobby") {
        if (other && !["corridor", "lobby"].includes(other.kind) && o.room === other.id) pictures.push({ text: [other.code || other.name, other.code ? other.name : ""], along: m.w.along, at: m.at, look: m.look, from: beside - 0.17, to: beside + 0.17, low: 1.5, high: 1.67 });
        if (o.style === "stairs" && high > 2.6) hang("exit_sign", m, (o.from + o.to) / 2, 2.25);
        if (o.style === "stairs" || o.style === "lift") hang("extinguisher", m, beside, 0.95);
      } else if (part.kind !== "lift" && part.kind !== "stairs") hang("switches", m, beside, 1.25);
    }
    // curtains
    const cloth = { hostel_room: 0xb07a5a, guest_room: 0x9a8a6a, office: 0xb9b09a, boardroom: 0x7a828b, study_room: 0x8aa08a, seminar_room: 0x9aa6b0, classroom: 0xc7b48c }[part.kind];
    if (cloth) for (const m of mine) if (m.w.side) for (const o of m.w.openings) if (o.kind === "window" && o.to - o.from > 0.9) for (const k of [0, 1]) curtains.push({ along: m.w.along, at: m.at, look: m.look, from: k ? o.to - 0.22 : o.from - 0.14, to: k ? o.to + 0.14 : o.from + 0.22, low: Math.max(0.05, o.low - 0.12), high: Math.min(o.high + 0.12, high - 0.05), color: cloth });
    return { things, pictures, curtains };
  }

  // Outside.
  /** Many cards with leaves around these middles: [x, y, z, radius]. Their light is that of a round body. */
  function crown(s, balls, cards, size, colors, seed) {
    const next = pick(seed);
    s.as("foliage");
    balls.forEach(([x, y, z, r], b) => {
      for (let n = 0; n < cards; n += 1) {
        const h = 1 - (2 * n + 1) / cards;
        const a = n * 2.39996 + b;
        const out = [Math.cos(a) * Math.sqrt(1 - h * h), h, Math.sin(a) * Math.sqrt(1 - h * h)];
        const far = r * (0.62 + next() * 0.4);
        const p = [x + out[0] * far, y + out[1] * far * 0.85, z + out[2] * far];
        const [turn, tilt, half] = [next() * Math.PI * 2, (next() - 0.5) * 1.6, size * (0.75 + next() * 0.5)];
        const u = [Math.cos(turn), Math.sin(tilt) * 0.5, Math.sin(turn)];
        const v = [-Math.sin(tilt) * Math.cos(turn + 1.2), Math.cos(tilt), -Math.sin(tilt) * Math.sin(turn + 1.2)];
        const corner = (i, j) => p.map((e, k) => e + (u[k] * i + v[k] * j) * half);
        const normal = [out[0] * 0.8, out[1] * 0.8 + 0.45, out[2] * 0.8];
        const l = Math.hypot(...normal);
        s.face([corner(-1, -1), corner(1, -1), corner(1, 1), corner(-1, 1)], normal.map((e) => e / l), colors[Math.floor(next() * colors.length)], [[0, 0], [1, 0], [1, 1], [0, 1]], [0.8, 0.8, 1, 1].map((e) => e * (0.72 + 0.34 * (h * 0.5 + 0.5))));
      }
    });
  }
  const BARK = 0x6b5444;
  function trunk(s, high, thick, branches, seed) {
    const next = pick(seed);
    s.as("cloth").tube([[0, -0.1, 0], [0.04, high * 0.5, 0.03], [0.02, high, -0.03]], thick, BARK, { sides: 9, round: 0.6 }).post(0, -0.05, 0, 0.35, thick * 1.7, BARK, { end: thick * 1.02, sides: 9 });
    return Array.from({ length: branches }, (_, n) => { const a = (n / branches) * Math.PI * 2 + next(); const [far, up] = [0.8 + next() * 0.5, high * (1.15 + next() * 0.35)]; const from = high * (0.72 + next() * 0.2); s.tube([[0.03, from, 0], [Math.cos(a) * far * 0.5, from + (up - from) * 0.45, Math.sin(a) * far * 0.5], [Math.cos(a) * far, up, Math.sin(a) * far]], thick * 0.42, BARK, { sides: 6, round: 0.3 }); return [Math.cos(a) * far, up + 0.35, Math.sin(a) * far, 0.85 + next() * 0.35]; });
  }
  const GREEN = [0x8fb95c, 0x7aa850, 0xa2c66a, 0x6f9c49];
  Object.assign(FINE, {
    tree(s) { crown(s, [...trunk(s, 2.3, 0.14, 6, 3), [0, 3.9, 0, 1.15]], 26, 0.55, GREEN, 5); },
    tree_2(s) { crown(s, [...trunk(s, 2.9, 0.12, 4, 8).map(([x, y, z, r]) => [x * 0.55, y, z * 0.55, r * 0.8]), [0, 4.9, 0, 0.85], [0, 5.8, 0, 0.6]], 24, 0.5, [0x6a9d54, 0x7aae5e, 0x5d8f4c], 9); },
    tree_3(s) { crown(s, trunk(s, 1.9, 0.13, 7, 13).map(([x, y, z, r]) => [x * 1.35, y - 0.1, z * 1.35, r * 0.85]), 22, 0.5, [0xa9c264, 0x97b552, 0xd9a04a, 0xb6cc70], 14); },
    shrub(s) { crown(s, [[0, 0.28, 0, 0.32], [0.2, 0.22, 0.1, 0.24], [-0.18, 0.24, -0.1, 0.25]], 16, 0.19, GREEN, 21); },
    flowers(s) { crown(s, [[0, 0.17, 0, 0.26]], 14, 0.15, [0x7aa850, 0x8fb95c], 23); const next = pick(6); s.as("gloss"); for (let n = 0; n < 16; n += 1) { const [a, r] = [next() * 7, 0.08 + next() * 0.24]; s.ball(Math.cos(a) * r, 0.3 + next() * 0.12, Math.sin(a) * r, 0.032, 0.024, 0.032, [0xe0527a, 0xf0b429, 0xf4f1ea, 0xd9503f][n % 4], { rows: 3, sides: 6 }); } },
    grass_tuft(s) { const next = pick(31); s.as("leaves"); for (let n = 0; n < 13; n += 1) { const a = n * 2.4; const [r, h, lean] = [next() * 0.09, 0.13 + next() * 0.16, 0.05 + next() * 0.1]; const [c, k] = [Math.cos(a), Math.sin(a)]; const at = (w, up, out) => [c * (r + out) - k * w, up, k * (r + out) + c * w]; s.face([at(-0.008, 0, 0), at(0.008, 0, 0), at(0.003, h, lean), at(-0.003, h, lean)], [0, 1, 0], [0x7f9a4c, 0x93a85a, 0x6b8a41][n % 3], [[0, 0], [1, 0], [1, 1], [0, 1]], [0.6, 0.6, 1.1, 1.1]); } },
    planter(s) { s.as("things").soft(-0.4, 0, -0.4, 0.4, 0.55, 0.4, 0xb9b1a4, 0.03).soft(-0.43, 0.5, -0.43, 0.43, 0.58, 0.43, 0xc9c2b5, 0.02).box(-0.36, 0.55, -0.36, 0.36, 0.585, 0.36, 0x3b2a1e, { faces: "Y" }); crown(s, [[0, 0.95, 0, 0.42], [0, 1.4, 0, 0.3]], 20, 0.24, [0x6a9d54, 0x7aae5e], 41); },
    park_bench(s) { s.as("wood"); for (let n = 0; n < 4; n += 1) s.soft(-0.8, 0.43, -0.22 + n * 0.115, 0.8, 0.462, -0.12 + n * 0.115, 0xa8743f, 0.008); for (let n = 0; n < 3; n += 1) s.soft(-0.8, 0.56 + n * 0.115, 0.27 + n * 0.02, 0.8, 0.655 + n * 0.115, 0.3 + n * 0.02, 0xa8743f, 0.008); s.as("steel"); for (const x of [-0.65, 0.65]) s.tube([[x, 0, -0.2], [x, 0.42, -0.2], [x, 0.42, 0.24], [x, 0.9, 0.36]], 0.018, 0x2b3038).tube([[x, 0.42, 0.18], [x, 0, 0.28]], 0.018, 0x2b3038); },
    lamp(s) { s.as("steel").post(0, 0, 0, 0.35, 0.085, 0x2f363e, { end: 0.06, sides: 14 }).tube([[0, 0.3, 0], [0, 3.7, 0], [0, 3.95, -0.7]], 0.04, 0x2f363e, { sides: 10, round: 0.3 }).soft(-0.12, 3.9, -1.05, 0.12, 3.97, -0.55, 0x2f363e, 0.02).as("screen").box(-0.09, 3.895, -1.0, 0.09, 3.9, -0.6, 0xfff3d0, { faces: "y" }); },
    cycle_stand(s) { s.as("steel"); for (let n = 0; n < 5; n += 1) s.tube([[-1.2 + n * 0.6, 0, -0.3], [-1.2 + n * 0.6, 0.75, -0.3], [-1.2 + n * 0.6, 0.75, 0.3], [-1.2 + n * 0.6, 0, 0.3]], 0.022, 0x9aa3ad, { sides: 8, round: 0.18 }); for (const [x, color] of [[-1.07, 0xb5332e], [0.12, 0x2f5ea8], [0.72, 0x2b3038]]) cycle(s, x, color); },
    outdoor_unit(s) { s.as("gloss").soft(-0.42, 0.1, -0.42, 0.42, 0.68, -0.1, 0xe9e7e0, 0.02).as("things").post(-0.12, 0.39, -0.435, 0.02, 0.24, 0x3b424a, { axis: "z", sides: 28 }).as("steel"); for (let n = 0; n < 5; n += 1) s.tube(Array.from({ length: 21 }, (_, k) => [-0.12 + Math.cos((k / 20) * Math.PI * 2) * (0.05 + n * 0.045), 0.39 + Math.sin((k / 20) * Math.PI * 2) * (0.05 + n * 0.045), -0.44]), 0.004, 0xc9cdd1, { sides: 4, round: 0.001 }); for (const x of [-0.32, 0.32]) s.box(x - 0.02, 0.06, -0.44, x + 0.02, 0.1, 0, 0x8b939b).box(x - 0.02, -0.12, -0.03, x + 0.02, 0.1, 0, 0x8b939b); },
    water_tank(s) { s.as("things").box(-0.65, 0, -0.65, 0.65, 0.25, 0.65, 0xb9b1a4).as("gloss").post(0, 0.25, 0, 1.15, 0.58, 0x23272e, { sides: 28 }).post(0, 1.4, 0, 0.18, 0.58, 0x23272e, { end: 0.25, sides: 28 }).post(0, 1.58, 0, 0.07, 0.22, 0x2f343c, { sides: 20 }); for (let n = 0; n < 5; n += 1) s.post(0, 0.38 + n * 0.22, 0, 0.05, 0.6, 0x2f343c, { sides: 28 }); s.as("steel").tube([[0.58, 0.35, 0], [0.85, 0.35, 0], [0.85, 0, 0]], 0.02, 0xc9cdd1); },
    roof_vent(s) { s.as("steel").post(0, 0, 0, 0.5, 0.09, 0xc9cdd1, { sides: 16 }).post(0, 0.55, 0, 0.12, 0.17, 0xc9cdd1, { end: 0.03, sides: 16 }).post(0, 0.5, 0, 0.05, 0.05, 0x8b939b, { sides: 8 }); },
    solar_panel(s) { // leans to the front
      const at = (u, v) => [(u - 0.5) * 1.0, 0.2 + v * 0.6, -0.75 + v * 1.5];
      s.as("steel").plate(at, 1, 1, 0.035, 0xc9cdd1).as("gloss");
      for (let a = 0; a < 6; a += 1) for (let b = 0; b < 9; b += 1) { const c = (u, v) => { const p = at(0.02 + ((a + u) / 6) * 0.96, 0.015 + ((b + v) / 9) * 0.97); return [p[0], p[1] + 0.0205, p[2]]; }; s.face([c(0.04, 0.96), c(0.96, 0.96), c(0.96, 0.04), c(0.04, 0.04)], [0, 0.928, -0.371], 0x16294d, [[0, 0], [1, 0], [1, 1], [0, 1]]); }
      s.as("steel"); for (const x of [-0.42, 0.42]) s.box(x - 0.02, 0, 0.55, x + 0.02, 0.72, 0.59, 0x9aa3ad).box(x - 0.02, 0, -0.62, x + 0.02, 0.24, -0.58, 0x9aa3ad);
    },
  });
  function cycle(s, x, color) {
    const ring = (z, r, thick, c) => s.tube(Array.from({ length: 25 }, (_, n) => [x, 0.33 + Math.sin((n / 24) * Math.PI * 2) * r, z + Math.cos((n / 24) * Math.PI * 2) * r]), thick, c, { sides: 5, round: 0.001 });
    s.as("things"); for (const z of [-0.52, 0.5]) ring(z, 0.32, 0.016, 0x15181c);
    s.as("steel"); for (const z of [-0.52, 0.5]) { ring(z, 0.295, 0.006, 0xc9cdd1); for (let n = 0; n < 6; n += 1) { const a = (n / 6) * Math.PI; s.tube([[x, 0.33 - Math.sin(a) * 0.29, z - Math.cos(a) * 0.29], [x, 0.33 + Math.sin(a) * 0.29, z + Math.cos(a) * 0.29]], 0.0025, 0xc9cdd1, { sides: 3 }); } }
    s.as("gloss"); for (const [a, b] of [[[0.33, 0.5], [0.78, 0.22]], [[0.33, 0.5], [0.3, 0.06]], [[0.3, 0.06], [0.82, 0.24]], [[0.3, 0.06], [0.74, -0.34]], [[0.78, 0.22], [0.8, -0.35]], [[0.95, -0.36], [0.33, -0.52]]]) s.tube([[x, a[0], a[1]], [x, b[0], b[1]]], 0.015, color, { sides: 6 });
    s.as("things").soft(x - 0.07, 0.86, 0.12, x + 0.07, 0.91, 0.38, 0x15181c, 0.02).tube([[x, 0.8, 0.23], [x, 0.87, 0.25]], 0.012, 0x15181c).tube([[x - 0.25, 1.0, -0.25], [x - 0.12, 1.0, -0.36], [x + 0.12, 1.0, -0.36], [x + 0.25, 1.0, -0.25]], 0.012, 0x2b3038);
  }

  function cubicle(s) { // of grey-green panels on steel feet; the door towards +z stands a little open
    const [panel, edge] = [0x7d9a90, 0xc9d0d6];
    s.as("gloss");
    for (const x of [-0.475, 0.475]) s.box(x - 0.012, 0.15, -0.75, x + 0.012, 2.0, 0.74, panel);
    s.box(-0.463, 0.15, -0.75, 0.463, 2.0, -0.735, panel).box(-0.463, 0.15, 0.716, -0.34, 2.0, 0.74, panel).box(0.34, 0.15, 0.716, 0.463, 2.0, 0.74, panel);
    set(s, -0.34, 0.728, 0.32, (t) => { t.box(0, 0.17, -0.01, 0.67, 1.97, 0.01, 0x92ada3).as("steel").post(0.6, 1.02, -0.04, 0.08, 0.012, edge, { axis: "z", sides: 12 }); });
    s.as("steel").box(-0.487, 2.0, 0.71, 0.487, 2.035, 0.745, edge); for (const x of [-0.475, 0.475]) for (const z of [-0.6, 0.7]) s.post(x, 0, z, 0.15, 0.014, edge, { sides: 10 });
  }

  const made = new Map();
  /** The fine body of a thing, or the usual one where there is none. Made once. */
  function thing(name, colors = null) {
    if (!FINE[name]) return buildingFurniture.thing(name, false, colors);
    if (colors) { const s = new Solids(); buildingFurniture.painted(colors, () => FINE[name](s)); return s; }
    if (!made.has(name)) { const s = new Solids(); FINE[name](s); made.set(name, s); }
    return made.get(name);
  }
  return { thing, FINE, decorate };
})();
