const SVG = "http://www.w3.org/2000/svg";

function build(node, props, children) {
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.setAttribute("class", value);
    else if (key === "value" || key === "selected") node[key] = value;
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
      options.map(([value, text]) =>
        el(
          "button",
          {
            type: "button",
            "data-key": `${key}:${value}`,
            "aria-pressed": String(value === current),
            onclick: () => pick(value),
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

function logTicks(low, high) {
  const ticks = [];
  for (let power = Math.floor(Math.log10(low)); power <= Math.ceil(Math.log10(high)); power += 1) {
    for (const unit of [1, 2, 5]) {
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
    return {
      ticks: logTicks(low, high),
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

function placeLabels(points, bounds, frontier, chosen) {
  const taken = points.map(({ px, py }) => ({ left: px - 6, right: px + 6, top: py - 6, bottom: py + 6 }));
  for (let index = 1; index < frontier.length; index += 1) {
    const from = frontier[index - 1];
    const to = frontier[index];
    const steps = Math.ceil(Math.hypot(to.px - from.px, to.py - from.py) / 4);
    for (let step = 0; step <= steps; step += 1) {
      const x = from.px + ((to.px - from.px) * step) / steps;
      const y = from.py + ((to.py - from.py) * step) / steps;
      taken.push({ left: x - 2, right: x + 2, top: y - 2, bottom: y + 2 });
    }
  }
  for (const point of points) {
    const width = textWidth(point.name);
    const { px, py } = point;
    const spots = [
      [px + 9, py + 4],
      [px - 9 - width, py + 4],
      [px - width / 2, py - 10],
      [px - width / 2, py + 19],
      [px + 7, py - 8],
      [px + 7, py + 16],
      [px - 7 - width, py - 8],
      [px - 7 - width, py + 16],
      [px - width / 2, py - 24],
      [px - width / 2, py + 33],
    ];
    let choice = null;
    for (const [left, baseline] of spots) {
      const box = { left, right: left + width, top: baseline - 11, bottom: baseline + 3 };
      const outside =
        Math.max(0, bounds.left + 3 - box.left) +
        Math.max(0, box.right - bounds.right + 3) +
        Math.max(0, bounds.top + 3 - box.top) +
        Math.max(0, box.bottom - bounds.bottom + 3);
      const cost = outside * 100 + taken.reduce((sum, other) => sum + overlap(box, other), 0);
      if (!choice || cost < choice.cost) choice = { cost, box, left, baseline };
      if (cost === 0) break;
    }
    const required = frontier.includes(point) || point.row.slicer.name === chosen;
    point.labelled = required || choice.cost < 12;
    if (!point.labelled) continue;
    taken.push(choice.box);
    point.labelX = choice.left;
    point.labelY = choice.baseline;
  }
}

function showTooltip(event, point, chart) {
  const tip = document.getElementById("tooltip");
  const line = (value, label) => el("tr", null, el("td", { class: "num" }, value), el("td", { class: "muted" }, label));
  tip.replaceChildren(
    el("div", { class: "name" }, point.name),
    el(
      "table",
      null,
      el(
        "tbody",
        null,
        line(chart.xFormat(point.x), chart.xLabel),
        line(chart.yFormat(point.y), chart.yLabel),
        line(point.row.platform, "Timed on"),
      ),
    ),
  );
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

function draw(host, chart, ctx, chosen) {
  const width = Math.max(300, host.clientWidth);
  const height = host.clientHeight;
  const bounds = { left: 68, right: width - 1, top: 8, bottom: height - 46 };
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
  const rank = (point) => (frontier.includes(point) ? 0 : point.row.slicer.name === chosen ? 1 : 2);
  const ordered = [...points].sort((a, b) => rank(a) - rank(b) || a.px - b.px);
  placeLabels(ordered, bounds, frontier, chosen);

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
      svg("text", { x: Math.min(x, width - 14), y: bounds.bottom + 18, "text-anchor": "middle" }, tick.toLocaleString("en-US")),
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
    svg("text", { x: (bounds.left + bounds.right) / 2, y: height - 8, "text-anchor": "middle" }, chart.xLabel),
    svg("text", { x: 12, y: middle, "text-anchor": "middle", transform: `rotate(-90 12 ${middle})` }, chart.yLabel),
    svg("polyline", { class: "frontier", points: frontier.map((point) => `${point.px},${point.py}`).join(" ") }),
  );
  for (const point of [...ordered].reverse()) {
    const { px, py, row } = point;
    const pick = () => ctx.set({ chosen: row.slicer.name });
    const classes = ["point"];
    if (frontier.includes(point)) classes.push("best");
    if (row.slicer.name === chosen) classes.push("chosen");
    root.append(
      svg(
        "g",
        {
          class: classes.join(" "),
          tabindex: 0,
          role: "button",
          "data-key": `${chart.id}:${row.slicer.name}`,
          "aria-label": `${point.name}, ${chart.xFormat(point.x)} ${chart.xLabel}, ${chart.yFormat(point.y)} ${chart.yLabel}`,
          onclick: pick,
          onkeydown: (event) => {
            if (event.key !== "Enter" && event.key !== " ") return;
            event.preventDefault();
            pick();
          },
          onpointermove: (event) => showTooltip(event, point, chart),
          onpointerleave: hideTooltip,
          onfocus: (event) => event.currentTarget.matches(":focus-visible") && showTooltip(event, point, chart),
          onblur: hideTooltip,
        },
        svg("circle", { class: "hit", cx: px, cy: py, r: 13 }),
        row.slicer.kind === "wasm"
          ? svg("rect", { class: "mark", x: px - 5, y: py - 5, width: 10, height: 10 })
          : svg("circle", { class: "mark", cx: px, cy: py, r: 5.5 }),
        point.labelled ? svg("text", { x: point.labelX, y: point.labelY }, point.name) : null,
      ),
    );
  }
  host.replaceChildren(root);
}

function inspector(row, ctx) {
  if (!row) return el("section", { class: "inspector" });
  const facts = [
    ["Version", row.slicer.version || NONE],
    ["Timed on", row.platform],
    ["Correctness", fmt.number(row.score, 1)],
    ["Major faults", fmt.number(row.major)],
    ["1T (ms)", fmt.ms(row.single)],
    row.slicer.kind === "wasm" ? ["Preview (ms)", fmt.ms(row.preview)] : ["MT (ms)", fmt.ms(row.multi)],
    ["Peak RAM (MB)", fmt.number(row.memory)],
    ["Size (MB)", fmt.size(row.size)],
  ];
  return el(
    "section",
    { class: "inspector" },
    el("h2", null, row.slicer.display_name),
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
      { class: "controls" },
      el(
        "button",
        { type: "button", onclick: () => ctx.set({ view: "leaderboard", open: row.slicer.name }, true) },
        "Results by model",
      ),
      el(
        "button",
        {
          type: "button",
          onclick: () =>
            ctx.set({ view: "faults", slicer: row.slicer.name, category: "all", cls: "all", severity: "all", fault: "" }, true),
        },
        "Faults",
      ),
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
  const timeLabel = threaded ? "Median MT wall time (ms)" : "Median 1T wall time (ms)";
  const charts = [
    {
      id: "correctness",
      title: "Speed vs correctness",
      x: time,
      y: (row) => row.score,
      xLabel: timeLabel,
      yLabel: "Correctness score",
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
      yLabel: "Median peak RAM (MB)",
      xFormat: fmt.ms,
      yFormat: (value) => fmt.number(value),
    },
    {
      id: "size",
      title: "Size vs speed",
      x: (row) => row.size,
      y: time,
      xLabel: "Binary or bundle size (MB)",
      yLabel: timeLabel,
      xFormat: fmt.size,
      yFormat: fmt.ms,
    },
  ];
  const fallback = [...ctx.rows].filter((row) => present(row.score)).sort((a, b) => b.score - a.score || a.single - b.single)[0];
  const chosen = ctx.rows.find((row) => row.slicer.name === ctx.state.chosen) || fallback || ctx.rows[0];
  const hosts = charts.map(() => el("div", { class: "plot" }));
  const key = (mark) => svg("svg", { width: 24, height: 12, "aria-hidden": "true" }, mark);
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
        el("span", null, key(svg("circle", { cx: 12, cy: 6, r: 5, fill: "#777" })), "Native"),
        el("span", null, key(svg("rect", { x: 7, y: 1, width: 10, height: 10, fill: "#777" })), "WASM"),
        el(
          "span",
          null,
          key(svg("line", { x1: 0, x2: 24, y1: 6, y2: 6, stroke: "#4c1d95", "stroke-width": 1.5, "stroke-dasharray": "5 4" })),
          "Pareto frontier",
        ),
      ),
    ),
    el(
      "div",
      { class: "charts" },
      charts.map((chart, index) => el("section", null, el("h2", null, chart.title), hosts[index])),
      inspector(chosen, ctx),
    ),
  );
  const widths = new Map();
  observer = new ResizeObserver((entries) => {
    for (const { target } of entries) {
      if (widths.get(target) === target.clientWidth) continue;
      widths.set(target, target.clientWidth);
      draw(target, charts[hosts.indexOf(target)], ctx, chosen?.slicer.name);
    }
  });
  return {
    node: page,
    mounted: () => {
      hosts.forEach((host, index) => {
        widths.set(host, host.clientWidth);
        draw(host, charts[index], ctx, chosen?.slicer.name);
        observer.observe(host);
      });
    },
  };
}
