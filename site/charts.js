const SVG = "http://www.w3.org/2000/svg";

function build(node, props, children) {
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.setAttribute("class", value);
    else if (key === "selected" || (key === "value" && node.tagName !== "BUTTON")) node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

export const el = (tag, props, ...children) => build(document.createElement(tag), props, children);
export const svg = (tag, props, ...children) => build(document.createElementNS(SVG, tag), props, children);

export const present = (value) => typeof value === "number" && Number.isFinite(value);

export function median(values) {
  const sorted = values.filter(present).sort((a, b) => a - b);
  if (!sorted.length) return null;
  const mid = sorted.length >> 1;
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

export function mean(values) {
  const found = values.filter(present);
  return found.length ? found.reduce((sum, value) => sum + value, 0) / found.length : null;
}

export function geomean(values) {
  const average = mean(values.filter((value) => value > 0).map(Math.log));
  return average === null ? null : Math.exp(average);
}

const NONE = "–";
const fixed = (value, digits) =>
  value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });

export const fmt = {
  number: (value, digits = 0) => (present(value) ? fixed(value, digits) : NONE),
  ms: (value) => (present(value) ? fixed(value, value < 100 ? 1 : 0) : NONE),
  size: (value) => (present(value) ? fixed(value, value < 10 ? 2 : 1) : NONE),
  ratio: (value) => (present(value) ? `${fixed(value, 2)}x` : NONE),
  signed: (value, digits = 1) => {
    if (!present(value)) return NONE;
    const text = fixed(Math.abs(value), digits);
    if (Number(text.replaceAll(",", "")) === 0) return text;
    return `${value > 0 ? "+" : "−"}${text}`;
  },
  duration: (seconds) => {
    if (!present(seconds)) return NONE;
    const minutes = Math.round(seconds / 60);
    return minutes >= 60 ? `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m` : `${minutes}m`;
  },
  words: (value) => (value ? String(value).replaceAll("_", " ") : NONE),
};

export function segments(label, options, current, pick, key) {
  return el(
    "div",
    { class: "field", role: "group", "aria-label": label },
    el("span", null, label),
    el(
      "div",
      { class: "segments" },
      options.map(([value, text, props]) =>
        el(
          "button",
          {
            type: "button",
            "data-key": `${key}:${value}`,
            "aria-pressed": String(value === current),
            onclick: () => pick(value),
            ...props,
          },
          text,
        ),
      ),
    ),
  );
}

export function dropdown(label, options, current, pick, key) {
  return el(
    "label",
    { class: "field" },
    el("span", null, label),
    el(
      "select",
      { "data-key": key, onchange: (event) => pick(event.target.value) },
      options.map(([value, text]) => el("option", { value, selected: value === current }, text)),
    ),
  );
}

const FILAMENTS = {
  bambustudio: "#0b8a4b",
  bambu_wasm: "#4fd09a",
  curaengine: "#1f56e0",
  curawasm: "#86a8ff",
  orcaslicer: "#0a7ea0",
  orca_wasm: "#3cc4e6",
  pancakeasm: "#fb5a1c",
  pancakeslicer: "#f2ab12",
  pancakewasm: "#a85a0a",
  makoslicer: "#c2123f",
  mica: "#f78bb4",
  prusaslicer: "#7a2fd6",
  superslicer: "#d433b8",
  kirimoto: "#8fbd12",
  gladius: "#4b5563",
};
const SPARES = ["#e2725b", "#5b8c5a", "#5e60ce", "#b08968", "#118ab2", "#9d4edd", "#d62839", "#6a994e"];

export const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export function filament(name) {
  if (FILAMENTS[name]) return FILAMENTS[name];
  let sum = 0;
  for (const letter of String(name)) sum = (sum * 31 + letter.charCodeAt(0)) >>> 0;
  return SPARES[sum % SPARES.length];
}

export const paint = (name) => `--c:${filament(name)}`;

const LOGO_SLICERS = new Set([
  "orcaslicer", "orca_wasm", "prusaslicer", "bambustudio", "bambu_wasm",
  "curaengine", "curawasm", "superslicer", "pancakeslicer", "pancakeasm",
  "pancakewasm", "mica", "gladius", "macslice", "kirimoto", "makoslicer",
]);

function fallbackSpool(slicer, size) {
  const props = { class: "icon", width: size, height: size, viewBox: "0 0 24 26", style: paint(slicer.name), "aria-hidden": "true" };
  if (slicer.kind === "wasm") {
    const side = (top, tall, left) => {
      const x = left ? 2 : 22;
      return `M${x} ${top}L12 ${top + 5.5}v${tall}L${x} ${top + tall}z`;
    };
    return svg(
      "svg",
      props,
      [16.4, 12.3].map((top) => [
        svg("path", { class: "f1", d: side(top - 1, 3.6, true) }),
        svg("path", { class: "f3", d: side(top - 1, 3.6, false) }),
      ]).flat(),
      svg(
        "g",
        { class: "lid" },
        svg("path", { class: "f1", d: side(7.2, 3.6, true) }),
        svg("path", { class: "f3", d: side(7.2, 3.6, false) }),
        svg("path", { class: "f0", d: "M12 1.700L22 7.200L12 12.700L2 7.200z" }),
      ),
    );
  }
  return svg(
    "svg",
    props,
    svg("circle", { class: "rim", cx: 12, cy: 14.2, r: 11 }),
    svg("circle", { class: "flange", cx: 12, cy: 12, r: 11 }),
    svg(
      "g",
      { class: "reel" },
      svg("circle", { class: "f1", cx: 12, cy: 12, r: 9.2 }),
      svg("circle", { class: "strand", cx: 12, cy: 12, r: 7.6 }),
      svg("circle", { class: "strand", cx: 12, cy: 12, r: 6 }),
      svg("circle", { class: "hub", cx: 12, cy: 12, r: 4.4 }),
      [0, 120, 240].map((turn) =>
        svg("circle", { class: "hole", cx: 12, cy: 9.7, r: 1, transform: `rotate(${turn} 12 12)` }),
      ),
    ),
  );
}

export function spool(slicer, size = 22) {
  if (!slicer?.name || !LOGO_SLICERS.has(slicer.name)) return fallbackSpool(slicer || { name: "unknown" }, size);
  const isWasm = slicer.kind === "wasm";
  const wrap = el("span", {
    class: `slicer-mark${isWasm ? " wasm" : ""}${size >= 40 ? " large" : ""}`,
    style: `${paint(slicer.name)};width:${size}px;height:${size}px`,
    "aria-hidden": "true",
  });
  const img = el("img", { class: "slicer-logo", src: `logos/${slicer.name}.png`, alt: "", decoding: "async" });
  img.addEventListener("error", () => wrap.replaceWith(fallbackSpool(slicer, size)), { once: true });
  wrap.append(img);
  if (isWasm && size >= 26) wrap.append(el("span", { class: "wasm-pip" }, "W"));
  return wrap;
}

export function bead(percent, color) {
  return el(
    "span",
    { class: present(percent) ? "track" : "track none", "aria-hidden": "true" },
    present(percent) ? el("span", { class: "bead", style: `--w:${percent.toFixed(2)}%${color ? `;--c:${color}` : ""}` }) : null,
  );
}

export function logScale(values) {
  const known = values.filter((value) => present(value) && value > 0);
  if (!known.length) return () => null;
  const low = Math.log(Math.min(...known));
  const span = Math.log(Math.max(...known)) - low;
  return (value) => (present(value) && value > 0 ? 5 + 95 * (span ? (Math.log(value) - low) / span : 1) : null);
}

const STACKS = {
  clean: [[2, 11.6], [2, 8.4], [2, 5.2], [2, 2]],
  minor: [[2, 11.6], [2, 8.4], [3.8, 5.2], [2, 2]],
  major: [[1, 11.6], [1, 8.4], [4.6, 5.2], [4.6, 2]],
  failed: [[2, 11.6]],
  none: [],
};

export function printTile(status, size = 16) {
  return svg(
    "svg",
    { class: `print ${status}`, width: size, height: (size * 17) / 15, viewBox: "0 0 15 17", "aria-hidden": "true" },
    svg("rect", { class: "bed", x: 0.5, y: 15.2, width: 14, height: 1.4, rx: 0.7 }),
    STACKS[status].map(([x, y]) => svg("rect", { class: "strip", x, y, width: 10.4, height: 2.9, rx: 1.2 })),
  );
}

const GLYPHS = {
  double_extrusion: ["2,18,20", "2,14,20", "2,10,14", "8,7.500,14,x"],
  overfill: ["5,18,14", "5,14,14", "1,10,22,x", "5,6,14"],
  hollow_slit_wall: ["2,18,8", "14,18,8", "2,14,8", "14,14,8", "2,10,8", "14,10,8", "2,6,20,x"],
  free_bridge_end: ["2,18,6", "2,14,6", "2,10,6", "2,6,19,x"],
  floating_extrusion: ["3,18,18", "3,14,18", "6,6,12,x"],
  welded_support: ["2,18,9", "2,14,9", "2,10,9", "11,18,3,x", "11,14,3,x", "14,18,8,s", "14,14,8,s"],
  mid_air_support: ["2,18,20", "7,10,10,x", "7,6,10,x"],
  stray_exterior_support: ["2,18,11", "2,14,11", "2,10,11", "17,18,5,x", "17,14,5,x"],
  stray_plastic: ["2,18,12", "2,14,12", "2,10,12", "18,18,4,x"],
  missing_island: ["2,18,20", "2,14,6", "2,10,6", "16,14,6,o", "16,10,6,o"],
};

export const CATEGORY = {
  geometry: "#1f56e0",
  volume: "#d9480f",
  air_grounding: "#0a7ea0",
  supports: "#7a2fd6",
  firmware_motion: "#b8268f",
};

export function glyph(fault, size = 28) {
  const strips = GLYPHS[fault.fault_class] || ["2,18,14", "2,14,14", "7,10,14,x", "7,6,14,x"];
  return svg(
    "svg",
    {
      class: "glyph",
      width: size,
      height: size,
      viewBox: "0 2.5 24 22",
      style: `--c:${CATEGORY[fault.category] || "#4b5563"}`,
      "aria-hidden": "true",
    },
    strips.map((strip) => {
      const [x, y, width, role] = strip.split(",");
      return svg("rect", { class: `strip ${role || ""}`, x, y, width, height: 3.5, rx: Math.min(1.6, width / 2) });
    }),
  );
}

export function faultChip(faults, open) {
  const major = faults.some((fault) => fault.severity === "major");
  return el(
    "button",
    {
      type: "button",
      class: `chip ${major ? "major" : "minor"}`,
      onclick: (event) => {
        event.stopPropagation();
        open(faults[0]);
      },
    },
    glyph(faults[0], 16),
    fmt.words(faults[0].fault_class),
    faults.length > 1 ? el("b", null, `x${faults.length}`) : null,
  );
}

export function groupFaults(faults) {
  const groups = new Map();
  for (const fault of faults) groups.set(fault.fault_class, [...(groups.get(fault.fault_class) || []), fault]);
  return [...groups.values()];
}

export const severity = (level) => el("span", { class: `sev ${level}` }, level);

export function skyline(items, pick) {
  const step = 11;
  const wide = 8;
  const deep = 4;
  const tall = 66;
  const width = items.length * step + deep + 4;
  const floor = tall + deep + 2;
  return svg(
    "svg",
    { class: "skyline", width, height: floor + 5, viewBox: `0 0 ${width} ${floor + 5}`, "aria-hidden": "true" },
    svg("path", { class: "deck", d: `M0 ${floor}l${deep + 2} ${-deep - 2}h${width - deep - 2}l${-deep - 2} ${deep + 2}z` }),
    svg("rect", { class: "lip", x: 0, y: floor, width: width - deep - 2, height: 3 }),
    svg("path", { class: "lip side", d: `M${width - deep - 2} ${floor}l${deep + 2} ${-deep - 2}v3l${-deep - 2} ${deep + 2}z` }),
    items.map((item, index) => {
      const x = 2 + index * step;
      const high = Math.max(4, item.share * tall);
      const y = floor - 1 - high;
      const lines = [];
      for (let line = floor - 5; line > y + 2; line -= 4) lines.push(`M${x} ${line}h${wide}`);
      return svg(
        "g",
        {
          class: "tower",
          style: `${paint(item.name)};--i:${index}`,
          "data-spool": item.name,
          onclick: (event) => {
            event.stopPropagation();
            pick(item.name);
          },
          onpointermove: (event) => showTip(event, el("div", { class: "tip-name" }, item.title), el("div", null, item.text)),
          onpointerleave: hideTooltip,
        },
        svg("rect", { class: "hit", x: x - 1, y: 0, width: step, height: floor }),
        svg("path", { class: "f3", d: `M${x + wide} ${y}l${deep} ${-deep}v${high}l${-deep} ${deep}z` }),
        svg("path", { class: "f0", d: `M${x} ${y}l${deep} ${-deep}h${wide}l${-deep} ${deep}z` }),
        svg("rect", { class: "f1", x, y, width: wide, height: high }),
        svg("path", { class: "seam", d: lines.join("") }),
      );
    }),
  );
}

const SHAPES = {
  leaderboard: { sides: 4 },
  charts: { sides: 6, radius: (t) => 0.78 + 0.26 * Math.cos(t * 5), turn: (t) => t * 1.2 },
  faults: { sides: 4, shift: (t) => (t > 0.55 ? 0.42 : 0) },
  compare: { sides: 26, radius: (t) => (t < 0.18 || t > 0.8 ? 1.08 : 0.7) },
  pyramid: { sides: 4, radius: (t) => 1.1 - t * 0.95 },
  twist: { sides: 3, radius: () => 1.1, turn: (t) => t * 1.6 },
  dome: { sides: 26, radius: (t) => 1.1 * Math.sqrt(1 - t * t * 0.96) },
  vase: { sides: 8, radius: (t) => 0.62 + 0.42 * Math.sin(t * 3.4 + 0.4), turn: (t) => t * 0.7 },
};
export const SHAPE_NAMES = Object.keys(SHAPES);
export const COLORS = Object.values(FILAMENTS);

export function emblem(host, name) {
  const { sides, radius = () => 1, turn = () => 0, shift = () => 0 } = SHAPES[name] || SHAPES.leaderboard;
  const layers = 13;
  const pitch = 3.5;
  const project = (x, y, z) => [60 + (x - y) * 0.866, 88 + (x + y) * 0.5 - z];
  const path = (corners) => `M${corners.map((corner) => project(...corner).map((value) => value.toFixed(2)).join(" ")).join("L")}z`;
  const shade = (percent) => `fill:color-mix(in oklab,var(--filament),#000 ${percent.toFixed(0)}%)`;
  const plate = 33;
  const root = svg("svg", { viewBox: "0 0 120 128", "aria-hidden": "true" });
  root.append(
    svg("path", { class: "plate-side", d: path([[-plate, plate, 0], [plate, plate, 0], [plate, plate, -4], [-plate, plate, -4]]) }),
    svg("path", { class: "plate-side dark", d: path([[plate, plate, 0], [plate, -plate, 0], [plate, -plate, -4], [plate, plate, -4]]) }),
    svg("path", { class: "plate", d: path([[-plate, -plate, 0], [plate, -plate, 0], [plate, plate, 0], [-plate, plate, 0]]) }),
  );
  for (let line = -22; line <= 22; line += 11) {
    root.append(
      svg("path", { class: "plate-grid", d: path([[line, -plate, 0], [line, plate, 0]]) }),
      svg("path", { class: "plate-grid", d: path([[-plate, line, 0], [plate, line, 0]]) }),
    );
  }
  root.append(
    svg("path", { class: "axis x", d: path([[-plate, plate, 0], [-plate + 17, plate, 0]]) }),
    svg("path", { class: "axis y", d: path([[-plate, plate, 0], [-plate, plate - 17, 0]]) }),
    svg("path", { class: "axis z", d: path([[-plate, plate, 0], [-plate, plate, 17]]) }),
  );
  for (let layer = 0; layer < layers; layer += 1) {
    const t = layer / (layers - 1);
    const size = 23 * radius(t);
    const base = layer * pitch;
    const corners = Array.from({ length: sides }, (_, index) => {
      const angle = Math.PI / 4 + turn(t) + (index * 2 * Math.PI) / sides;
      return [Math.cos(angle) * size + shift(t) * 23, Math.sin(angle) * size - shift(t) * 10];
    });
    const group = svg("g", { class: "layer", style: `--i:${layer}` });
    corners.forEach(([x1, y1], index) => {
      const [x2, y2] = corners[(index + 1) % sides];
      const length = Math.hypot(x2 - x1, y2 - y1) || 1;
      const nx = (y2 - y1) / length;
      const ny = (x1 - x2) / length;
      if (nx + ny <= 0) return;
      const dark = 4 + ((nx - ny) / 1.414 + 1) * 15;
      const quad = (low, high) => path([[x1, y1, low], [x2, y2, low], [x2, y2, high], [x1, y1, high]]);
      group.append(
        svg("path", { d: quad(base, base + 1), style: shade(dark + 18) }),
        svg("path", { d: quad(base + 0.9, base + pitch), style: shade(dark) }),
      );
    });
    group.append(svg("path", { class: "lid", d: path(corners.map(([x, y]) => [x, y, base + pitch])) }));
    root.append(group);
  }
  const top = layers * pitch;
  const nozzle = svg(
    "g",
    { class: "nozzle" },
    svg("rect", { class: "heater", x: 52, y: 66, width: 16, height: 9, rx: 1 }),
    svg("rect", { class: "fan", x: 55, y: 59, width: 10, height: 7 }),
    svg("path", { class: "brass", d: "M55 75h10l-3.500 6h-3z" }),
  );
  root.append(nozzle);
  const rest = `translate(0px, ${-top - 2}px)`;
  nozzle.style.transform = rest;
  host.replaceChildren(root);
  if (still) return;
  const frames = [];
  for (let layer = 0; layer < layers; layer += 1) {
    const reach = 17 * radius(layer / (layers - 1));
    const lift = -layer * pitch + 3;
    frames.push(
      { transform: `translate(${layer % 2 ? reach : -reach}px, ${lift}px)` },
      { transform: `translate(${layer % 2 ? -reach : reach}px, ${lift}px)` },
    );
  }
  frames.push({ transform: rest });
  nozzle.animate(frames, { duration: layers * 85 + 160, easing: "linear" });
}

function placeTip(tip, x, y) {
  tip.hidden = false;
  const left = x + 14 + tip.offsetWidth > window.innerWidth ? x - 14 - tip.offsetWidth : x + 14;
  const top = y + 14 + tip.offsetHeight > window.innerHeight ? y - 14 - tip.offsetHeight : y + 14;
  tip.style.left = `${Math.max(4, left)}px`;
  tip.style.top = `${Math.max(4, top)}px`;
}

export function showTip(event, ...children) {
  const tip = document.getElementById("tooltip");
  tip.replaceChildren(...children.filter(Boolean));
  const anchor = event.type === "focus" ? event.currentTarget.getBoundingClientRect() : null;
  placeTip(tip, anchor ? anchor.right : event.clientX, anchor ? anchor.bottom : event.clientY);
}

export function hideTooltip() {
  document.getElementById("tooltip").hidden = true;
}

export function linearTicks(low, high, count) {
  const rough = (high - low) / count;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((unit) => unit * power).find((unit) => unit >= rough);
  const ticks = [];
  for (let index = Math.ceil(low / step); index * step <= high + step * 1e-9; index += 1) {
    ticks.push(Number((index * step).toPrecision(12)));
  }
  return ticks;
}

function logTicks(low, high, units) {
  const ticks = [];
  for (let power = Math.floor(Math.log10(low)); power <= Math.ceil(Math.log10(high)); power += 1) {
    for (const unit of units) {
      const tick = Number((unit * 10 ** power).toPrecision(12));
      if (tick >= low && tick <= high) ticks.push(tick);
    }
  }
  return ticks;
}

function makeAxis(values, log, start, end, count, ceiling) {
  let low = Math.min(...values);
  let high = Math.max(...values);
  if (log) {
    const pad = Math.max((Math.log10(high) - Math.log10(low)) * 0.08, 0.08);
    low = 10 ** (Math.log10(low) - pad);
    high = 10 ** (Math.log10(high) + pad);
    const span = Math.log(high / low);
    const wide = Math.log10(high / low) > 2.2;
    return {
      ticks: logTicks(low, high, wide ? [1] : [1, 2, 5]),
      minor: logTicks(low, high, [1, 2, 3, 4, 5, 6, 7, 8, 9]),
      at: (value) => start + (Math.log(value / low) / span) * (end - start),
    };
  }
  const pad = Math.max((high - low) * 0.1, high * 0.01, 0.01);
  low = ceiling ? low - pad : 0;
  high += pad;
  const fits = (tick) => !ceiling || tick <= ceiling;
  const ticks = linearTicks(low, high, count).filter(fits);
  const step = ticks.length > 1 ? (ticks[1] - ticks[0]) / 5 : 1;
  const minor = [];
  for (let index = Math.ceil(low / step); index * step <= high; index += 1) if (fits(index * step)) minor.push(index * step);
  return { ticks, minor, at: (value) => start + ((value - low) / (high - low)) * (end - start) };
}

export function paretoFrontier(points, higherIsBetter) {
  const sign = higherIsBetter ? -1 : 1;
  const sorted = [...points].sort((a, b) => a.x - b.x || sign * (a.y - b.y));
  let best = Infinity;
  return sorted.filter((point) => {
    if (sign * point.y >= best) return false;
    best = sign * point.y;
    return true;
  });
}

const measureContext = document.createElement("canvas").getContext("2d");

export function textWidth(text) {
  measureContext.font = "600 12px Inter, system-ui, -apple-system, 'Segoe UI', Arial, sans-serif";
  return measureContext.measureText(text).width;
}

const overlap = (a, b) =>
  Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) *
  Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));

const COMPASS = [[1, 0], [-1, 0], [0, -1], [0, 1], [0.8, -0.8], [0.8, 0.8], [-0.8, -0.8], [-0.8, 0.8]];

function placeLabels(points, bounds, corners, pinned) {
  const taken = points.map(({ px, py }) => ({ left: px - 9, right: px + 9, top: py - 9, bottom: py + 12, weight: 1 }));
  for (let index = 1; index < corners.length; index += 1) {
    const [fromX, fromY] = corners[index - 1];
    const [toX, toY] = corners[index];
    taken.push({
      left: Math.min(fromX, toX) - 5,
      right: Math.max(fromX, toX) + 5,
      top: Math.min(fromY, toY) - 5,
      bottom: Math.max(fromY, toY) + 5,
      weight: 0.35,
    });
  }
  for (const point of points) {
    const width = textWidth(point.name);
    const { px, py } = point;
    let choice = null;
    for (const reach of [13, 27, 42, 58]) {
      for (const [dx, dy] of COMPASS) {
        const x = px + dx * reach;
        const y = py + dy * (reach + (dx ? 0 : 3)) + 1;
        const left = dx > 0 ? x : dx < 0 ? x - width : x - width / 2;
        const box = { left: left - 2, right: left + width + 2, top: y - 7, bottom: y + 7 };
        const outside =
          Math.max(0, bounds.left + 3 - box.left) +
          Math.max(0, box.right - bounds.right + 3) +
          Math.max(0, bounds.top + 3 - box.top) +
          Math.max(0, box.bottom - bounds.bottom + 3);
        const cost =
          outside * 100 + (reach - 13) * 0.6 + taken.reduce((sum, other) => sum + overlap(box, other) * other.weight, 0);
        if (!choice || cost < choice.cost) choice = { cost, box, left, baseline: y + 4, reach, x, y };
        if (cost === 0) break;
      }
      if (choice.cost === 0) break;
    }
    point.labelled = point.best || point.row.slicer.name === pinned || choice.cost < 50;
    if (!point.labelled) continue;
    taken.push({ ...choice.box, weight: 4 });
    point.label = choice;
  }
}

const spots = new Map();

function card(point) {
  const { row } = point;
  const line = (label, value) => el("tr", null, el("td", null, label), el("td", { class: "num" }, value));
  return [
    el("div", { class: "tip-name" }, spool(row.slicer, 18), point.name),
    el(
      "table",
      null,
      el(
        "tbody",
        null,
        line("1T", `${fmt.ms(row.single)} ms`),
        row.slicer.kind === "wasm" ? line("Preview", `${fmt.ms(row.preview)} ms`) : line("MT", `${fmt.ms(row.multi)} ms`),
        line("Correctness", fmt.number(row.score, 1)),
        line("Peak RAM", `${fmt.number(row.memory)} MB`),
        line("Size", `${fmt.size(row.size)} MB`),
      ),
    ),
  ];
}

function link(name) {
  const page = document.querySelector(".charts");
  if (!page) return;
  page.classList.toggle("linking", Boolean(name));
  for (const node of page.querySelectorAll("[data-spool]")) node.classList.toggle("hot", node.dataset.spool === name);
}

function draw(host, chart, ctx, pinned, moving) {
  const width = Math.max(300, host.clientWidth);
  const height = host.clientHeight;
  const bounds = { left: 62, right: width - 2, top: 6, bottom: height - 46 };
  const points = ctx.rows
    .map((row) => ({ row, name: row.slicer.display_name, x: chart.x(row), y: chart.y(row) }))
    .filter((point) => present(point.x) && present(point.y) && point.x > 0);
  if (!points.length) {
    host.replaceChildren(el("div", { class: "empty" }, "No results"));
    return;
  }
  const log = ctx.state.scale === "log";
  const xAxis = makeAxis(points.map((point) => point.x), log, bounds.left, bounds.right, 6);
  const yAxis = makeAxis(
    points.map((point) => point.y),
    log && !chart.higher,
    bounds.bottom,
    bounds.top,
    6,
    chart.higher ? 100 : null,
  );
  for (const point of points) {
    point.px = xAxis.at(point.x);
    point.py = yAxis.at(point.y);
  }
  const frontier = paretoFrontier(points, chart.higher);
  for (const point of frontier) point.best = true;
  const corners = [];
  frontier.forEach((point, index) => {
    if (index) corners.push([point.px, frontier[index - 1].py]);
    corners.push([point.px, point.py]);
  });
  const rank = (point) => (point.row.slicer.name === pinned ? 0 : point.best ? 1 : 2);
  const ordered = [...points].sort((a, b) => rank(a) - rank(b) || a.px - b.px);
  placeLabels(ordered, bounds, corners, pinned);

  const root = svg("svg", {
    width,
    height,
    viewBox: `0 0 ${width} ${height}`,
    role: "group",
    "aria-label": chart.title,
  });
  root.append(
    svg("rect", {
      class: "sheet",
      x: bounds.left,
      y: bounds.top,
      width: bounds.right - bounds.left,
      height: bounds.bottom - bounds.top,
    }),
    svg("path", {
      class: "fine",
      d: [
        ...xAxis.minor.map((tick) => `M${xAxis.at(tick).toFixed(1)} ${bounds.top}V${bounds.bottom}`),
        ...yAxis.minor.map((tick) => `M${bounds.left} ${yAxis.at(tick).toFixed(1)}H${bounds.right}`),
      ].join(""),
    }),
    svg("path", {
      class: "grid",
      d: [
        ...xAxis.ticks.map((tick) => `M${xAxis.at(tick).toFixed(1)} ${bounds.top}V${bounds.bottom + 5}`),
        ...yAxis.ticks.map((tick) => `M${bounds.left - 5} ${yAxis.at(tick).toFixed(1)}H${bounds.right}`),
      ].join(""),
    }),
    svg("path", { class: "frame", d: `M${bounds.left} ${bounds.top}V${bounds.bottom}H${bounds.right}` }),
  );
  for (const tick of xAxis.ticks) {
    root.append(
      svg("text", { x: Math.min(xAxis.at(tick), width - 14), y: bounds.bottom + 19, "text-anchor": "middle" }, tick.toLocaleString("en-US")),
    );
  }
  for (const tick of yAxis.ticks) {
    root.append(svg("text", { x: bounds.left - 9, y: yAxis.at(tick) + 4, "text-anchor": "end" }, tick.toLocaleString("en-US")));
  }
  const middle = (bounds.top + bounds.bottom) / 2;
  const route = corners.map((corner) => corner.map((value) => value.toFixed(1)).join(",")).join(" ");
  const cross = svg("path", { class: "cross" });
  root.append(
    svg("text", { x: (bounds.left + bounds.right) / 2, y: height - 8, "text-anchor": "middle" }, chart.xLabel),
    svg("text", { x: 12, y: middle, "text-anchor": "middle", transform: `rotate(-90 12 ${middle})` }, chart.yLabel),
    svg("polyline", { class: "ribbon", points: route }),
    svg("polyline", { class: "frontier", points: route }),
    cross,
  );
  for (const point of [...ordered].reverse()) {
    const { px, py, row, label } = point;
    const { name } = row.slicer;
    const pick = () => ctx.set({ chosen: ctx.state.chosen === name ? "" : name });
    const enter = () => {
      cross.setAttribute("d", `M${bounds.left} ${py}H${px}V${bounds.bottom}`);
      cross.setAttribute("style", paint(name));
      link(name);
    };
    const leave = () => {
      cross.removeAttribute("d");
      link(null);
      hideTooltip();
    };
    const square = row.slicer.kind === "wasm";
    const shape = (kind, dy, grow = 0) =>
      square
        ? svg("rect", { class: kind, x: px - 6 - grow, y: py - 6 - grow + dy, width: 12 + grow * 2, height: 12 + grow * 2, rx: 1.5 })
        : svg("circle", { class: kind, cx: px, cy: py + dy, r: 6.8 + grow });
    const group = svg(
      "g",
      {
        class: `point${point.best ? " best" : ""}${name === pinned ? " chosen" : ""}`,
        style: `${paint(name)};--i:${ordered.indexOf(point)}`,
        tabindex: 0,
        role: "button",
        "data-spool": name,
        "data-key": `${chart.id}:${name}`,
        "aria-pressed": String(name === pinned),
        "aria-label": `${point.name}, ${chart.xFormat(point.x)} ${chart.xLabel}, ${chart.yFormat(point.y)} ${chart.yLabel}`,
        onclick: pick,
        onkeydown: (event) => {
          if (event.key !== "Enter" && event.key !== " ") return;
          event.preventDefault();
          pick();
        },
        onpointerenter: enter,
        onpointermove: (event) => showTip(event, ...card(point)),
        onpointerleave: leave,
        onfocus: (event) => {
          if (!event.currentTarget.matches(":focus-visible")) return;
          enter();
          showTip(event, ...card(point));
        },
        onblur: leave,
      },
      svg("circle", { class: "hit", cx: px, cy: py, r: 14 }),
      shape("halo", 1.5, 5),
      label && label.reach > 20 ? svg("line", { class: "leader", x1: px, y1: py, x2: label.x, y2: label.y }) : null,
      shape("ring", 0, 1.8),
      shape("ring", 3.4, 1.8),
      shape("f3", 3.4),
      shape("f1", 0),
      shape("shine", -0.4, -3),
      label ? svg("text", { x: label.left, y: label.baseline }, point.name) : null,
    );
    root.append(group);
    const key = `${chart.id}:${name}`;
    const from = spots.get(key);
    if (moving && !still) {
      if (from && (Math.abs(from.px - px) > 0.5 || Math.abs(from.py - py) > 0.5)) {
        group.animate(
          [{ transform: `translate(${from.px - px}px, ${from.py - py}px)` }, { transform: "translate(0px, 0px)" }],
          { duration: 520, easing: "cubic-bezier(.3,.8,.25,1)" },
        );
      }
    }
    spots.set(key, { px, py });
  }
  host.replaceChildren(root);
}

function rack(rows, shown, pinned, ctx) {
  const facts = shown
    ? [
        ["1T", fmt.ms(shown.single), "ms"],
        shown.slicer.kind === "wasm" ? ["Preview", fmt.ms(shown.preview), "ms"] : ["MT", fmt.ms(shown.multi), "ms"],
        ["Correctness", fmt.number(shown.score, 1), shown.grade],
        ["Peak RAM", fmt.number(shown.memory), "MB"],
        ["Size", fmt.size(shown.size), "MB"],
        ["Major faults", fmt.number(shown.major), ""],
      ]
    : [];
  return el(
    "section",
    { class: "slab rack" },
    el(
      "div",
      { class: "shelf" },
      rows.map((row) =>
        el(
          "button",
          {
            type: "button",
            class: "reelkey",
            style: paint(row.slicer.name),
            "data-spool": row.slicer.name,
            "data-key": `rack:${row.slicer.name}`,
            "aria-pressed": String(row.slicer.name === pinned),
            onclick: () => ctx.set({ chosen: pinned === row.slicer.name ? "" : row.slicer.name }),
            onpointerenter: () => link(row.slicer.name),
            onpointerleave: () => link(null),
          },
          spool(row.slicer, 52),
          el("span", null, row.slicer.display_name),
        ),
      ),
    ),
    shown
      ? el(
          "div",
          { class: "spec", style: paint(shown.slicer.name) },
          el(
            "div",
            { class: "spec-head" },
            el("h2", null, shown.slicer.display_name),
            el("span", { class: "muted" }, shown.slicer.version || ""),
            el(
              "button",
              {
                type: "button",
                class: "key",
                onclick: () => ctx.set({ view: "leaderboard", open: shown.slicer.name }, true),
              },
              "Models",
            ),
            el(
              "button",
              {
                type: "button",
                class: "key",
                onclick: () =>
                  ctx.set({ view: "faults", slicer: shown.slicer.name, category: "all", cls: "all", severity: "all", fault: "" }, true),
              },
              "Faults",
            ),
          ),
          el(
            "dl",
            { class: "stats" },
            facts.map(([label, value, unit]) => el("div", null, el("dt", null, label), el("dd", null, value, el("small", null, unit)))),
          ),
        )
      : null,
  );
}

let observer = null;

export function stopCharts() {
  if (observer) observer.disconnect();
  observer = null;
  hideTooltip();
}

export function renderCharts(ctx) {
  const threaded = ctx.state.metric === "mt";
  const time = threaded ? (row) => row.multi : (row) => row.single;
  const timeLabel = threaded ? "MT median (ms)" : "1T median (ms)";
  const charts = [
    {
      id: "correctness",
      title: "Speed vs correctness",
      x: time,
      y: (row) => row.score,
      xLabel: timeLabel,
      yLabel: "Correctness",
      xFormat: fmt.ms,
      yFormat: (value) => fmt.number(value, 1),
      higher: true,
    },
    {
      id: "memory",
      title: "Speed vs peak RAM",
      x: time,
      y: (row) => row.memory,
      xLabel: timeLabel,
      yLabel: "Peak RAM (MB)",
      xFormat: fmt.ms,
      yFormat: (value) => fmt.number(value),
    },
    {
      id: "size",
      title: "Size vs speed",
      x: (row) => row.size,
      y: time,
      xLabel: "Size (MB)",
      yLabel: timeLabel,
      xFormat: fmt.size,
      yFormat: fmt.ms,
    },
  ];
  if (ctx.entering) spots.clear();
  const ranked = [...ctx.rows].sort((a, b) => (b.score ?? -1) - (a.score ?? -1) || a.single - b.single);
  const pinned = ctx.rows.find((row) => row.slicer.name === ctx.state.chosen)?.slicer.name || "";
  const shown = ctx.rows.find((row) => row.slicer.name === pinned) || ranked[0];
  const hosts = charts.map(() => el("div", { class: "plot" }));
  const key = (...marks) => svg("svg", { width: 26, height: 18, "aria-hidden": "true" }, marks);
  const page = el(
    "div",
    null,
    el(
      "div",
      { class: "controls" },
      segments("Time", [["1t", "1T"], ["mt", "MT"]], ctx.state.metric, (metric) => ctx.set({ metric }), "metric"),
      segments("Axes", [["log", "Log"], ["linear", "Linear"]], ctx.state.scale, (scale) => ctx.set({ scale }), "scale"),
      el(
        "div",
        { class: "legend", style: "--c:#8b9099" },
        el("span", null, key(svg("circle", { class: "f3", cx: 13, cy: 10.4, r: 6 }), svg("circle", { class: "f1", cx: 13, cy: 7.4, r: 6 })), "Native"),
        el(
          "span",
          null,
          key(
            svg("rect", { class: "f3", x: 7.5, y: 5, width: 11, height: 11, rx: 1.5 }),
            svg("rect", { class: "f1", x: 7.5, y: 2, width: 11, height: 11, rx: 1.5 }),
          ),
          "WASM",
        ),
        el(
          "span",
          null,
          key(svg("path", { class: "ribbon", d: "M3 9H23" }), svg("path", { class: "frontier", d: "M3 9H23" })),
          "Pareto frontier",
        ),
      ),
    ),
    el(
      "div",
      { class: `charts${pinned ? " pinned" : ""}` },
      charts.map((chart, index) => el("section", { class: "slab panel" }, el("h2", null, chart.title), hosts[index])),
      rack(ctx.rows, shown, pinned, ctx),
    ),
  );
  const widths = new Map();
  observer = new ResizeObserver((entries) => {
    for (const { target } of entries) {
      if (widths.get(target) === target.clientWidth) continue;
      widths.set(target, target.clientWidth);
      target.classList.add("calm");
      draw(target, charts[hosts.indexOf(target)], ctx, pinned, false);
    }
  });
  return {
    node: page,
    mounted: () => {
      hosts.forEach((host, index) => {
        widths.set(host, host.clientWidth);
        draw(host, charts[index], ctx, pinned, !ctx.entering);
        observer.observe(host);
      });
    },
  };
}
