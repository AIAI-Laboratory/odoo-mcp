// node docs/launch.cjs builds the standalone README SVG.
// For MP4, install @resvg/resvg-js and ffmpeg, then add --video.
// Set FFMPEG and FONT_DIR to override the executable and Windows font folder.
const { writeFileSync } = require("node:fs");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const out = __dirname + "/assets/odoo-mcp-";
const duration = 26,
  fps = 48;
const ink = "#22252b",
  muted = "#68717d",
  teal = "#017e84",
  purple = "#714b67";
const many = (n, fn) => Array.from({ length: n }, (_, i) => fn(i)).join("");
const rect = (x, y, w, h, r = 0, c = "white", stroke = "none", sw = 1) =>
  `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${c}" stroke="${stroke}" stroke-width="${sw}"/>`;
const circle = (x, y, r, c, stroke = "none", w = 1) =>
  `<circle cx="${x}" cy="${y}" r="${r}" fill="${c}" stroke="${stroke}" stroke-width="${w}"/>`;
const path = (d, c = ink, w = 2, f = "none", extra = "") =>
  `<path d="${d}" stroke="${c}" stroke-width="${w}" fill="${f}" stroke-linejoin="round" stroke-linecap="round" ${extra}/>`;
const text = (
  x,
  y,
  s,
  z = 22,
  c = ink,
  b = 400,
  anchor = "start",
  font = "Segoe UI, Arial, sans-serif",
) =>
  `<text x="${x}" y="${y}" font-family="${font}" font-size="${z}" fill="${c}" font-weight="${b}" text-anchor="${anchor}">${s}</text>`;
const mid = (x, y, s, z, c, b) => text(x, y, s, z, c, b, "middle");
const mono = (x, y, s, z, c, anchor) =>
  text(x, y, s, z, c, 400, anchor, "Consolas, monospace");
const group = (s, attrs) => `<g ${attrs}>${s}</g>`;
const at = (x, y, s) => group(s, `transform="translate(${x} ${y})"`);
const alpha = (a, s) => group(s, `opacity="${a}"`);
const round = (n) => Math.round(n * 100000) / 100000;
const smooth = (u) => u * u * (3 - 2 * u);
const settle = (u) => 1 - Math.pow(1 - u, 4);
const spring = (u) => 1 + 2.2 * (u - 1) ** 3 + 1.2 * (u - 1) ** 2;
// Sample easing curves once per interval for identical SMIL and raster playback.
let time;
function motion(content, prop, keys) {
  const pts = [[0, keys[0][1]]];
  for (let i = 1; i < keys.length; i++) {
    const [a, x] = keys[i - 1],
      [b, y, ease = smooth] = keys[i];
    if (i === 1 && a > 0) pts.push([a, x]);
    const steps = x === y ? 1 : Math.min(32, Math.ceil((b - a) * fps));
    if (time != null) {
      if (time < a) break;
      if (time < b) {
        pts.push([time, x + (y - x) * ease((time - a) / (b - a))]);
        break;
      }
      pts.push([b, y]);
    } else
      for (let j = 1; j <= steps; j++)
        pts.push([a + ((b - a) * j) / steps, x + (y - x) * ease(j / steps)]);
  }
  const v = pts.at(-1)[1];
  if (prop === "opacity" && time != null && v === 0) return "";
  const val = (n) =>
    prop === "x" ? round(n) + " 0" : prop === "y" ? "0 " + round(n) : round(n);
  const type = prop === "x" || prop === "y" ? "translate" : prop;
  const transform = prop !== "opacity" && prop !== "stroke-dashoffset";
  let anim = "";
  if (time == null) {
    if (pts.at(-1)[0] < duration) pts.push([duration, v]);
    const tag = transform
      ? `animateTransform attributeName="transform" type="${type}"`
      : `animate attributeName="${prop}"`;
    anim = `<${tag} dur="${duration}s" repeatCount="indefinite" keyTimes="${pts.map((p) => round(p[0] / duration)).join(";")}" values="${pts.map((p) => val(p[1])).join(";")}"/>`;
  }
  const base = time == null ? pts.findLast((p) => p[0] <= 24.6)[1] : v;
  return group(
    anim + content,
    transform ? `transform="${type}(${val(base)})"` : `${prop}="${val(base)}"`,
  );
}
function show(s, a, b = duration, f = 0.14) {
  if (time != null && (time < a || time > b)) return "";
  return motion(s, "opacity", [
    ...(a
      ? [
          [a, 0],
          [a + f, 1],
        ]
      : [[0, 1]]),
    ...(b < duration
      ? [
          [b - f, 1],
          [b, 0],
        ]
      : []),
  ]);
}
const rise = (s, a, h = 24) =>
  show(
    motion(s, "y", [
      [a, h],
      [a + 0.46, 0, settle],
    ]),
    a,
  );
const zoom = (s, x, y, k) => at(x, y, motion(at(-x, -y, s), "scale", k));
const check = (x, y) =>
  circle(x, y, 11, "#d6f5e6") + path(`M${x - 5} ${y}l4 4 7 -8`, "#058356", 2.6);
const defs = `<defs>
<radialGradient id="ember"><stop stop-color="#ff3b17"/><stop offset=".28" stop-color="#ed1809" stop-opacity=".76"/><stop offset=".66" stop-color="#990021" stop-opacity=".41"/><stop offset="1" stop-color="#48000e" stop-opacity="0"/></radialGradient>
<radialGradient id="led"><stop stop-color="#fff5d3"/><stop offset=".11" stop-color="#ff7751"/><stop offset="1" stop-color="#ff182e" stop-opacity="0"/></radialGradient>
<linearGradient id="metal" x2=".75" y2="1"><stop stop-color="#f6af99"/><stop offset=".23" stop-color="#5e2929"/><stop offset=".51" stop-color="#1a1417"/><stop offset=".78" stop-color="#b62819"/><stop offset="1" stop-color="#ffd3b7"/></linearGradient>
<linearGradient id="glass" x2=".4" y2="1"><stop stop-color="#43181d"/><stop offset=".5" stop-color="#120b10"/><stop offset="1" stop-color="#050507"/></linearGradient>
<linearGradient id="fiber"><stop stop-color="#7e1425"/><stop offset=".32" stop-color="#ff4128"/><stop offset=".51" stop-color="#ffe0b0"/><stop offset=".72" stop-color="#fc251c"/><stop offset="1" stop-color="#7f0f29"/></linearGradient>
<clipPath id="window"><rect width="681" height="634" rx="16"/></clipPath>
</defs>`;
const glow = (x, y, w, h) =>
  `<ellipse cx="${x}" cy="${y}" rx="${w}" ry="${h}" fill="url(#ember)"/>`;
function backdrop() {
  let s =
    rect(0, 0, 1920, 1080, 0, "#070709") +
    alpha(0.52, glow(1650, -148, 990, 427)) +
    alpha(0.69, glow(295, 1172, 950, 379));
  const wave = many(46, (i) =>
    alpha(
      0.08 + (0.16 * i) / 46,
      path(
        `M-50 ${825 + i * 8} C410 ${1260 - i * 5} 760 ${699 + i * 9} 1050 ${1000 + i * 3} S1640 1250 1980 850`,
        "url(#fiber)",
        1,
      ),
    ),
  );
  s +=
    motion(wave, "y", [
      [0, 0],
      [5, -37],
      [11, 0],
    ]) + group(wave, 'transform="rotate(180 960 540)" opacity=".57"');
  return s;
}
// Each tool call has a request and a reply. Draw only the active leg.
// The same distance and easing drive both the stroke and its leading light.
function signal(start, end, from, to) {
  if (time != null && (time < start || time > end)) return "";
  const length = Math.abs(to - from);
  const arrival = end - 0.065;
  const beam = group(
    alpha(0.12, path("M0 0H" + length, "#ff241c", 13)) +
      alpha(0.38, path("M0 0H" + length, "#ff3c22", 5)) +
      path("M0 0H" + length, "#ff9266", 2.2),
    `stroke-dasharray="${length} ${length}"`,
  );
  const tip = circle(0, 0, 34, "url(#led)") + circle(0, 0, 4.3, "#fffbe4");
  const trace = motion(beam, "stroke-dashoffset", [
    [start, length],
    [arrival, 0],
  ]);
  const head = motion(tip, "x", [
    [start, 0],
    [arrival, length],
  ]);
  return show(
    at(
      from,
      0,
      group(trace + head, `transform="scale(${Math.sign(to - from)} 1)"`),
    ),
    start,
    end,
    0.058,
  );
}
function station() {
  let s = alpha(0.56, glow(0, 0, 344, 330));
  const chatEdge = 52 + 565 - 910,
    inventoryEdge = 1193 - 910,
    rim = 91;
  // Chat → MCP → Inventory, then Inventory → MCP → Chat.
  for (const [ask, dispatch, reply, done] of [
    [1.96, 2.54, 3.04, 3.66],
    [7.96, 8.24, 8.58, 8.98],
    [8.99, 9.26, 9.58, 10.02],
    [10.04, 10.43, 10.81, 11.31],
    [16.74, 17.04, 17.4, 17.86],
    [17.88, 18.36, 18.81, 19.38],
    [19.86, 20.67, 22.08, 22.82],
  ]) {
    const handoff = (reply + done) / 2;
    s += signal(ask, Math.min(ask + 0.46, dispatch), chatEdge, -rim);
    s += signal(dispatch, Math.min(dispatch + 0.48, reply), rim, inventoryEdge);
    s += signal(reply, handoff, inventoryEdge, rim);
    s += signal(handoff, done, -rim, chatEdge - 4);
  }
  const pulse = [
    [0, 1],
    ...[
      2.45, 3.55, 8.43, 9.49, 10.64, 11.39, 17.28, 18.48, 19.47, 20.41, 22.62,
    ].flatMap((a) => [
      [a - 0.29, 1],
      [a, 1.15],
      [a + 0.36, 1],
    ]),
  ];
  const halo = many(
    56,
    (i) =>
      `<ellipse rx="151" ry="90" transform="rotate(${(i * 360) / 56}) translate(12 0)" fill="none" stroke="url(#fiber)" stroke-width="1.5" opacity=".72"/>`,
  );
  s += motion(
    motion(halo, "rotate", [
      [0, 0],
      [1.9, 22],
      [3.6, 125],
      [7.9, 175],
      [11.6, 350],
      [16.8, 405],
      [19.4, 560],
      [20.2, 585],
      [22.9, 697],
      [26, 720],
    ]),
    "scale",
    pulse,
  );
  s +=
    circle(0, 0, 91, "url(#glass)", "url(#metal)", 3) +
    circle(0, 0, 82, "none", "#542025", 1);
  // One continuous, rounded hexagonal spiral.
  const mark = path(
    "M43 -24 L7 -45 Q0 -49 -7 -45 L-36 -28 Q-43 -24 -43 -16 V17 Q-43 25 -36 29 L-7 46 Q0 50 7 46 L36 29 Q43 25 43 17 V4 Q43 -3 37 -6 L6 -24 Q0 -27 -6 -24 L-20 -16 Q-25 -13 -25 -7 V7 Q-25 13 -20 16 L-6 24 Q0 27 6 24 L23 14 L0 1",
    "#fff8f5",
    9,
  );
  s +=
    group(mark, 'transform="rotate(-60)"') +
    mid(0, -211, "Odoo MCP", 48, "#fff9f6", 600);
  for (const [a, b, title, sub] of [
    [0, 2.28, "Connected", "stdio  /  JSON-2"],
    [2.21, 3.42, "Model allowed", "stock.quant"],
    [3.37, 5.61, "Stock checked", "Warehouse A"],
    [5.59, 8.36, "Delivery orders", "stock.picking"],
    [8.32, 10.19, "Reading moves", "stock.move"],
    [10.13, 11.54, "Grouping demand", "aggregate_records"],
    [11.5, 13.65, "3 orders at risk", "20 kg short"],
    [13.61, 17.31, "Internal transfers", "Warehouse A"],
    [17.26, 19.95, "Checking free stock", "stock.quant"],
    [19.9, 21.16, "Writes enabled", "ODOO_MCP_READ_ONLY=false"],
    [21.12, 22.8, "Odoo access granted", "stock.picking  /  create"],
    [22.76, 26, "2 drafts created", "Write logged"],
  ]) {
    s += show(
      motion(
        mid(0, 231, title, 29, "#fff", 600) +
          mono(0, 269, sub, 22, "#ffc6b6", "middle"),
        "y",
        [
          [a, 14],
          [a + 0.35, 0, settle],
        ],
      ),
      a,
      b,
    );
  }
  return at(910, 529, s);
}
const inventoryIcon = (x, y) =>
  at(
    x,
    y,
    path("M0 8L15 0 30 8 15 16Z", "none", 0, "#f4bb53") +
      path("M0 8L15 16V33L0 25Z", "none", 0, "#ba637c") +
      path("M15 16L30 8V25L15 33Z", "none", 0, "#804268") +
      path("M8 4L23 12V19", "#fff4d6", 3),
  );
const jobs = [
  {
    start: 0,
    end: 5.65,
    send: 1.59,
    level: "Easy",
    title: "Stock check",
    lines: ["How many kg of mangoes", "are available in Warehouse A?"],
    tools: [[1.91, 3.66, "search_records"]],
    reply: ["92 kg of mangoes available.", "128 kg on hand, 36 kg reserved."],
  },
  {
    start: 5.5,
    end: 13.65,
    send: 7.62,
    level: "Medium",
    title: "Delivery risks",
    lines: ["Which of today's deliveries", "from A are short on fruit?"],
    tools: [
      [7.94, 8.98, "search_records"],
      [8.96, 10.02, "get_records"],
      [10.01, 11.31, "aggregate_records"],
    ],
    reply: [
      "3 deliveries are at risk.",
      "Short 12 kg of mangoes and 8 kg of avocados.",
    ],
  },
  {
    start: 13.5,
    end: 25.98,
    send: 16.43,
    level: "Hard",
    title: "Internal transfers",
    lines: [
      "Check other warehouses and",
      "draft transfers to A to cover",
      "both shortages.",
    ],
    tools: [
      [16.71, 17.86, "search_records"],
      [17.84, 19.38, "aggregate_records"],
      [19.78, 22.82, "create_records"],
    ],
    reply: [
      "2 draft transfers ready for review.",
      "12 kg of mangoes from B, 8 kg of avocados from C.",
    ],
  },
];
function conversation(job) {
  const { start, end, send, title, level, lines, tools, reply } = job;
  let s =
    rect(0, 0, 565, 634, 25, "#fdfdfd") +
    rect(25, 29, 26, 22, 5, "none", ink, 2) +
    path("M34 30V50") +
    text(70, 49, title, 25, ink, 600) +
    mono(529, 48, level.toUpperCase(), 20, muted, "end");
  const top = lines.length === 3 ? 386 : 418;
  let field = rect(23, top, 519, 546 - top, 17, "white", "#cdd0d4", 1.6);
  field += show(
    rect(23, top, 519, 546 - top, 17, "none", "#e14b47", 2),
    start,
    send + 0.09,
  );
  let count = lines.join(" ").split(" ").length,
    idx = 0;
  lines.forEach((line, i) => {
    let words = line.split(" ");
    words.forEach((_, j) => {
      let a = start + 0.2 + ((send - start - 0.39) * idx++) / count;
      let b =
        j === words.length - 1
          ? send + 0.04
          : start + 0.2 + ((send - start - 0.39) * idx) / count + 0.02;
      field += show(
        text(44, top + 47 + 32 * i, words.slice(0, j + 1).join(" "), 25),
        a,
        b,
        0.02,
      );
    });
  });
  field += show(
    text(46, top + 48, "Ask a follow-up…", 23, "#90969e"),
    send + 0.13,
    end,
  );
  field += zoom(
    rect(477, 478, 52, 52, 13, "#17171b") +
      path("M503 516V492 M493 502L503 492 513 502", "white", 3),
    503,
    504,
    [
      [send - 0.12, 1],
      [send, 0.8],
      [send + 0.26, 1, spring],
    ],
  );
  field +=
    rect(25, 563, 160, 43, 10, "white", "#dadde2") +
    at(37, 574, group(inventoryIcon(0, 0), 'transform="scale(.63)"')) +
    text(66, 592, "Inventory", 20, ink, 500) +
    rect(195, 563, 130, 43, 10, "white", "#dadde2") +
    path("M210 580H230 M210 590H230 M216 577V583 M224 587V593", muted) +
    text(241, 592, "Tools", 20) +
    path("M297 583l5 5 5 -5", muted);
  s += motion(field, "y", [
    [start, -165],
    [send, -165],
    [send + 0.42, 0, settle],
  ]);
  s += show(
    mid(
      282,
      177,
      ["What’s in stock?", "What’s at risk?", "How can we cover it?"][
        jobs.indexOf(job)
      ],
      34,
      ink,
      600,
    ),
    start,
    send + 0.06,
  );
  s += rise(
    rect(100, 76, 438, lines.length * 30 + 24, 17, "#efeff1") +
      many(lines.length, (i) => text(120, 110 + i * 30, lines[i], 23)),
    send + 0.02,
    157,
  );
  const y0 = lines.length === 3 ? 227 : 199;
  if (tools.length > 1)
    s += rise(path(`M49 ${y0}v116`, "#d4d7dc"), send + 0.42);
  tools.forEach(([a, b, name], i) => {
    const y = y0 + i * 58;
    s += rise(
      circle(49, y, 17, "white", "#d5d7dc") +
        path(`M42 ${y}h14 m-10 -5 -5 5 5 5 m6 -10 5 5 -5 5`, muted, 1.8) +
        rect(85, y - 23, 433, 46, 10, "white", "#dfe1e4", 1.6) +
        mono(106, y + 8, name, 23, ink),
      a,
    );
    s +=
      show(
        at(
          486,
          y,
          motion(path("M-10 0A10 10 0 1 1 0 10", "#de3435", 3), "rotate", [
            [a, 0],
            [b, Math.round((b - a) * 500), (u) => u],
          ]),
        ),
        a,
        b,
        0.09,
      ) + rise(check(486, y), b - 0.07, 9);
  });
  // Collapse the composer once the prompt has been submitted.
  s += show(
    rect(21, top - 2, 524, 553 - top, 15, "#fdfdfd") +
      rect(23, 476, 519, 70, 17, "white", "#cdd0d4", 1.6) +
      text(45, 519, "Ask a follow-up…", 22, muted) +
      rect(478, 485, 51, 51, 13, "#17171b") +
      path("M503 522V498 M493 508L503 498 513 508", "white", 3),
    send + 0.4,
    end,
  );
  const y = tools.length === 1 ? 296 : lines.length === 3 ? 400 : 372;
  s += rise(
    text(32, y, reply[0], 26, ink, 600) + text(32, y + 32, reply[1], 21, muted),
    tools.at(-1)[1],
    15,
  );
  return show(
    motion(s, "y", [
      [start, 26],
      [start + 0.4, 0, settle],
      [end - 0.3, 0],
      [end, -25],
    ]),
    start,
    end,
    0.17,
  );
}
function chat() {
  return at(52, 212, jobs.map(conversation).join(""));
}
function fruit(name, x, y) {
  const shapes = {
    Mangoes:
      path(
        "M-16 7Q-17 -13 3 -15Q21 -13 14 5Q8 20 -10 14Z",
        "#e8911a",
        1,
        "#ffb834",
      ) + path("M-12 9Q-7 15 5 9Q-7 20 -12 9", "none", 0, "#f57722"),
    Avocados:
      path(
        "M-12 0Q-4 -25 5 -14L15 4Q16 19 -4 16Q-20 13 -12 0",
        "#497b34",
        3,
        "#c1da73",
      ) + circle(0, 6, 7, "#955732"),
    Oranges: circle(0, 1, 15, "#ff8e25"),
    Apples: circle(-5, 1, 12, "#db4142") + circle(5, 1, 12, "#e85048"),
    Grapes: many(6, (i) =>
      circle(
        [-9, 0, 9, -5, 5, 0][i],
        [-7, -7, -7, 2, 2, 11][i],
        6,
        "#80468c",
        "#fafafa",
        0.5,
      ),
    ),
  };
  return at(
    x,
    y,
    shapes[name] +
      path("M0 -13Q4 -24 16 -18Q12 -10 0 -13", "none", 0, "#488247"),
  );
}
function inventory() {
  const line = (y) => rect(0, y, 681, 1, 0, "#d7dbe0");
  const button = (x, y, w, s, bg = "#eaecef", fg = ink) =>
    rect(x, y, w, 40, 4, bg) + mid(x + w / 2, y + 27, s, 19, fg, 600);
  let nav =
    rect(0, 0, 681, 634, 0, "white") +
    inventoryIcon(20, 17) +
    text(61, 42, "Inventory", 24, ink, 600) +
    text(195, 41, "Overview", 18) +
    text(299, 41, "Operations", 18) +
    text(416, 41, "Products", 18) +
    text(516, 41, "Reporting", 18) +
    rect(624, 15, 38, 38, 6, "#168583") +
    mid(643, 42, "A", 22, "white", 600) +
    line(65);
  function table(title, filter, cols, rows, highlights, footer) {
    let list =
      button(18, 83, 72, "New", purple, "white") +
      text(106, 111, title, 23, ink, 600) +
      rect(332, 82, 240, 42, 5, "white", "#c9ced3") +
      circle(354, 101, 8, "none", muted, 2) +
      path("M360 107l6 6", muted) +
      rect(375, 88, 182, 30, 4, "#e9f1f1") +
      text(386, 110, filter, 18, teal) +
      text(595, 110, `1-${rows.length} / ${rows.length}`, 19);
    list +=
      line(142) +
      rect(0, 143, 681, 54, 0, "#f8f9fa") +
      rect(19, 162, 17, 17, 3, "white", "#aeb4ba") +
      line(197);
    cols.forEach(([x, label]) => (list += text(x, 177, label, 19, ink, 600)));
    rows.forEach((row, i) => {
      const y = 232 + i * 66,
        hit = highlights[i];
      if (hit)
        list += show(
          rect(0, y - 34, 681, 65, 0, "#e1f5ef") +
            rect(0, y - 34, 4, 65, 0, teal),
          hit,
        );
      let r = rect(19, y - 8, 17, 17, 3, "white", "#aeb4ba") + line(y + 31);
      row.forEach((v, j) => {
        let x = cols[j][0];
        if (v === "Draft")
          r +=
            rect(x - 8, y - 16, 77, 33, 16, "#e8e9ed") +
            text(x + 9, y + 7, v, 19, muted, 600);
        else {
          if (
            ["Mangoes", "Avocados", "Oranges", "Apples", "Grapes"].includes(v)
          ) {
            r += fruit(v, x + 15, y);
            x += 42;
          }
          r += text(
            x,
            y + 7,
            v,
            20,
            j === 0
              ? ink
              : j === 3 && title === "Delivery Orders" && i < 3
                ? "#b04121"
                : ink,
            j === 0 || j === 3 ? 600 : 400,
          );
        }
      });
      list += title === "Internal Transfers" ? rise(r, hit) : r;
    });
    return list + footer;
  }
  const summary = (a, title, detail) =>
    rise(
      rect(18, 540, 645, 78, 6, "#f4f6f8") +
        text(36, 572, title, 23, ink, 600) +
        text(36, 601, detail, 20, teal),
      a,
    );
  const stock = table(
    "Stock",
    "Warehouse A",
    [
      [56, "Product"],
      [245, "On Hand"],
      [390, "Reserved"],
      [541, "Free to Use"],
    ],
    [
      ["Apples", "84 kg", "18 kg", "66 kg"],
      ["Avocados", "35 kg", "15 kg", "20 kg"],
      ["Mangoes", "128 kg", "36 kg", "92 kg"],
      ["Oranges", "64 kg", "12 kg", "52 kg"],
      ["Grapes", "45 kg", "10 kg", "35 kg"],
    ],
    [0, 0, 2.98],
    summary(
      3.23,
      "Mangoes  /  A/Stock",
      "128 kg on hand − 36 kg reserved = 92 kg available",
    ),
  );
  const delivery = table(
    "Delivery Orders",
    "Today · A/Stock",
    [
      [54, "Reference"],
      [240, "Product"],
      [439, "To reserve"],
      [568, "Short"],
    ],
    [
      ["A/OUT/0041", "Mangoes", "60 kg", "6 kg"],
      ["A/OUT/0042", "Mangoes", "44 kg", "6 kg"],
      ["A/OUT/0043", "Avocados", "28 kg", "8 kg"],
      ["A/OUT/0044", "Apples", "12 kg", "—"],
      ["A/OUT/0045", "Oranges", "10 kg", "—"],
    ],
    [10.36, 10.51, 10.67],
    summary(
      10.86,
      "3 orders at risk  /  20 kg short",
      "Mangoes  104 − 92 = 12 kg  ·  Avocados  28 − 20 = 8 kg",
    ),
  );
  const other = table(
    "Stock",
    "Other warehouses",
    [
      [55, "Product"],
      [253, "Location"],
      [392, "On Hand"],
      [541, "Free to Use"],
    ],
    [
      ["Mangoes", "B/Stock", "56 kg", "32 kg"],
      ["Mangoes", "C/Stock", "10 kg", "2 kg"],
      ["Avocados", "B/Stock", "9 kg", "4 kg"],
      ["Avocados", "C/Stock", "24 kg", "18 kg"],
    ],
    [18.39, 0, 0, 18.61],
    summary(
      18.9,
      "Available to transfer",
      "B/Stock · 12 kg of mangoes  ·  C/Stock · 8 kg of avocados",
    ),
  );
  const drafts = table(
    "Internal Transfers",
    "To A/Stock",
    [
      [52, "Reference"],
      [202, "Product"],
      [395, "From"],
      [492, "Demand"],
      [599, "Status"],
    ],
    [
      ["B/INT/018", "Mangoes", "B/Stock", "12 kg", "Draft"],
      ["C/INT/031", "Avocados", "C/Stock", "8 kg", "Draft"],
    ],
    [21.33, 21.71],
    rise(
      rect(18, 369, 645, 216, 6, "#f4f6f8") +
        text(42, 416, "Transfer details", 26, ink, 600) +
        text(42, 461, "Destination", 21, muted) +
        text(257, 461, "Warehouse A / Stock", 22, teal, 600) +
        text(42, 505, "Total demand", 21, muted) +
        text(257, 505, "20 kg", 22, ink, 600) +
        text(42, 549, "Stock moved", 21, muted) +
        text(257, 549, "0 kg · Awaiting confirmation", 22, ink, 600),
      22.05,
    ),
  );
  const slide = (s, a, b) =>
    show(
      motion(s, "x", [
        [a, 212],
        [a + 0.47, 0, settle],
      ]),
      a,
      b,
      0.19,
    );
  return at(
    1193,
    212,
    group(
      nav +
        show(stock, 0, 8.79) +
        slide(delivery, 8.61, 17.71) +
        slide(other, 17.51, 21.22) +
        slide(drafts, 21.03, 26),
      'clip-path="url(#window)"',
    ),
  );
}
function scene(t) {
  time = t;
  let content =
    station() +
    motion(chat(), "x", [
      [20.28, 0],
      [21.33, -240],
      [22.11, -240],
      [23.08, 0, settle],
    ]) +
    motion(inventory(), "x", [
      [1.56, 218],
      [2.36, 0, settle],
    ]);
  content = zoom(content, 87, 529, [
    [0, 1.46],
    [1.52, 1.54],
    [2.36, 1, settle],
  ]);
  content = zoom(content, 1840, 529, [
    [20.28, 1],
    [21.33, 1.49],
    [22.11, 1.51],
    [23.08, 1, settle],
  ]);
  const stage = show(content, 0.001, 25.99, 0.19);
  return `<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1920 1080" role="img"><title>Odoo MCP</title><desc>Check mango stock, identify three deliveries at risk, and draft two internal fruit transfers.</desc>${defs}${backdrop()}${stage}</svg>`;
}
const { Worker, isMainThread, parentPort } = require("node:worker_threads");
async function build() {
  if (isMainThread) writeFileSync(out + "demo.svg", scene(null));
  if (isMainThread && process.argv.length === 2) return;
  const { Resvg } = require("@resvg/resvg-js");
  const font = {
    loadSystemFonts: false,
    fontFiles: ["segoeui", "seguisb", "segoeuib", "consola"].map(
      (n) => (process.env.FONT_DIR || "C:/Windows/Fonts") + "/" + n + ".ttf",
    ),
  };
  const render = (t, width) =>
    new Resvg(scene(t), {
      font,
      fitTo: { mode: "width", value: width },
    }).render();
  if (!isMainThread) {
    parentPort.on("message", (i) => {
      const pixels = render(i / fps, 1920).pixels;
      parentPort.postMessage(pixels);
    });
    return;
  }
  if (process.argv[2] !== "--video") {
    for (const t of process.argv.slice(2))
      writeFileSync("preview-" + t + ".png", render(+t, 1152).asPng());
    return;
  }
  const enc = spawn(
    process.env.FFMPEG || "ffmpeg",
    [
      "-loglevel",
      "error",
      "-y",
      "-f",
      "rawvideo",
      "-s",
      "1920x1080",
      "-pix_fmt",
      "rgba",
      "-r",
      String(fps),
      "-i",
      "-",
      "-c:v",
      "libx264",
      "-crf",
      "16",
      "-pix_fmt",
      "yuv420p",
      "-movflags",
      "+faststart",
      out + "launch.mp4",
    ],
    { stdio: ["pipe", "inherit", "inherit"] },
  );
  const done = once(enc, "close");
  // Keep a bounded number of frames in flight and encode in timeline order.
  const workers = Array.from({ length: 5 }, () => new Worker(__filename));
  try {
    for (let i = 0; i < duration * fps; i += workers.length) {
      const frames = await Promise.all(
        workers.slice(0, duration * fps - i).map(async (w, j) => {
          const next = once(w, "message");
          w.postMessage(i + j);
          return (await next)[0];
        }),
      );
      for (const frame of frames)
        if (!enc.stdin.write(frame)) await once(enc.stdin, "drain");
      if (i % 120 === 0) console.log(i / fps + "s");
    }
  } finally {
    for (const w of workers) await w.terminate();
    enc.stdin.end();
  }
  if ((await done)[0]) throw Error("Encoding failed");
}
build().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
