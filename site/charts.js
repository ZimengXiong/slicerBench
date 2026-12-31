const SVG = "http://www.w3.org/2000/svg";

function build(node, props, children) {
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.setAttribute("class", value);
    else if (key === "selected" || (key === "value" && node.tagName !== "BUTTON")) node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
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
  time: (value) => {
    if (!present(value)) return NONE;
    const seconds = value >= 999.5;
    const amount = seconds ? value / 1000 : value;
    return `${amount.toLocaleString("en-US", { maximumFractionDigits: amount < 9.95 ? 1 : 0 })} ${seconds ? "s" : "ms"}`;
  },
  megabytes: (value) =>
    present(value) ? `${value.toLocaleString("en-US", { maximumFractionDigits: value < 9.995 ? 2 : value < 99.95 ? 1 : 0 })} MB` : NONE,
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

const HUES = {
  bambustudio: "#15803d",
  bambu_wasm: "#5aa877",
  curaengine: "#1d4ed8",
  curawasm: "#7393e0",
  orcaslicer: "#262626",
  orcaslicer_nightly: "#4c1d95",
  orca_wasm: "#8a8a8a",
  pancakeasm: "#7c2d12",
  pancakeslicer: "#a8622d",
  pancakewasm: "#c99a6b",
  makoslicer: "#0d9488",
  mica: "#6d4fc4",
  prusaslicer: "#ea6a1f",
  superslicer: "#0284c7",
  kirimoto: "#7d9414",
  gladius: "#c79a00",
};

export const hue = (name) => HUES[name] || "#737373";

export function logo(slicer, size = 18) {
  const image = el("img", { class: "logo", src: `logos/${slicer?.name}.png`, width: size, height: size, alt: "" });
  image.addEventListener("error", () => (image.style.visibility = "hidden"), { once: true });
  return image;
}

export const who = (slicer, size = 18) =>
  el("span", { class: "who" }, logo(slicer, size), el("span", null, slicer?.display_name || slicer?.name || NONE));

export const severity = (level) => el("span", { class: level === "major" ? "bad" : "warn" }, level);

export function groupFaults(faults) {
  const groups = new Map();
  for (const fault of faults) groups.set(fault.fault_class, [...(groups.get(fault.fault_class) || []), fault]);
  return [...groups.values()];
}

export function faultLinks(faults, open) {
  const groups = groupFaults(faults);
  if (!groups.length) return el("span", { class: "muted" }, NONE);
  return el(
    "span",
    { class: "fault-links" },
    groups.map((group) =>
      el(
        "button",
        {
          type: "button",
          class: `link ${group.some((fault) => fault.severity === "major") ? "bad" : "warn"}`,
          onclick: (event) => {
            event.stopPropagation();
            open(group[0]);
          },
        },
        `${fmt.words(group[0].fault_class)}${group.length > 1 ? ` x${group.length}` : ""}`,
      ),
    ),
  );
}

export function showTip(event, ...children) {
  const tip = document.getElementById("tooltip");
  tip.replaceChildren(...children.filter(Boolean));
  tip.hidden = false;
  const anchor = event.type === "focus" ? event.currentTarget.getBoundingClientRect() : null;
  const x = anchor ? anchor.right : event.clientX;
  const y = anchor ? anchor.bottom : event.clientY;
  const left = x + 14 + tip.offsetWidth > window.innerWidth ? x - 14 - tip.offsetWidth : x + 14;
  const top = y + 14 + tip.offsetHeight > window.innerHeight ? y - 14 - tip.offsetHeight : y + 14;
  tip.style.left = `${Math.max(4, left)}px`;
  tip.style.top = `${Math.max(4, top)}px`;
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

function roomyTicks(low, high, at, space) {
  const decades = logTicks(low, high, [1]);
  const sets = [logTicks(low, high, [1, 2, 5]), decades, decades.filter((_, index) => index % 2 === 0)];
  const fits = (ticks) => ticks.every((tick, index) => !index || Math.abs(at(tick) - at(ticks[index - 1])) >= space(tick, ticks[index - 1]));
  return sets.find(fits) || decades.slice(0, 1);
}

const beside = (show) => (tick, before) => (textWidth(show(tick)) + textWidth(show(before))) / 2 + 8;

function logAxis(values, start, end, space) {
  const [low, high] = [Math.min(...values), Math.max(...values)].map(Math.log10);
  const pad = Math.max((high - low) * 0.11, 0.1);
  const span = high - low + pad * 2;
  const at = (value) => start + ((Math.log10(value) - low + pad) / span) * (end - start);
  return { ticks: roomyTicks(10 ** (low - pad), 10 ** (high + pad), at, space), at };
}

function scoreAxis(values, start, end) {
  const floor = Math.min(...values, 95);
  const pad = (100 - floor) * 0.08;
  const low = floor - pad;
  return {
    ticks: linearTicks(low, 100, 6),
    at: (value) => start + ((value - low) / (100 + pad - low)) * (end - start),
  };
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

export function textWidth(text, size = 12) {
  measureContext.font = `600 ${size}px Inter, system-ui, -apple-system, 'Segoe UI', Arial, sans-serif`;
  return measureContext.measureText(text).width;
}

const overlap = (a, b) =>
  Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) *
  Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));

const gap = (box, x, y) =>
  Math.hypot(Math.max(box.left - x, 0, x - box.right), Math.max(box.top - y, 0, y - box.bottom));

const trail = (fromX, fromY, toX, toY) =>
  Array.from({ length: 13 }, (_, index) => [fromX + ((toX - fromX) * index) / 12, fromY + ((toY - fromY) * index) / 12]);

const COMPASS = [[1, 0], [-1, 0], [0, -1], [0, 1], [0.8, -0.8], [0.8, 0.8], [-0.8, -0.8], [-0.8, 0.8], [1, -0.5], [1, 0.5], [-1, -0.5], [-1, 0.5]];

function tryLabels(points, bounds, corners) {
  const placed = new Map();
  let total = 0;
  const taken = points.map(({ px, py }) => ({ left: px - 7, right: px + 7, top: py - 7, bottom: py + 7, weight: 1 }));
  for (let index = 1; index < corners.length; index += 1) {
    const [fromX, fromY] = corners[index - 1];
    const [toX, toY] = corners[index];
    taken.push({
      left: Math.min(fromX, toX) - 2,
      right: Math.max(fromX, toX) + 2,
      top: Math.min(fromY, toY) - 2,
      bottom: Math.max(fromY, toY) + 2,
      weight: 2,
    });
  }
  const labels = [];
  const trails = [];
  for (const point of points) {
    const width = textWidth(point.name);
    const { px, py } = point;
    let choice = null;
    for (const reach of [10, 20, 32, 46, 62]) {
      for (const [dx, dy] of COMPASS) {
        const room = Math.min(width / 2 - 4, Math.max(0, px + width / 2 + 5 - bounds.right));
        const back = Math.min(width / 2 - 4, Math.max(0, bounds.left + 5 - px + width / 2));
        const x = dx ? px + dx * reach : px - room + back;
        const lineX = dx ? x : px;
        const y = py + dy * (reach + (dx ? 0 : 3));
        const left = dx > 0 ? x : dx < 0 ? x - width : x - width / 2;
        const box = { left: left - 2, right: left + width + 2, top: y - 7, bottom: y + 7 };
        const outside =
          Math.max(0, bounds.left + 3 - box.left) +
          Math.max(0, box.right - bounds.right + 3) +
          Math.max(0, bounds.top + 3 - box.top) +
          Math.max(0, box.bottom - bounds.bottom + 3);
        const endY = dx ? y : y - dy * 9;
        const line = reach > 10 ? trail(px, py, lineX, endY) : [];
        const crossed =
          labels.filter((other) => line.some(([atX, atY]) => gap(other, atX, atY) < 2)).length +
          trails.filter((other) => other.some(([atX, atY]) => gap(box, atX, atY) < 2)).length;
        const own = gap(box, px, py);
        const others = points.filter((other) => other !== point);
        const near = others.filter((other) => gap(box, other.px, other.py) < own + 8).length;
        const wrong = others.filter(
          (other) =>
            gap(box, other.px, other.py) < own || line.some(([atX, atY]) => Math.hypot(atX - other.px, atY - other.py) < 6),
        ).length;
        const cost =
          outside * 100 +
          near * 24 +
          wrong * 60 +
          crossed * 60 +
          (reach - 10) * 0.5 + taken.reduce((sum, other) => sum + overlap(box, other) * other.weight, 0);
        if (!choice || cost < choice.cost) {
          const anchor = dx > 0 ? "start" : dx < 0 ? "end" : "middle";
          choice = { cost, box, anchor, x, lineX, baseline: y + 4, endY, reach, line, clash: cost - near * 24 };
        }
        if (cost === 0) break;
      }
      if (choice.cost === 0) break;
    }
    choice.quiet = choice.clash > 45 && !point.pinned;
    placed.set(point, choice);
    total += choice.quiet ? 200 : choice.cost;
    if (choice.quiet) continue;
    taken.push({ ...choice.box, weight: 6 });
    labels.push(choice.box);
    if (choice.line.length) trails.push(choice.line);
  }
  return { placed, total };
}

function placeLabels(points, bounds, corners) {
  const orders = [
    points,
    [...points].reverse(),
    ...["px", "py"].flatMap((axis) => {
      const sorted = [...points].sort((a, b) => a[axis] - b[axis]);
      return [sorted, [...sorted].reverse()];
    }),
  ];
  const best = orders.map((order) => tryLabels(order, bounds, corners)).reduce((a, b) => (b.total < a.total ? b : a));
  for (const [point, label] of best.placed) point.label = label;
}

function card(row) {
  const { slicer } = row;
  const line = (label, value) => el("tr", null, el("td", { class: "muted" }, label), el("td", { class: "num" }, value));
  return [
    who(slicer, 18),
    el(
      "table",
      null,
      el(
        "tbody",
        null,
        line("1T", fmt.time(row.single)),
        slicer.kind === "wasm" ? line("Preview", fmt.time(row.preview)) : line("MT", fmt.time(row.multi)),
        line("Correctness", fmt.number(row.score, 1)),
        line("Peak RAM", fmt.megabytes(row.memory)),
        line("Size", fmt.megabytes(row.size)),
        line("Models", `${row.done}/${row.total}`),
      ),
    ),
  ];
}

function link(name) {
  const page = document.querySelector(".overview");
  if (!page) return;
  page.classList.toggle("linking", Boolean(name));
  for (const node of page.querySelectorAll("[data-slicer]")) node.classList.toggle("hot", node.dataset.slicer === name);
}

function item(ctx, id, row, label, ...children) {
  const { name } = row.slicer;
  const chosen = ctx.state.chosen === name;
  const pick = () => ctx.set({ chosen: chosen ? "" : name });
  const leave = () => {
    link(null);
    hideTooltip();
  };
  return svg(
    "g",
    {
      class: `item${chosen ? " chosen" : ""}`,
      tabindex: 0,
      role: "button",
      "data-slicer": name,
      "data-key": `${id}:${name}`,
      "aria-pressed": String(chosen),
      "aria-label": `${row.slicer.display_name}, ${label}`,
      onclick: pick,
      onkeydown: (event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        pick();
      },
      onpointerenter: () => link(name),
      onpointermove: (event) => showTip(event, ...card(row)),
      onpointerleave: leave,
      onfocus: (event) => {
        if (!event.currentTarget.matches(":focus-visible")) return;
        link(name);
        showTip(event, ...card(row));
      },
      onblur: leave,
    },
    ...children,
  );
}

function canvas(host, label) {
  const width = Math.max(300, host.clientWidth);
  const height = host.clientHeight;
  const root = svg("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "group", "aria-label": label });
  return { root, width, height };
}

function lowerStep(value) {
  const power = 10 ** Math.floor(Math.log10(value));
  return [5, 2, 1].map((unit) => unit * power).find((step) => step <= value) || power;
}

const scoreFloor = (values) => Math.max(0, Math.min(90, Math.floor((Math.min(...values) - 1) / 10) * 10));

function lengthScale(values, mode, left, right, show) {
  const high = mode === "log" ? Math.max(...values, Math.min(...values) * 2) : Math.max(...values);
  if (mode === "log") {
    const low = lowerStep(Math.min(...values) / 1.25);
    const span = Math.log(high / low);
    const at = (value) => left + (Math.log(value / low) / span) * (right - left);
    return { ticks: roomyTicks(low, high, at, beside(show)), at };
  }
  const low = mode === "linear" ? 0 : mode;
  const top = mode === "linear" ? high : 100;
  return {
    ticks: linearTicks(low, top, Math.max(2, Math.min(5, Math.floor((right - left) / 70)))),
    at: (value) => left + ((value - low) / (top - low || 1)) * (right - left),
  };
}

function rails(root, scale, bounds, show) {
  for (const tick of scale.ticks) {
    const x = scale.at(tick);
    root.append(
      svg("line", { class: "grid", x1: x, x2: x, y1: bounds.top, y2: bounds.bottom }),
      svg("text", { class: "scale", x, y: bounds.bottom + 17, "text-anchor": "middle" }, show(tick)),
    );
  }
}

const named = (ctx) => 26 + Math.max(...ctx.data.slicers.map((slicer) => textWidth(slicer.display_name, 13))) + 14;

function title(slicer, y) {
  return [
    svg("image", { href: `logos/${slicer.name}.png`, x: 0, y: y - 9, width: 18, height: 18 }),
    svg("text", { class: "name", x: 26, y: y + 4.5 }, slicer.display_name),
  ];
}

const lastPlace = new Map();

function glide(id, name, place, group, bar, value) {
  const key = `${id}:${name}`;
  const from = lastPlace.get(key);
  lastPlace.set(key, place);
  if (!from || from.width !== place.width || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  if (from.y === place.y && from.length === place.length) return;
  const timing = { duration: 260, easing: "cubic-bezier(0.2, 0, 0, 1)" };
  group.animate([{ transform: `translateY(${from.y - place.y}px)` }, { transform: "none" }], timing);
  if (bar && place.length) bar.animate([{ transform: `scaleX(${from.length / place.length})` }, { transform: "none" }], timing);
  value.animate([{ transform: `translateX(${from.length - place.length}px)` }, { transform: "none" }], timing);
}

const PITCH = 26;
const PLOT = PITCH * 15 + 26;

const rowPitch = (count) => Math.min(40, (PLOT - 26) / Math.max(1, count));

function drawBars(host, chart, ctx) {
  const { root, width } = canvas(host, chart.title);
  const thick = Math.round(Math.min(20, rowPitch(ctx.rows.length) * 0.58));
  const known = (row) => present(chart.read(row)) && (chart.mode !== "log" || chart.read(row) > 0);
  const sign = chart.higher ? -1 : 1;
  const rows = [...ctx.rows].sort(
    (a, b) => known(b) - known(a) || (known(a) ? sign * (chart.read(a) - chart.read(b)) : 0) || (a.single ?? Infinity) - (b.single ?? Infinity) || 0,
  );
  const values = rows.filter(known).map(chart.read);
  if (!values.length) return host.replaceChildren(el("div", { class: "empty" }, "No results"));
  const pitch = rowPitch(rows.length);
  const bounds = { left: named(ctx), right: width - 68, top: 0, bottom: pitch * rows.length };
  const mode = chart.mode === "score" ? scoreFloor(values) : chart.mode;
  const tick = chart.tick || chart.show;
  const scale = lengthScale(values, mode, bounds.left, bounds.right, tick);
  rails(root, scale, bounds, tick);
  rows.forEach((row, index) => {
    const { slicer } = row;
    const y = pitch * index + pitch / 2;
    const length = known(row) ? Math.max(1.5, scale.at(chart.read(row)) - bounds.left) : 0;
    const bar = length
      ? svg("rect", { class: "bar-mark", x: bounds.left, y: y - thick / 2, width: length, height: thick, fill: hue(slicer.name) })
      : null;
    const missing = row.done && chart.threads ? "1T only" : "No result";
    const text = length ? chart.show(chart.read(row)) : missing;
    const value = svg("text", { class: length ? "value" : "value none", x: bounds.left + length + 7, y: y + 4.5 }, text);
    const group = item(
      ctx,
      chart.id,
      row,
      `${chart.title}, ${text}`,
      svg("rect", { class: "hit", x: 0, y: y - pitch / 2, width, height: pitch }),
      ...title(slicer, y),
      bar,
      value,
    );
    root.append(group);
    glide(chart.id, slicer.name, { y, length, width }, group, bar, value);
  });
  root.append(svg("line", { class: "base", x1: bounds.left, x2: bounds.left, y1: bounds.top, y2: bounds.bottom }));
  host.replaceChildren(root);
}

function drawThreads(host, chart, ctx) {
  const { root, width } = canvas(host, chart.title);
  const rows = ctx.rows.filter((row) => row.single > 0).sort((a, b) => a.single - b.single);
  if (!rows.length) return host.replaceChildren(el("div", { class: "empty" }, "No results"));
  const pitch = rowPitch(rows.length);
  const bounds = { left: named(ctx), right: width - 68, top: 0, bottom: pitch * rows.length };
  const values = rows.flatMap((row) => [row.single, row.multi]).filter((value) => value > 0);
  const scale = lengthScale(values, "log", bounds.left, bounds.right, fmt.time);
  rails(root, scale, bounds, fmt.time);
  rows.forEach((row, index) => {
    const y = pitch * index + pitch / 2;
    const color = hue(row.slicer.name);
    const one = scale.at(row.single);
    const many = row.multi > 0 ? scale.at(row.multi) : null;
    root.append(
      svg("line", { class: "grid", x1: bounds.left, x2: bounds.right, y1: y, y2: y }),
      item(
        ctx,
        chart.id,
        row,
        `1T ${fmt.time(row.single)}, MT ${fmt.time(row.multi)}`,
        svg("rect", { class: "hit", x: 0, y: y - pitch / 2, width, height: pitch }),
        ...title(row.slicer, y),
        many === null ? null : svg("line", { x1: many, x2: one, y1: y, y2: y, stroke: color, "stroke-width": 2 }),
        svg("circle", { cx: one, cy: y, r: 5, fill: "#ffffff", stroke: color, "stroke-width": 2 }),
        many === null ? null : svg("circle", { cx: many, cy: y, r: 6, fill: color }),
        many === null ? null : svg("text", { class: "value", x: width, y: y + 4.5, "text-anchor": "end" }, `${fixed(row.single / row.multi, 1)}x`),
      ),
    );
  });
  root.append(svg("line", { class: "base", x1: bounds.left, x2: bounds.left, y1: bounds.top, y2: bounds.bottom }));
  host.replaceChildren(root);
}

function drawScatter(host, chart, ctx) {
  const { root, width, height } = canvas(host, chart.title);
  const { chosen } = ctx.state;
  const bounds = { left: 62, right: width - 1, top: 1, bottom: height - 42 };
  const points = ctx.rows
    .map((row) => ({ row, name: row.slicer.display_name, x: chart.x(row), y: chart.y(row) }))
    .filter((point) => present(point.x) && present(point.y) && point.x > 0);
  if (!points.length) return host.replaceChildren(el("div", { class: "empty" }, "No results"));
  const xAxis = logAxis(points.map((point) => point.x), bounds.left, bounds.right, beside(fmt.time));
  const yAxis = (chart.higher ? scoreAxis : logAxis)(points.map((point) => point.y), bounds.bottom, bounds.top, () => 20);
  for (const point of points) {
    point.px = xAxis.at(point.x);
    point.py = yAxis.at(point.y);
    point.pinned = point.row.slicer.name === chosen;
  }
  const frontier = paretoFrontier(points, chart.higher);
  const corners = [];
  frontier.forEach((point, index) => {
    if (index) corners.push([point.px, frontier[index - 1].py]);
    corners.push([point.px, point.py]);
  });
  const rank = (point) => (point.pinned ? 0 : frontier.includes(point) ? 1 : 2);
  const ordered = [...points].sort((a, b) => rank(a) - rank(b) || a.px - b.px);
  placeLabels(ordered, bounds, corners);
  for (const tick of xAxis.ticks.filter((value) => xAxis.at(value) < bounds.right - 18)) {
    const x = xAxis.at(tick);
    root.append(
      svg("line", { class: "grid", x1: x, x2: x, y1: bounds.top, y2: bounds.bottom }),
      svg("line", { class: "tick", x1: x, x2: x, y1: bounds.bottom, y2: bounds.bottom + 4 }),
      svg("text", { class: "scale", x, y: bounds.bottom + 18, "text-anchor": "middle" }, fmt.time(tick)),
    );
  }
  for (const tick of yAxis.ticks.filter((value) => yAxis.at(value) > bounds.top + 6)) {
    const y = yAxis.at(tick);
    root.append(
      svg("line", { class: "grid", x1: bounds.left, x2: bounds.right, y1: y, y2: y }),
      svg("line", { class: "tick", x1: bounds.left - 4, x2: bounds.left, y1: y, y2: y }),
      svg("text", { class: "scale", x: bounds.left - 8, y: y + 4, "text-anchor": "end" }, tick.toLocaleString("en-US")),
    );
  }
  const middle = (bounds.top + bounds.bottom) / 2;
  root.append(
    svg("rect", {
      class: "frame",
      x: bounds.left,
      y: bounds.top,
      width: bounds.right - bounds.left,
      height: bounds.bottom - bounds.top,
    }),
    svg("text", { x: (bounds.left + bounds.right) / 2, y: height - 5, "text-anchor": "middle" }, chart.xLabel),
    svg("text", { x: 11, y: middle, "text-anchor": "middle", transform: `rotate(-90 11 ${middle})` }, chart.yLabel),
    svg("polyline", {
      class: "frontier",
      points: corners.map((corner) => corner.map((value) => value.toFixed(1)).join(",")).join(" "),
    }),
  );
  for (const point of [...ordered].reverse()) {
    const { px, py, row, label } = point;
    const fill = hue(row.slicer.name);
    const group = item(
      ctx,
      chart.id,
      row,
      `${fmt.time(point.x)}, ${chart.yLabel} ${fmt.number(point.y, 1)}`,
      svg("circle", { class: "hit", cx: px, cy: py, r: 13 }),
      label.reach > 10 ? svg("line", { class: "leader-line", x1: px, y1: py, x2: label.lineX, y2: label.endY }) : null,
      row.slicer.kind === "wasm"
        ? svg("rect", { class: "mark", x: px - 5.5, y: py - 5.5, width: 11, height: 11, fill })
        : svg("circle", { class: "mark", cx: px, cy: py, r: 6, fill }),
      svg("text", { class: "tag", x: label.x, y: label.baseline, "text-anchor": label.anchor }, point.name),
    );
    if (label.quiet) group.classList.add("quiet");
    root.append(group);
  }
  host.replaceChildren(root);
}

export function drawPairs(host, { label, rows, colors, names, mode, show, higher }) {
  const { root, width } = canvas(host, label);
  const compact = width < 620;
  const values = rows.flatMap((row) => row.values).filter((value) => present(value) && (mode !== "log" || value > 0));
  if (!values.length) return host.replaceChildren(el("div", { class: "empty" }, "No results"));
  const pitch = host.clientHeight ? (host.clientHeight - 26) / rows.length : 38;
  const text = (row) => (compact ? row.short : row.title);
  const bounds = { left: Math.max(...rows.map((row) => textWidth(text(row), 13))) + 14, right: width - 68, top: 0, bottom: pitch * rows.length };
  const scale = lengthScale(values, mode === "score" ? scoreFloor(values) : mode, bounds.left, bounds.right, show);
  rails(root, scale, bounds, show);
  rows.forEach((row, index) => {
    const y = pitch * index + pitch / 2;
    const [left, right] = row.values;
    const both = present(left) && present(right) && left !== right;
    const ahead = both ? (left > right === Boolean(higher) ? 0 : 1) : -1;
    const tip = (event) =>
      showTip(
        event,
        el("b", null, row.title),
        el(
          "table",
          null,
          el(
            "tbody",
            null,
            row.values.map((value, side) =>
              el("tr", null, el("td", { class: "muted" }, names[side]), el("td", { class: "num" }, present(value) ? show(value) : row.states[side])),
            ),
          ),
        ),
      );
    root.append(
      svg(
        "g",
        { class: "pair", onpointermove: tip, onpointerleave: hideTooltip },
        svg("rect", { class: "hit", x: 0, y: y - pitch / 2, width, height: pitch }),
        svg("text", { class: "name", x: 0, y: y + 4.5 }, text(row)),
        row.values.map((value, side) => {
          const middle = y + (side ? 7 : -7);
          const length = present(value) ? Math.max(1.5, scale.at(value) - bounds.left) : 0;
          return [
            length ? svg("rect", { x: bounds.left, y: middle - 6, width: length, height: 12, fill: colors[side] }) : null,
            svg(
              "text",
              { class: `value${length ? "" : " none"}${ahead === side ? " ahead" : ""}`, x: bounds.left + length + 7, y: middle + 4 },
              length ? show(value) : row.states[side],
            ),
          ];
        }),
      ),
    );
  });
  root.append(svg("line", { class: "base", x1: bounds.left, x2: bounds.left, y1: bounds.top, y2: bounds.bottom }));
  host.replaceChildren(root);
}

const SCORE_BANDS = [
  [100, "s100", "100"],
  [90, "s90", "90–99"],
  [80, "s80", "80–89"],
  [0, "s0", "Under 80"],
];

const FAILURES = { timeout: "T", error: "E" };

function heatmap(ctx) {
  const runs = ctx.runsFor({ anyCase: true });
  const cases = ctx.data.cases.filter((model) => runs.some((run) => run.case === model.id));
  const rows = ctx.data.slicers
    .map((slicer) => {
      const own = runs.filter((run) => run.slicer === slicer.name);
      return { slicer, own, score: mean(own.filter(ctx.isOk).map((run) => run.oracle_score)) };
    })
    .filter((row) => row.own.length)
    .sort((a, b) => (b.score ?? -1) - (a.score ?? -1));
  if (!rows.length) return el("div", { class: "empty" }, "No results");
  const { chosen, case: picked } = ctx.state;
  const faded = (id) => (picked !== "all" && picked !== id ? " faded" : "");
  const cell = (row, model) => {
    const own = row.own
      .filter((run) => run.case === model.id)
      .sort((a, b) => ctx.isOk(a) - ctx.isOk(b) || a.oracle_score - b.oracle_score);
    const run = own[0];
    if (!run) return el("td", { class: `blank${faded(model.id)}` }, el("span", { class: "heat" }));
    const passed = ctx.isOk(run) && present(run.oracle_score);
    const faults = own.flatMap(ctx.runFaults).sort((a, b) => (a.severity === "major" ? 0 : 1) - (b.severity === "major" ? 0 : 1));
    const band = passed ? SCORE_BANDS.find(([floor]) => run.oracle_score >= floor)[1] : "failed";
    const text = passed ? fmt.number(run.oracle_score, Number.isInteger(run.oracle_score) ? 0 : 1) : FAILURES[run.status] || "E";
    const line = (label, value) => el("tr", null, el("td", { class: "muted" }, label), el("td", { class: "num" }, value));
    const tip = (event) =>
      showTip(
        event,
        who(row.slicer, 18),
        el("div", null, ctx.caseTitle(model.id)),
        el(
          "table",
          null,
          el(
            "tbody",
            null,
            line("Score", passed ? text : fmt.words(run.status)),
            passed ? line("1T", fmt.time(ctx.single(run))) : null,
            passed && present(run.wall_mt_ms) ? line("MT", fmt.time(run.wall_mt_ms)) : null,
            passed ? line("Peak RAM", fmt.megabytes(ctx.memory(run))) : null,
          ),
        ),
        ...groupFaults(faults).map((group) =>
          el("div", { class: group[0].severity === "major" ? "bad" : "warn" }, `${fmt.words(group[0].fault_class)}${group.length > 1 ? ` x${group.length}` : ""}`),
        ),
      );
    const props = {
      class: `heat ${band}`,
      onpointermove: tip,
      onpointerleave: hideTooltip,
      onfocus: tip,
      onblur: hideTooltip,
      "aria-label": `${row.slicer.display_name}, ${ctx.caseTitle(model.id)}, ${passed ? text : fmt.words(run.status)}`,
    };
    return el(
      "td",
      { class: faded(model.id) || null },
      faults.length
        ? el("button", { ...props, type: "button", "data-key": `heat:${row.slicer.name}:${model.id}`, onclick: () => ctx.openFault(faults[0]) }, text)
        : el("span", props, text),
    );
  };
  return el(
    "div",
    { class: "scroll", "data-scroll": "heatmap" },
    el(
      "table",
      { class: "heatmap", style: `--models:${cases.length}` },
      el("colgroup", null, el("col", { class: "who-col" }), el("col", { class: "mean-col" }), cases.map(() => el("col"))),
      el(
        "thead",
        null,
        el(
          "tr",
          null,
          el("th", { scope: "col" }),
          el("th", { scope: "col", class: "num" }, "Mean"),
          cases.map((model) =>
            el(
              "th",
              { scope: "col" },
              el(
                "button",
                {
                  type: "button",
                  "data-key": `heat-case:${model.id}`,
                  "aria-pressed": String(picked === model.id),
                  onclick: () => ctx.set({ case: picked === model.id ? "all" : model.id }),
                  onpointermove: (event) => showTip(event, el("div", null, ctx.caseTitle(model.id))),
                  onpointerleave: hideTooltip,
                },
                ctx.shortTitle(model.id),
              ),
            ),
          ),
        ),
      ),
      el(
        "tbody",
        null,
        rows.map((row) => {
          const { name } = row.slicer;
          return el(
            "tr",
            { "data-slicer": name, class: chosen === name ? "chosen" : null },
            el(
              "th",
              { scope: "row" },
              el(
                "button",
                {
                  type: "button",
                  "data-key": `heat-row:${name}`,
                  "aria-pressed": String(chosen === name),
                  onclick: () => ctx.set({ chosen: chosen === name ? "" : name }),
                },
                logo(row.slicer, 18),
                el("span", null, row.slicer.display_name),
              ),
            ),
            el("td", { class: "num" }, fmt.number(row.score, 1)),
            cases.map((model) => cell(row, model)),
          );
        }),
      ),
    ),
  );
}

function inspector(ctx, row) {
  const { slicer } = row;
  const facts = [
    ["1T", fmt.time(row.single)],
    slicer.kind === "wasm" ? ["Preview", fmt.time(row.preview)] : ["MT", fmt.time(row.multi)],
    ["Correctness", fmt.number(row.score, 1)],
    ["Peak RAM", fmt.megabytes(row.memory)],
    ["Size", fmt.megabytes(row.size)],
    ["Major faults", fmt.number(row.major)],
    ["Models", `${row.done}/${row.total}`],
  ];
  const action = (label, onclick) => el("button", { type: "button", onclick }, label);
  return el(
    "aside",
    { class: "inspector", "aria-label": slicer.display_name },
    el("div", { class: "heading" }, logo(slicer, 24), el("h2", null, slicer.display_name)),
    el("dl", null, facts.map(([label, value]) => el("div", null, el("dt", null, label), el("dd", null, value)))),
    el(
      "div",
      { class: "actions" },
      action("Breakdown", () => ctx.openBreakdown(slicer.name)),
      action("Faults", () =>
        ctx.set({ view: "faults", slicer: slicer.name, category: "all", cls: "all", severity: "all", fault: "" }, true),
      ),
      action("Compare", () => ctx.set({ view: "compare", a: slicer.name, b: "" }, true)),
      action("Close", () => ctx.set({ chosen: "" })),
    ),
  );
}

let observer = null;
const paints = new Map();

export function plot(paint, height = PLOT) {
  const host = el("div", { class: "plot", style: `height:${height}px` });
  paints.set(host, paint);
  return host;
}

export function mountPlots() {
  const widths = new Map();
  observer = new ResizeObserver((entries) => {
    for (const { target } of entries) {
      if (widths.get(target) === target.clientWidth) continue;
      widths.set(target, target.clientWidth);
      paints.get(target)?.(target);
    }
  });
  for (const [host, paint] of paints) {
    widths.set(host, host.clientWidth);
    paint(host);
    observer.observe(host);
  }
}

export function stopCharts() {
  if (observer) observer.disconnect();
  observer = null;
  paints.clear();
  hideTooltip();
}

const RANKINGS = {
  "1t": { label: "Speed (1T)", title: "Median slice time, 1T", read: (row) => row.single, show: fmt.time },
  mt: { label: "Speed (MT)", title: "Median slice time, MT", read: (row) => row.multi, show: fmt.time, threads: true },
  score: {
    label: "Correctness",
    title: "Mean correctness",
    read: (row) => row.score,
    show: (value) => fmt.number(value, 1),
    tick: (value) => fmt.number(value),
    higher: true,
  },
  memory: { label: "Peak RAM", title: "Median peak RAM", read: (row) => row.memory, show: fmt.megabytes },
  size: { label: "Binary Size", title: "Binary size", read: (row) => row.size, show: fmt.megabytes },
};

const swatch = (width, ...marks) => svg("svg", { width, height: 12, "aria-hidden": "true" }, ...marks);

export function renderOverview(ctx) {
  const { state, set, rows } = ctx;
  const ranking = RANKINGS[state.rank] ? state.rank : "1t";
  const chart = RANKINGS[ranking];
  const linear = state.scale === "linear";
  const scores = rows.map((row) => row.score).filter(present);
  const zoom = scores.length ? `${scoreFloor(scores)}–100` : "90–100";
  const threaded = state.metric === "mt";
  const time = threaded ? (row) => row.multi : (row) => row.single;
  const xLabel = RANKINGS[threaded ? "mt" : "1t"].title;
  const bars = (id, metric, mode, height) => plot((host) => drawBars(host, { ...RANKINGS[metric], id, mode }, ctx), height);
  const snug = rowPitch(rows.length) * Math.max(1, rows.length) + 26;
  const scatter = (options) => plot((host) => drawScatter(host, { x: time, xLabel, ...options }, ctx));
  const pinned = rows.find((row) => row.slicer.name === state.chosen);
  const timing = (key) => segments("Threads", [["1t", "1T"], ["mt", "MT"]], threaded ? "mt" : "1t", (metric) => set({ metric }), key);
  const gray = "#737373";
  const panel = (heading, tools, body, wide) =>
    el("section", { class: wide ? "wide" : null }, el("div", { class: "panel-head" }, el("h2", null, heading), tools), body);
  const node = el(
    "div",
    { class: `overview${pinned ? " pinned" : ""}` },
    el(
      "section",
      null,
      el("h2", null, chart.title),
      el(
        "div",
        { class: "tools" },
        segments("Metric", Object.entries(RANKINGS).map(([id, { label }]) => [id, label]), ranking, (rank) => set({ rank }), "rank"),
        segments(
          "Scale",
          ranking === "score" ? [["log", zoom], ["linear", "0–100"]] : [["log", "Log"], ["linear", "Linear"]],
          linear ? "linear" : "log",
          (scale) => set({ scale }),
          "scale",
        ),
      ),
      bars("ranking", ranking, linear ? "linear" : ranking === "score" ? "score" : "log"),
    ),
    el(
      "section",
      null,
      el("h2", null, "Speed vs Correctness"),
      el(
        "div",
        { class: "tools" },
        timing("correctness-time"),
        el(
          "div",
          { class: "legend" },
          el("span", null, swatch(12, svg("circle", { cx: 6, cy: 6, r: 5, fill: gray })), "Native"),
          el("span", null, swatch(12, svg("rect", { x: 1, y: 1, width: 10, height: 10, fill: gray })), "WASM"),
          el("span", null, swatch(26, svg("line", { class: "frontier", x1: 0, x2: 26, y1: 6, y2: 6 })), "Pareto frontier"),
        ),
      ),
      scatter({ id: "correctness", title: "Speed vs Correctness", y: (row) => row.score, yLabel: "Correctness", higher: true }),
    ),
    panel(
      "1T vs MT",
      el(
        "div",
        { class: "legend" },
        el("span", null, swatch(12, svg("circle", { cx: 6, cy: 6, r: 4.5, fill: "#ffffff", stroke: gray, "stroke-width": 2 })), "1T"),
        el("span", null, swatch(12, svg("circle", { cx: 6, cy: 6, r: 5.5, fill: gray })), "MT"),
      ),
      plot((host) => drawThreads(host, { id: "threads", title: "1T vs MT" }, ctx)),
    ),
    panel(
      "Speed vs Peak RAM",
      timing("memory-time"),
      scatter({ id: "memory", title: "Speed vs Peak RAM", y: (row) => row.memory, yLabel: "Peak RAM (MB)" }),
    ),
    panel("Peak RAM", null, bars("ram", "memory", "log", snug)),
    panel("Binary size", null, bars("binary", "size", "log", snug)),
    panel(
      "Correctness by model",
      el(
        "div",
        { class: "legend" },
        SCORE_BANDS.map(([, band, label]) => el("span", null, el("span", { class: `key ${band}` }), label)),
        el("span", null, el("span", { class: "key failed" }), "Error / timeout"),
        el("span", null, el("span", { class: "key" }), "Not run"),
      ),
      heatmap(ctx),
      true,
    ),
    pinned ? inspector(ctx, pinned) : null,
  );
  return { node, mounted: mountPlots };
}
