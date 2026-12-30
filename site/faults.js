import { dropdown, el, fmt, linearTicks, logo, segments, severity, svg, textWidth } from "./charts.js?v=6";

const OFFENDING = "#b91c1c";
const EXTRUSION = "#a3a3a3";
const TRAVEL = "#d4d4d4";
const INK = "#111111";

const imageUrl = (path) => (path && path.startsWith("evidence/") ? `data/${path}` : path);

const isHot = (fault, line) =>
  (line >= fault.gcode_line_start && line <= fault.gcode_line_end) ||
  (fault.gcode_snippet?.highlight_lines || []).includes(line);

function readMoves(fault) {
  const moves = [];
  let x = null;
  let y = null;
  for (const { n, text } of fault.gcode_snippet?.lines || []) {
    const code = text.split(";")[0];
    if (!/^\s*G0*[0-3]\b/i.test(code)) continue;
    const word = (letter) => {
      const found = code.match(new RegExp(`${letter}\\s*(-?\\d*\\.?\\d+)`, "i"));
      return found ? Number(found[1]) : null;
    };
    const nextX = word("X") ?? x;
    const nextY = word("Y") ?? y;
    if (x !== null && y !== null && nextX !== null && nextY !== null && (nextX !== x || nextY !== y)) {
      moves.push({ x1: x, y1: y, x2: nextX, y2: nextY, extrudes: (word("E") ?? 0) > 0, hot: isHot(fault, n) });
    }
    x = nextX;
    y = nextY;
  }
  return moves;
}

function diagram(fault, width, height) {
  const moves = readMoves(fault);
  const box = Array.isArray(fault.bbox_xy) && fault.bbox_xy.length === 4 ? fault.bbox_xy : null;
  const xs = moves.flatMap((move) => [move.x1, move.x2]).concat(box ? [box[0], box[2]] : []);
  const ys = moves.flatMap((move) => [move.y1, move.y2]).concat(box ? [box[1], box[3]] : []);
  if (!xs.length) return el("div", { class: "empty" }, "No image");
  const frame = { left: 48, right: width - 1, top: 32, bottom: height - 44 };
  const spanX = Math.max(...xs) - Math.min(...xs) + 2;
  const spanY = Math.max(...ys) - Math.min(...ys) + 2;
  const scale = Math.min((frame.right - frame.left) / spanX, (frame.bottom - frame.top) / spanY);
  const centerX = (Math.max(...xs) + Math.min(...xs)) / 2;
  const centerY = (Math.max(...ys) + Math.min(...ys)) / 2;
  const middleX = (frame.left + frame.right) / 2;
  const middleY = (frame.top + frame.bottom) / 2;
  const atX = (value) => middleX + (value - centerX) * scale;
  const atY = (value) => middleY - (value - centerY) * scale;
  const reachX = (frame.right - frame.left) / 2 / scale;
  const reachY = (frame.bottom - frame.top) / 2 / scale;
  const root = svg("svg", {
    class: "diagram",
    width,
    height,
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
    "aria-label": fault.metric_label || fmt.words(fault.fault_class),
  });
  for (const tick of linearTicks(centerX - reachX, centerX + reachX, Math.max(3, width / 110))) {
    root.append(
      svg("line", { x1: atX(tick), x2: atX(tick), y1: frame.top, y2: frame.bottom, stroke: "#f0f0f0" }),
      svg("line", { x1: atX(tick), x2: atX(tick), y1: frame.bottom, y2: frame.bottom + 4, stroke: "#a3a3a3" }),
      svg("text", { x: Math.min(atX(tick), width - 12), y: frame.bottom + 18, "text-anchor": "middle" }, String(tick)),
    );
  }
  for (const tick of linearTicks(centerY - reachY, centerY + reachY, Math.max(3, height / 70))) {
    root.append(
      svg("line", { x1: frame.left, x2: frame.right, y1: atY(tick), y2: atY(tick), stroke: "#f0f0f0" }),
      svg("line", { x1: frame.left - 4, x2: frame.left, y1: atY(tick), y2: atY(tick), stroke: "#a3a3a3" }),
      svg("text", { x: frame.left - 8, y: atY(tick) + 4, "text-anchor": "end" }, String(tick)),
    );
  }
  const bead = Math.min(12, Math.max(2, 0.45 * scale));
  for (const move of [...moves].sort((a, b) => a.hot - b.hot)) {
    root.append(
      svg("line", {
        x1: atX(move.x1),
        y1: atY(move.y1),
        x2: atX(move.x2),
        y2: atY(move.y2),
        stroke: move.hot ? OFFENDING : move.extrudes ? EXTRUSION : TRAVEL,
        "stroke-width": move.extrudes ? bead : 1.5,
        "stroke-dasharray": move.extrudes ? null : "4 4",
        "stroke-linecap": move.extrudes ? "round" : null,
      }),
    );
  }
  if (box) {
    root.append(
      svg("rect", {
        x: atX(box[0]) - bead,
        y: atY(box[3]) - bead,
        width: (box[2] - box[0]) * scale + bead * 2,
        height: (box[3] - box[1]) * scale + bead * 2,
        fill: "none",
        stroke: INK,
        "stroke-dasharray": "3 3",
      }),
    );
  }
  root.append(
    svg("rect", {
      x: frame.left,
      y: frame.top,
      width: frame.right - frame.left,
      height: frame.bottom - frame.top,
      fill: "none",
      stroke: "#a3a3a3",
    }),
    svg("text", { x: middleX, y: height - 8, "text-anchor": "middle" }, "X (mm)"),
    svg("text", { x: 12, y: middleY, "text-anchor": "middle", transform: `rotate(-90 12 ${middleY})` }, "Y (mm)"),
  );
  const legend = [
    ["Fault", { stroke: OFFENDING, "stroke-width": 4 }],
    ["Extrusion", { stroke: EXTRUSION, "stroke-width": 4 }],
    ["Travel", { stroke: TRAVEL, "stroke-width": 1.5, "stroke-dasharray": "4 4" }],
    ["Bounds", { stroke: INK, "stroke-dasharray": "3 3" }],
  ];
  let left = frame.left;
  legend.forEach(([label, style]) => {
    root.append(
      svg("line", { x1: left, x2: left + 20, y1: 14, y2: 14, ...style }),
      svg("text", { x: left + 26, y: 18 }, label),
    );
    left += 26 + textWidth(label) + (width < 480 ? 6 : 20);
  });
  return root;
}

function openViewer(fault, title, usesImage) {
  const viewer = document.getElementById("viewer");
  const body = document.getElementById("viewer-body");
  document.getElementById("viewer-title").textContent = title;
  body.replaceChildren();
  viewer.showModal();
  if (usesImage) {
    const image = el("img", { src: imageUrl(fault.image), alt: fault.metric_label || title });
    image.addEventListener("click", () => image.classList.toggle("full"));
    body.append(image);
  } else {
    body.append(diagram(fault, body.clientWidth, body.clientHeight));
  }
}

async function copy(text, button) {
  let copied = false;
  try {
    await navigator.clipboard.writeText(text);
    copied = true;
  } catch {
    const area = el("textarea", { style: "position:fixed;left:-9999px" });
    area.value = text;
    document.body.append(area);
    area.select();
    copied = document.execCommand("copy");
    area.remove();
  }
  button.textContent = copied ? "Copied" : "Failed";
  setTimeout(() => (button.textContent = "Copy"), 1500);
}

const metricValue = (value) => {
  if (value === null || value === undefined) return "–";
  if (typeof value === "number") return value.toLocaleString("en-US", { maximumFractionDigits: 3 });
  return typeof value === "object" ? JSON.stringify(value) : String(value);
};

const UNITS = { mm: "mm", mm2: "mm²", mm3: "mm³", mm_s: "mm/s", mm_s2: "mm/s²", pct: "%" };

function metricName(key) {
  const unit = Object.keys(UNITS)
    .sort((a, b) => b.length - a.length)
    .find((name) => key.endsWith(`_${name}`));
  return unit ? `${fmt.words(key.slice(0, -unit.length - 1))} (${UNITS[unit]})` : fmt.words(key);
}

function highlight(text) {
  const cut = text.indexOf(";");
  const code = cut < 0 ? text : text.slice(0, cut);
  const note = cut < 0 ? "" : text.slice(cut);
  const opcode = code.match(/^\s*G0*[01]\b/i)?.[0] || "";
  return [
    opcode ? el("span", { class: "opcode" }, opcode) : null,
    code.slice(opcode.length),
    note ? el("span", { class: /^;\s*(TYPE|FEATURE)/i.test(note) ? "type" : "muted" }, note) : null,
  ];
}

const wordsTitle = (value) => {
  const text = fmt.words(value);
  return text.charAt(0).toUpperCase() + text.slice(1);
};

const sentence = (text) =>
  text ? text.charAt(0).toUpperCase() + text.slice(1).replace(/\bmm([23])\b/g, (_, power) => (power === "2" ? "mm²" : "mm³")) : "";

function measures(fault) {
  const { value, limit, count, unit, ...rest } = fault.metrics || {};
  const suffix = unit ? UNITS[unit] || unit : "";
  return [
    ...(value === undefined ? [] : [["Measured", metricValue(value), suffix]]),
    ...(limit === undefined ? [] : [["Limit", metricValue(limit), suffix]]),
    ...(count === undefined ? [] : [["Count", metricValue(count), ""]]),
    ...Object.entries(rest).map(([key, amount]) => [wordsTitle(metricName(key)), metricValue(amount), ""]),
  ];
}

function proof(fault, ctx) {
  const slicer = ctx.slicerTitle(fault.slicer);
  const model = ctx.caseTitle(fault.case);
  const box = fault.bbox_xy;
  const span = (low, high) => `${fmt.number(low, 2)} – ${fmt.number(high, 2)}`;
  const source = ctx.data.slicers.find((item) => item.name === fault.slicer) || { name: fault.slicer };
  const facts = [
    ["Model", model, ""],
    ["Severity", severity(fault.severity), ""],
    ["Layer", metricValue(fault.layer_index), ""],
    ["Z", fmt.number(fault.z_mm, 2), "mm"],
    ...measures(fault),
    ["X", box ? span(box[0], box[2]) : "–", box ? "mm" : ""],
    ["Y", box ? span(box[1], box[3]) : "–", box ? "mm" : ""],
    ["Support", fault.support_mode || "–", ""],
  ];

  let usesImage = Boolean(fault.image);
  const title = `${slicer}, ${model}, ${fmt.words(fault.fault_class)}`;
  const visual = el("button", {
    type: "button",
    class: "visual",
    "aria-label": "Enlarge",
    onclick: () => openViewer(fault, title, usesImage),
  });
  const drawFallback = () => {
    usesImage = false;
    visual.replaceChildren(diagram(fault, Math.max(300, visual.clientWidth), visual.clientHeight));
  };
  if (usesImage) {
    const image = el("img", { src: imageUrl(fault.image), alt: fault.metric_label || title });
    image.addEventListener("error", drawFallback);
    visual.append(image);
  }

  const lines = fault.gcode_snippet?.lines || [];
  const copyButton = el(
    "button",
    { type: "button", onclick: (event) => copy(lines.map((line) => line.text).join("\n"), event.currentTarget) },
    "Copy",
  );
  const range =
    fault.gcode_line_start === fault.gcode_line_end || !fault.gcode_line_end
      ? `${fault.gcode_line_start ?? "–"}`
      : `${fault.gcode_line_start ?? "–"} – ${fault.gcode_line_end}`;
  const node = el(
    "div",
    { class: "proof" },
    el(
      "div",
      { class: "heading" },
      logo(source, 24),
      el("h2", null, wordsTitle(fault.fault_class)),
      el("span", { class: "muted" }, slicer),
    ),
    el(
      "dl",
      { class: "strip" },
      facts.map(([label, value, unit]) => el("div", null, el("dt", null, label), el("dd", null, value, unit ? ` ${unit}` : null))),
    ),
    fault.metric_label ? el("p", null, sentence(fault.metric_label)) : null,
    visual,
    el(
      "section",
      null,
      el(
        "div",
        { class: "bar" },
        el("h2", null, "G-code"),
        el("span", { class: "muted num" }, range),
        lines.length ? copyButton : null,
      ),
      lines.length
        ? el(
            "div",
            { class: "listing" },
            el(
              "table",
              { class: "code" },
              el(
                "tbody",
                null,
                lines.map((line) =>
                  el(
                    "tr",
                    { class: isHot(fault, line.n) ? "hot" : null },
                    el("td", null, String(line.n)),
                    el("td", null, highlight(line.text)),
                  ),
                ),
              ),
            ),
          )
        : el("div", { class: "empty" }, "No G-code"),
    ),
  );
  return { node, mounted: () => usesImage || drawFallback(), resized: () => usesImage || drawFallback() };
}

const rank = { major: 0, minor: 1 };
let redraw = null;
window.addEventListener("resize", () => redraw && redraw());

export function stopFaults() {
  redraw = null;
}

export function renderFaults(ctx) {
  const { state, data } = ctx;
  const all = data.faults;
  const unique = (field) => [...new Set(all.map((fault) => fault[field]).filter(Boolean))].sort();
  const classes = [
    ...new Set(
      all.filter((fault) => state.category === "all" || fault.category === state.category).map((fault) => fault.fault_class),
    ),
  ].sort();
  const cls = classes.includes(state.cls) ? state.cls : "all";
  const shown = ctx
    .visibleFaults()
    .filter(
      (fault) =>
        (state.slicer === "all" || fault.slicer === state.slicer) &&
        (state.category === "all" || fault.category === state.category) &&
        (cls === "all" || fault.fault_class === cls) &&
        (state.severity === "all" || fault.severity === state.severity),
    )
    .sort(
      (a, b) =>
        (rank[a.severity] ?? 2) - (rank[b.severity] ?? 2) ||
        ctx.slicerTitle(a.slicer).localeCompare(ctx.slicerTitle(b.slicer)) ||
        ctx.caseTitle(a.case).localeCompare(ctx.caseTitle(b.case)) ||
        a.layer_index - b.layer_index,
    );
  const current = shown.find((fault) => fault.id === state.fault) || shown[0];
  const detail = current ? proof(current, ctx) : null;
  const pick = (field) => (value) => ctx.set({ [field]: value, fault: "" });
  const words = (values) => values.map((value) => [value, fmt.words(value)]);
  const categories = [
    ...new Set(["geometry", "volume", "air_grounding", "supports", "firmware_motion", ...unique("category")]),
  ];
  const step = (event) => {
    const offset = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!offset || !current) return;
    event.preventDefault();
    const next = shown[shown.indexOf(current) + offset];
    if (!next) return;
    ctx.set({ fault: next.id });
    const button = document.querySelector('.fault-list [aria-current="true"]');
    button.focus({ preventScroll: true });
    button.scrollIntoView({ block: "nearest" });
  };
  const node = el(
    "div",
    null,
    el(
      "div",
      { class: "controls" },
      segments(
        "Category",
        [
          ["all", "All"],
          ...categories.map((category) => [category, wordsTitle(category)]),
        ],
        state.category,
        (category) => ctx.set({ category, cls: "all", fault: "" }),
        "fault-category",
      ),
      segments("Severity", [["all", "All"], ["major", "Major"], ["minor", "Minor"]], state.severity, pick("severity"), "fault-severity"),
      dropdown(
        "Slicer",
        [["all", "All slicers"], ...data.slicers.map((slicer) => [slicer.name, slicer.display_name])],
        state.slicer,
        pick("slicer"),
        "fault-slicer",
      ),
      dropdown("Class", [["all", "All classes"], ...words(classes)], cls, pick("cls"), "fault-class"),
    ),
    el(
      "div",
      { class: "explorer" },
      el(
        "div",
        null,
        el("div", { class: "count" }, `${shown.length} ${shown.length === 1 ? "fault" : "faults"}`),
        el(
          "div",
          { class: "fault-list", "data-scroll": "faults", onkeydown: step },
          shown.map((fault) => {
            const source = data.slicers.find((item) => item.name === fault.slicer) || { name: fault.slicer };
            return el(
              "button",
              {
                type: "button",
                "data-key": `fault:${fault.id}`,
                "aria-current": fault === current ? "true" : null,
                onclick: () => ctx.set({ fault: fault.id }),
              },
              logo(source, 18),
              el("b", null, wordsTitle(fault.fault_class)),
              severity(fault.severity),
              el("span", null, ctx.slicerTitle(fault.slicer)),
              el("span", { class: "muted num" }, `Z ${fmt.number(fault.z_mm, 2)} mm`),
              el("span", { class: "muted" }, ctx.caseTitle(fault.case)),
            );
          }),
        ),
      ),
      detail ? detail.node : el("div", { class: "empty" }, "No faults"),
    ),
  );
  redraw = detail?.resized || null;
  const reach = () => {
    const chosen = document.querySelector('.fault-list [aria-current="true"]');
    if (!ctx.entering || !state.fault || !chosen) return;
    const list = chosen.parentElement;
    list.scrollTop += chosen.getBoundingClientRect().top - list.getBoundingClientRect().top - list.clientHeight / 3;
  };
  return {
    node,
    mounted: () => {
      detail?.mounted();
      reach();
    },
  };
}
