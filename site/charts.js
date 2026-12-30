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
  bambu_wasm: "#4d9f6b",
  curaengine: "#1d4ed8",
  curawasm: "#5b83d6",
  orcaslicer: "#0f766e",
  orca_wasm: "#4a9a94",
  pancakeasm: "#c2410c",
  pancakeslicer: "#b7791f",
  pancakewasm: "#8a5a2b",
  makoslicer: "#be185d",
  mica: "#6d4fc4",
  prusaslicer: "#d9622b",
  superslicer: "#0891b2",
  kirimoto: "#8a8f1a",
  gladius: "#525252",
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

function makeAxis(values, log, start, end, count, ceiling) {
  let low = Math.min(...values);
  let high = Math.max(...values);
  if (log) {
    const pad = Math.max((Math.log10(high) - Math.log10(low)) * 0.11, 0.1);
    low = 10 ** (Math.log10(low) - pad);
    high = 10 ** (Math.log10(high) + pad);
    const span = Math.log(high / low);
    return {
      ticks: logTicks(low, high, Math.log10(high / low) > 4 ? [1] : [1, 2, 5]),
      at: (value) => start + (Math.log(value / low) / span) * (end - start),
    };
  }
  const pad = Math.max((high - low) * 0.08, high * 0.01, 0.01);
  low = ceiling ? low - pad : 0;
  high += pad;
  const ticks = linearTicks(low, high, count).filter((tick) => !ceiling || tick <= ceiling);
  return { ticks, at: (value) => start + ((value - low) / (high - low)) * (end - start) };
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
      weight: 0.5,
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
        const x = px + dx * reach;
        const y = py + dy * (reach + (dx ? 0 : 3));
        const left = dx > 0 ? x : dx < 0 ? x - width : x - width / 2;
        const box = { left: left - 2, right: left + width + 2, top: y - 7, bottom: y + 7 };
        const outside =
          Math.max(0, bounds.left + 3 - box.left) +
          Math.max(0, box.right - bounds.right + 3) +
          Math.max(0, bounds.top + 3 - box.top) +
          Math.max(0, box.bottom - bounds.bottom + 3);
        const endY = dx ? y : y - dy * 9;
        const line = reach > 10 ? trail(px, py, x, endY) : [];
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
          choice = { cost, box, anchor, x, baseline: y + 4, endY, reach, line, clash: cost - near * 24 };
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

function card(point) {
  const { row } = point;
  const line = (label, value) => el("tr", null, el("td", { class: "muted" }, label), el("td", { class: "num" }, value));
  return [
    who(row.slicer, 16),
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
  for (const node of page.querySelectorAll("[data-slicer]")) node.classList.toggle("hot", node.dataset.slicer === name);
}

function draw(host, chart, ctx, chosen) {
  const width = Math.max(300, host.clientWidth);
  const height = host.clientHeight;
  const bounds = { left: 64, right: width - 1, top: 8, bottom: height - 44 };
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
    point.pinned = point.row.slicer.name === chosen;
  }
  const frontier = paretoFrontier(points, chart.higher);
  const corners = [];
  frontier.forEach((point, index) => {
    if (index) corners.push([point.px, frontier[index - 1].py]);
    corners.push([point.px, point.py]);
  });
  const rank = (point) => (point.row.slicer.name === chosen ? 0 : frontier.includes(point) ? 1 : 2);
  const ordered = [...points].sort((a, b) => rank(a) - rank(b) || a.px - b.px);
  placeLabels(ordered, bounds, corners);

  const root = svg("svg", {
    width,
    height,
    viewBox: `0 0 ${width} ${height}`,
    role: "group",
    "aria-label": chart.title,
  });
  for (const tick of xAxis.ticks) {
    const x = xAxis.at(tick);
    root.append(
      svg("line", { class: "grid", x1: x, x2: x, y1: bounds.top, y2: bounds.bottom }),
      svg("line", { class: "tick", x1: x, x2: x, y1: bounds.bottom, y2: bounds.bottom + 4 }),
      svg("text", { x: Math.min(x, width - 16), y: bounds.bottom + 18, "text-anchor": "middle" }, tick.toLocaleString("en-US")),
    );
  }
  for (const tick of yAxis.ticks) {
    const y = yAxis.at(tick);
    root.append(
      svg("line", { class: "grid", x1: bounds.left, x2: bounds.right, y1: y, y2: y }),
      svg("line", { class: "tick", x1: bounds.left - 4, x2: bounds.left, y1: y, y2: y }),
      svg("text", { x: bounds.left - 8, y: y + 4, "text-anchor": "end" }, tick.toLocaleString("en-US")),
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
    svg("text", { x: (bounds.left + bounds.right) / 2, y: height - 6, "text-anchor": "middle" }, chart.xLabel),
    svg("text", { x: 11, y: middle, "text-anchor": "middle", transform: `rotate(-90 11 ${middle})` }, chart.yLabel),
    svg("polyline", {
      class: "frontier",
      points: corners.map((corner) => corner.map((value) => value.toFixed(1)).join(",")).join(" "),
    }),
  );
  for (const point of [...ordered].reverse()) {
    const { px, py, row, label } = point;
    const { name } = row.slicer;
    const fill = hue(name);
    const pick = () => ctx.set({ chosen: ctx.state.chosen === name ? "" : name });
    const leave = () => {
      link(null);
      hideTooltip();
    };
    root.append(
      svg(
        "g",
        {
          class: `point${name === chosen ? " chosen" : ""}${label.quiet ? " quiet" : ""}`,
          tabindex: 0,
          role: "button",
          "data-slicer": name,
          "data-key": `${chart.id}:${name}`,
          "aria-pressed": String(name === chosen),
          "aria-label": `${point.name}, ${chart.xFormat(point.x)} ${chart.xLabel}, ${chart.yFormat(point.y)} ${chart.yLabel}`,
          onclick: pick,
          onkeydown: (event) => {
            if (event.key !== "Enter" && event.key !== " ") return;
            event.preventDefault();
            pick();
          },
          onpointerenter: () => link(name),
          onpointermove: (event) => showTip(event, ...card(point)),
          onpointerleave: leave,
          onfocus: (event) => {
            if (!event.currentTarget.matches(":focus-visible")) return;
            link(name);
            showTip(event, ...card(point));
          },
          onblur: leave,
        },
        svg("circle", { class: "hit", cx: px, cy: py, r: 13 }),
        label.reach > 10 ? svg("line", { class: "leader-line", x1: px, y1: py, x2: label.x, y2: label.endY }) : null,
        row.slicer.kind === "wasm"
          ? svg("rect", { class: "mark", x: px - 5, y: py - 5, width: 10, height: 10, fill })
          : svg("circle", { class: "mark", cx: px, cy: py, r: 5.5, fill }),
        svg("text", { x: label.x, y: label.baseline, "text-anchor": label.anchor }, point.name),
      ),
    );
  }
  host.replaceChildren(root);
}

function inspector(rows, row, pinned, ctx) {
  if (!row) return el("section", { class: "inspector" });
  const { slicer } = row;
  const facts = [
    ["1T (ms)", fmt.ms(row.single)],
    slicer.kind === "wasm" ? ["Preview (ms)", fmt.ms(row.preview)] : ["MT (ms)", fmt.ms(row.multi)],
    ["Correctness", fmt.number(row.score, 1)],
    ["Peak RAM (MB)", fmt.number(row.memory)],
    ["Size (MB)", fmt.size(row.size)],
    ["Major faults", fmt.number(row.major)],
    ["Minor faults", fmt.number(row.minor)],
    ["Models completed", `${row.done}/${row.total}`],
  ];
  return el(
    "section",
    { class: "inspector" },
    el(
      "div",
      { class: "detail-card" },
      el("div", { class: "heading" }, logo(slicer, 24), el("h2", null, slicer.display_name), el("span", { class: "muted" }, slicer.version || "")),
      el(
        "table",
        { class: "facts" },
        el(
          "tbody",
          null,
          facts.map(([label, value]) => el("tr", null, el("th", { scope: "row" }, label), el("td", { class: "num" }, value))),
        ),
      ),
      el(
        "div",
        { class: "actions" },
        el("button", { type: "button", onclick: () => ctx.set({ view: "leaderboard", open: slicer.name }, true) }, "Models"),
        el(
          "button",
          {
            type: "button",
            onclick: () =>
              ctx.set({ view: "faults", slicer: slicer.name, category: "all", cls: "all", severity: "all", fault: "" }, true),
          },
          "Faults",
        ),
      ),
    ),
    el(
      "div",
      { class: "roster" },
      rows.map((item) => {
        const { name } = item.slicer;
        return el(
          "button",
          {
            type: "button",
            "data-slicer": name,
            "data-key": `roster:${name}`,
            "aria-pressed": String(name === pinned),
            onclick: () => ctx.set({ chosen: pinned === name ? "" : name }),
            onpointerenter: () => link(name),
            onpointerleave: () => link(null),
          },
          svg(
            "svg",
            { width: 10, height: 10, "aria-hidden": "true" },
            item.slicer.kind === "wasm"
              ? svg("rect", { x: 1, y: 1, width: 8, height: 8, fill: hue(name) })
              : svg("circle", { cx: 5, cy: 5, r: 4.5, fill: hue(name) }),
          ),
          who(item.slicer, 16),
        );
      }),
    ),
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
      title: "Speed vs Correctness",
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
      title: "Speed vs Peak RAM",
      x: time,
      y: (row) => row.memory,
      xLabel: timeLabel,
      yLabel: "Peak RAM (MB)",
      xFormat: fmt.ms,
      yFormat: (value) => fmt.number(value),
    },
    {
      id: "size",
      title: "Size vs Speed",
      x: (row) => row.size,
      y: time,
      xLabel: "Size (MB)",
      yLabel: timeLabel,
      xFormat: fmt.size,
      yFormat: fmt.ms,
    },
  ];
  const ranked = [...ctx.rows].sort((a, b) => (b.score ?? -1) - (a.score ?? -1) || a.single - b.single);
  const pinned = ctx.rows.find((row) => row.slicer.name === ctx.state.chosen)?.slicer.name || "";
  const shown = ctx.rows.find((row) => row.slicer.name === pinned) || ranked.find((row) => row.done === ctx.data.cases.length) || ranked[0];
  const hosts = charts.map(() => el("div", { class: "plot" }));
  const key = (width, mark) => svg("svg", { width, height: 12, "aria-hidden": "true" }, mark);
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
        { class: "legend" },
        el("span", null, key(12, svg("circle", { cx: 6, cy: 6, r: 5, fill: "#737373" })), "Native"),
        el("span", null, key(12, svg("rect", { x: 1, y: 1, width: 10, height: 10, fill: "#737373" })), "WASM"),
        el("span", null, key(26, svg("line", { class: "frontier", x1: 0, x2: 26, y1: 6, y2: 6 })), "Pareto frontier"),
      ),
    ),
    el(
      "div",
      { class: `charts${pinned ? " pinned" : ""}` },
      charts.map((chart, index) => el("section", null, el("h2", null, chart.title), hosts[index])),
      inspector(ctx.rows, shown, pinned, ctx),
    ),
  );
  const widths = new Map();
  observer = new ResizeObserver((entries) => {
    for (const { target } of entries) {
      if (widths.get(target) === target.clientWidth) continue;
      widths.set(target, target.clientWidth);
      draw(target, charts[hosts.indexOf(target)], ctx, pinned);
    }
  });
  return {
    node: page,
    mounted: () => {
      hosts.forEach((host, index) => {
        widths.set(host, host.clientWidth);
        draw(host, charts[index], ctx, pinned);
        observer.observe(host);
      });
    },
  };
}
