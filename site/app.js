import {
  COLORS,
  SHAPE_NAMES,
  bead,
  dropdown,
  el,
  emblem,
  faultChip,
  filament,
  fmt,
  geomean,
  groupFaults,
  hideTooltip,
  logScale,
  mean,
  median,
  paint,
  present,
  printTile,
  renderCharts,
  segments,
  showTip,
  skyline,
  spool,
  still,
  stopCharts,
} from "./charts.js?v=3";
import { renderCompare } from "./compare.js?v=3";
import { renderFaults, stopFaults } from "./faults.js?v=3";

const VIEWS = [
  ["leaderboard", "Leaderboard"],
  ["charts", "Charts"],
  ["faults", "Fault Explorer"],
  ["compare", "Head-to-Head"],
];
const PLATFORMS = ["linux-x64", "macos-arm64", "windows-x64", "wasm"];
const HOST = { wasm: "linux-x64" };
const GRADES = [
  [90, "A"],
  [80, "B"],
  [70, "C"],
  [60, "D"],
];
const LANGUAGES = { cpp: "C++", rust: "Rust", swift: "Swift", js: "JS", javascript: "JS", asm: "ASM", go: "Go", zig: "Zig", c: "C", blood: "Blood", wasm: "WASM" };
const DEFAULTS = {
  view: "leaderboard",
  platform: "all",
  kind: "all",
  support: "all",
  case: "all",
  sort: "score",
  dir: "desc",
  open: "",
  metric: "1t",
  scale: "log",
  chosen: "",
  slicer: "all",
  category: "all",
  cls: "all",
  severity: "all",
  fault: "",
  a: "",
  b: "",
  group: "slicing",
};

let data = null;
let state = { ...DEFAULTS };
let slicers = new Map();
let caseTitles = new Map();
let caseOrder = new Map();
let faultsById = new Map();
let faultPlatforms = new Map();
let platformsSeen = new Set();
let supportsSeen = new Set();
let lastView = "";
let lastOpen = "";

const isOk = (run) => !run.status || run.status === "ok";
const single = (run) => run.wall_1t_ms ?? (present(run.wasm_slice_ms) ? run.wasm_slice_ms + (run.wasm_init_ms || 0) : null);
const memory = (run) => run.peak_rss_mb ?? run.wasm_peak_mb ?? null;
const size = (run) => {
  if (present(run.binary_size_mb)) return run.binary_size_mb;
  const bytes = slicers.get(run.slicer)?.binary_size_bytes;
  return present(bytes) ? bytes / 1048576 : null;
};
const slicerTitle = (name) => slicers.get(name)?.display_name || name;
const caseTitle = (id) => caseTitles.get(id) || id;
const caseKey = (run) => [run.case, run.support_mode, run.profile].join("|");

function readHash() {
  const [view, query] = location.hash.slice(1).split("?");
  const next = { ...DEFAULTS };
  if (VIEWS.some(([id]) => id === view)) next.view = view;
  for (const [key, value] of new URLSearchParams(query || "")) if (key in DEFAULTS && key !== "view") next[key] = value;
  if (!COLUMNS.some((column) => column.id === next.sort)) next.sort = DEFAULTS.sort;
  return next;
}

function writeHash(push) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(state)) if (key !== "view" && value !== DEFAULTS[key]) query.set(key, value);
  const text = query.toString();
  history[push ? "pushState" : "replaceState"](null, "", `#${state.view}${text ? `?${text}` : ""}`);
}

function set(patch, push = false) {
  state = { ...state, ...patch };
  writeHash(push);
  render();
  if (push) window.scrollTo(0, 0);
}

function runsFor({ anyKind = false } = {}) {
  return data.runs.filter(
    (run) =>
      slicers.has(run.slicer) &&
      (state.platform === "all" || run.platform === state.platform) &&
      (anyKind || state.kind === "all" || slicers.get(run.slicer).kind === state.kind) &&
      (state.support === "all" || run.support_mode === state.support) &&
      (state.case === "all" || run.case === state.case),
  );
}

function visibleFaults() {
  return data.faults.filter(
    (fault) =>
      (state.platform === "all" ||
        fault.platform === state.platform ||
        faultPlatforms.get(fault.id)?.has(state.platform)) &&
      (state.kind === "all" || slicers.get(fault.slicer)?.kind === state.kind) &&
      (state.support === "all" || fault.support_mode === state.support) &&
      (state.case === "all" || fault.case === state.case),
  );
}

const runFaults = (run) => (run.fault_ids || []).map((id) => faultsById.get(id)).filter(Boolean);

function countFaults(runs, severity) {
  const worst = new Map();
  for (const run of runs) {
    const count = run[`${severity}_faults`];
    if (present(count)) worst.set(caseKey(run), Math.max(worst.get(caseKey(run)) || 0, count));
  }
  return [...worst.values()].reduce((sum, count) => sum + count, 0);
}

function gradeFor(score) {
  if (!present(score)) return "";
  return GRADES.find(([floor]) => score >= floor)?.[1] || "F";
}

function summarize() {
  const visible = runsFor();
  const groups = data.slicers
    .map((slicer) => {
      const runs = visible.filter((run) => run.slicer === slicer.name);
      const done = runs.filter(isOk);
      const known = [...new Set((done.length ? done : runs).map((run) => run.platform))];
      const platform = PLATFORMS.find((name) => known.includes(name)) || known[0];
      return { slicer, runs, done, platform, timed: done.filter((run) => run.platform === platform) };
    })
    .filter((group) => group.runs.length);
  const speedKey = (run) => `${HOST[run.platform] || run.platform}|${caseKey(run)}`;
  const fastest = new Map();
  for (const run of groups.flatMap((group) => group.done)) {
    const value = single(run);
    if (present(value)) fastest.set(speedKey(run), Math.min(fastest.get(speedKey(run)) ?? Infinity, value));
  }
  return groups.map(({ slicer, runs, done, platform, timed }) => {
    const checked = done.filter((run) => typeof run.determinism_1t_mt === "boolean");
    const score = mean(done.map((run) => run.oracle_score));
    const multi = median(timed.map((run) => run.wall_mt_ms));
    const preview = median(timed.map((run) => run.time_to_preview_ms));
    return {
      slicer,
      runs,
      platform,
      score,
      grade: gradeFor(score),
      major: done.length ? countFaults(done, "major") : null,
      single: median(timed.map(single)),
      ratio: geomean(timed.map((run) => single(run) / fastest.get(speedKey(run)))),
      multi,
      preview,
      parallel: slicer.kind === "wasm" ? preview : multi,
      memory: median(timed.map(memory)),
      size: median(timed.map(size)) ?? size({ slicer: slicer.name }),
      filament: median(timed.map((run) => run.filament_delta_pct)),
      printTime: median(timed.map((run) => run.print_time_delta_pct)),
      done: done.length,
      determinism: checked.length ? checked.filter((run) => run.determinism_1t_mt).length / checked.length : null,
      matched: checked.filter((run) => run.determinism_1t_mt).length,
      checked: checked.length,
    };
  });
}

const languageName = (slicer) => LANGUAGES[slicer.language] || slicer.language || "–";

function tags(slicer) {
  const names = [...new Set([slicer.kind === "wasm" ? "WASM" : null, languageName(slicer)])].filter(Boolean);
  return el(
    "span",
    { class: "tags" },
    names.map((name) => el("span", { class: `tag ${name.toLowerCase().replaceAll("+", "p")}` }, name)),
  );
}

const gradeKey = (grade) => (grade ? el("span", { class: `grade g${grade[0]}` }, grade) : null);

const scoreText = (score, grade) =>
  present(score) ? el("span", { class: "score" }, fmt.number(score, 1), gradeKey(grade)) : "–";

function runStatus(run) {
  if (!isOk(run)) return "failed";
  if (run.major_faults) return "major";
  return run.minor_faults ? "minor" : "clean";
}

const SEVERITY_ORDER = ["failed", "major", "minor", "clean"];

function openFault(fault) {
  set(
    {
      view: "faults",
      slicer: fault.slicer,
      case: state.case === "all" ? "all" : fault.case,
      category: "all",
      cls: "all",
      severity: "all",
      fault: fault.id,
    },
    true,
  );
}

function mosaic(row) {
  return el(
    "span",
    { class: "mosaic" },
    data.cases
      .filter((item) => state.case === "all" || item.id === state.case)
      .map((item) => {
        const runs = row.runs
          .filter((run) => run.case === item.id)
          .sort((a, b) => SEVERITY_ORDER.indexOf(runStatus(a)) - SEVERITY_ORDER.indexOf(runStatus(b)));
        const run = runs[0];
        const status = run ? runStatus(run) : "none";
        const faults = runs
          .flatMap(runFaults)
          .sort((a, b) => (a.severity === "major" ? 0 : 1) - (b.severity === "major" ? 0 : 1));
        const tip = (event) =>
          showTip(
            event,
            el("div", { class: "tip-name" }, printTile(status), caseTitle(item.id)),
            el(
              "div",
              { class: "tip-line" },
              run ? (isOk(run) ? scoreText(run.oracle_score, run.oracle_grade) : fmt.words(run.status)) : "Not run",
              groupFaults(faults).map((group) => el("span", null, fmt.words(group[0].fault_class))),
            ),
          );
        const props = { class: "cell", onpointermove: tip, onpointerleave: hideTooltip };
        if (!faults.length) return el("span", props, printTile(status));
        return el(
          "button",
          {
            ...props,
            type: "button",
            tabindex: -1,
            "aria-label": `${caseTitle(item.id)}, ${status}`,
            onclick: (event) => {
              event.stopPropagation();
              openFault(faults[0]);
            },
          },
          printTile(status),
        );
      }),
  );
}

const meter = (text, percent) => el("span", { class: "meter" }, el("span", { class: "reading" }, text), bead(percent));

const COLUMNS = [
  { id: "name", label: "Slicer", value: (row) => row.slicer.display_name.toLowerCase() },
  { id: "kind", label: "Kind", value: (row) => `${row.slicer.kind} ${languageName(row.slicer)}`, cell: (row) => tags(row.slicer) },
  { id: "done", label: "Models", value: (row) => row.done / row.runs.length, first: "desc", cell: mosaic },
  { id: "score", label: "Correctness", value: (row) => row.score, best: "desc", cell: (row) => scoreText(row.score, row.grade) },
  { id: "major", label: "Major faults", value: (row) => row.major, best: "asc" },
  { id: "single", label: "1T (ms)", value: (row) => row.single, best: "asc", bar: true, cell: (row) => fmt.ms(row.single) },
  { id: "parallel", label: "MT / preview (ms)", value: (row) => row.parallel, best: "asc", bar: true, cell: (row) => fmt.ms(row.parallel) },
  { id: "memory", label: "Peak RAM (MB)", value: (row) => row.memory, best: "asc", bar: true, cell: (row) => fmt.number(row.memory) },
  { id: "size", label: "Size (MB)", value: (row) => row.size, best: "asc", bar: true, cell: (row) => fmt.size(row.size) },
  { id: "ratio", label: "vs fastest", value: (row) => row.ratio, best: "asc", cell: (row) => fmt.ratio(row.ratio) },
  { id: "filament", label: "Filament Δ%", value: (row) => row.filament, best: "asc", cell: (row) => fmt.signed(row.filament) },
  { id: "printTime", label: "Print time Δ%", value: (row) => row.printTime, best: "asc", cell: (row) => fmt.signed(row.printTime) },
  {
    id: "determinism",
    label: "Determinism",
    value: (row) => row.determinism,
    best: "desc",
    cell: (row) =>
      row.checked ? el("span", { class: row.matched < row.checked ? "bad" : null }, `${row.matched}/${row.checked}`) : "–",
  },
];

function sortRows(rows) {
  const column = COLUMNS.find((item) => item.id === state.sort) || COLUMNS.find((item) => item.id === "score");
  const sign = state.dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const left = column.value(a);
    const right = column.value(b);
    const missing = (left === null || left === undefined) - (right === null || right === undefined);
    if (missing) return missing;
    const order = typeof left === "string" ? left.localeCompare(right, "en", { numeric: true }) : left - right;
    return sign * (order || 0) || (a.ratio ?? Infinity) - (b.ratio ?? Infinity) || 0;
  });
}

function faultLink(count, patch) {
  if (!present(count)) return "–";
  if (!count) return el("span", { class: "muted" }, "0");
  return el(
    "button",
    {
      type: "button",
      class: "count-key",
      onclick: (event) => {
        event.stopPropagation();
        set({ view: "faults", category: "all", cls: "all", fault: "", ...patch }, true);
      },
    },
    String(count),
  );
}

function breakdown(row) {
  const wasm = row.slicer.kind === "wasm";
  const visible = runsFor().filter(isOk);
  const scales = {
    single: logScale(visible.map(single)),
    multi: logScale(visible.map((run) => (wasm ? run.time_to_preview_ms : run.wall_mt_ms))),
    memory: logScale(visible.map(memory)),
  };
  const many = new Set(row.runs.map((run) => run.platform)).size > 1;
  const columns = [
    ["Model", (run) => el("span", { class: "model" }, printTile(runStatus(run)), caseTitle(run.case))],
    ...(many ? [["Platform", (run) => run.platform]] : []),
    [
      "Correctness",
      (run) =>
        isOk(run) ? scoreText(run.oracle_score, run.oracle_grade) : el("span", { class: "bad" }, fmt.words(run.status)),
      true,
    ],
    [
      "Faults",
      (run) =>
        el(
          "span",
          { class: "chips" },
          groupFaults(runFaults(run)).map((group) => faultChip(group, openFault)),
        ),
    ],
    ["1T (ms)", (run) => meter(fmt.ms(single(run)), scales.single(single(run))), true],
    wasm
      ? ["Preview (ms)", (run) => meter(fmt.ms(run.time_to_preview_ms), scales.multi(run.time_to_preview_ms)), true]
      : ["MT (ms)", (run) => meter(fmt.ms(run.wall_mt_ms), scales.multi(run.wall_mt_ms)), true],
    ["Peak RAM (MB)", (run) => meter(fmt.number(memory(run)), scales.memory(memory(run))), true],
    wasm ? ["Init (ms)", (run) => fmt.ms(run.wasm_init_ms), true] : ["Cold (ms)", (run) => fmt.ms(run.cold_wall_ms), true],
    ["Filament (g)", (run) => fmt.number(run.filament_g, 2), true],
    ["Δ%", (run) => fmt.signed(run.filament_delta_pct), true],
    ["Print time", (run) => fmt.duration(run.planner_print_time_s), true],
    ["Δ%", (run) => fmt.signed(run.print_time_delta_pct), true],
    ["G-code lines", (run) => fmt.number(run.gcode_lines), true],
  ];
  const place = (run) => caseOrder.get(run.case) ?? caseOrder.size;
  const runs = [...row.runs].sort(
    (a, b) =>
      place(a) - place(b) ||
      a.support_mode.localeCompare(b.support_mode) ||
      PLATFORMS.indexOf(a.platform) - PLATFORMS.indexOf(b.platform),
  );
  return el(
    "table",
    null,
    el("thead", null, el("tr", null, columns.map(([label, , num]) => el("th", { scope: "col", class: num ? "num" : null }, label)))),
    el(
      "tbody",
      null,
      runs.map((run) => el("tr", null, columns.map(([, read, num]) => el("td", { class: num ? "num" : null }, read(run))))),
    ),
  );
}

function reveal(name) {
  if (state.open !== name) set({ open: name });
  const row = document.querySelector(`[data-flip="${CSS.escape(name)}"]`);
  row?.scrollIntoView({ block: "center", behavior: still ? "auto" : "smooth" });
}

function leaders(rows) {
  const threaded = rows.some((row) => present(row.multi));
  const boards = [
    { label: "Fastest 1T", value: (row) => row.single, show: fmt.ms, unit: "ms" },
    {
      label: threaded ? "Fastest MT" : "Fastest preview",
      value: (row) => (threaded ? row.multi : row.preview),
      show: fmt.ms,
      unit: "ms",
    },
    { label: "Top correctness", value: (row) => row.score, show: (value) => fmt.number(value, 1), unit: "", higher: true },
    { label: "Smallest", value: (row) => row.size, show: fmt.size, unit: "MB" },
  ];
  return el(
    "div",
    { class: "leaders" },
    boards.map(({ label, value, show, unit, higher }) => {
      const ranked = rows
        .filter((row) => present(value(row)))
        .sort((a, b) => (higher ? value(b) - value(a) : value(a) - value(b)) || a.single - b.single);
      const first = ranked[0];
      if (!first) return el("div", { class: "leader-tile slab" }, el("span", { class: "leader-label" }, label), el("strong", null, "–"));
      const scale = logScale(ranked.map(value));
      const items = ranked.map((row) => ({
        name: row.slicer.name,
        title: row.slicer.display_name,
        text: `${show(value(row))}${unit ? ` ${unit}` : ""}`,
        share: higher ? Math.max(0.05, (value(row) - 60) / 40) : (105 - scale(value(row))) / 100,
      }));
      return el(
        "div",
        {
          class: "leader-tile slab",
          role: "button",
          tabindex: 0,
          style: paint(first.slicer.name),
          "data-spool": first.slicer.name,
          "data-key": `leader:${label}`,
          onclick: () => reveal(first.slicer.name),
          onkeydown: (event) => {
            if (event.key !== "Enter" && event.key !== " ") return;
            event.preventDefault();
            reveal(first.slicer.name);
          },
        },
        el(
          "div",
          { class: "leader-text" },
          el("span", { class: "leader-label" }, label),
          el("strong", null, show(value(first)), unit ? el("small", null, unit) : null),
          el("span", { class: "leader-name" }, spool(first.slicer, 20), el("span", null, first.slicer.display_name)),
        ),
        skyline(items, reveal),
      );
    }),
  );
}

function renderLeaderboard(ctx) {
  const rows = sortRows(ctx.rows);
  const scales = new Map(
    COLUMNS.filter((column) => column.bar).map((column) => [column.id, logScale(rows.map(column.value))]),
  );
  const sortBy = (column) => {
    const first = column.best || column.first || "asc";
    set({ sort: column.id, dir: state.sort === column.id ? (state.dir === "asc" ? "desc" : "asc") : first });
  };
  const head = COLUMNS.map((column) => {
    const active = column.id === state.sort;
    return el(
      "th",
      {
        scope: "col",
        class: `${column.best ? "num " : ""}c-${column.id}`,
        "aria-sort": active ? (state.dir === "asc" ? "ascending" : "descending") : null,
      },
      el(
        "button",
        { type: "button", "data-key": `sort:${column.id}`, "data-active": String(active), onclick: () => sortBy(column) },
        el("span", { class: "arrow", "aria-hidden": "true" }, active ? (state.dir === "asc" ? "↑" : "↓") : ""),
        column.label,
      ),
    );
  });
  const body = rows.flatMap((row) => {
    const { name } = row.slicer;
    const open = state.open === name;
    const toggle = () => set({ open: open ? "" : name });
    const cells = COLUMNS.map((column) => {
      if (column.id === "name") {
        return el(
          "td",
          { class: "c-name" },
          el(
            "button",
            {
              type: "button",
              class: "who",
              "data-key": `row:${name}`,
              "aria-expanded": String(open),
              onclick: (event) => {
                event.stopPropagation();
                toggle();
              },
            },
            spool(row.slicer, 28),
            el("span", null, el("b", null, row.slicer.display_name), el("small", null, row.slicer.version || "")),
          ),
        );
      }
      if (column.id === "major") {
        return el("td", { class: "num c-major" }, faultLink(row.major, { slicer: name, severity: "major" }));
      }
      const content = column.bar ? meter(column.cell(row), scales.get(column.id)(column.value(row))) : column.cell(row);
      return el("td", { class: `${column.best ? "num " : ""}c-${column.id}` }, content);
    });
    const main = el(
      "tr",
      { class: `row${open ? " open" : ""}`, style: paint(name), "data-spool": name, "data-flip": name, onclick: toggle },
      cells,
    );
    if (!open) return [main];
    const fresh = lastOpen !== name ? " fresh" : "";
    return [
      main,
      el(
        "tr",
        { class: `detail${fresh}`, style: paint(name) },
        el("td", { colspan: COLUMNS.length }, el("div", { class: "drawer" }, breakdown(row))),
      ),
    ];
  });
  const hardware = Object.entries(data.hardware || {});
  const node = el(
    "div",
    null,
    leaders(rows),
    rows.length
      ? el(
          "div",
          { class: "slab board-slab" },
          el(
            "div",
            { class: "scroll", "data-scroll": "board" },
            el("table", { class: "board" }, el("thead", null, el("tr", null, head)), el("tbody", null, body)),
          ),
        )
      : el("div", { class: "empty" }, "No results"),
    new Set(hardware.map(([, text]) => text)).size > 1
      ? el(
          "table",
          { class: "hardware" },
          el("tbody", null, hardware.map(([name, text]) => el("tr", null, el("td", null, name), el("td", null, text)))),
        )
      : null,
  );
  return { node, mounted: () => {} };
}

function renderChrome() {
  document.getElementById("tabs").replaceChildren(
    ...VIEWS.map(([id, label]) =>
      el(
        "button",
        {
          type: "button",
          class: `tab-${id}`,
          "data-key": `tab:${id}`,
          "aria-current": state.view === id ? "page" : null,
          onclick: () => state.view !== id && set({ view: id }, true),
        },
        label,
      ),
    ),
  );
  const labels = (values, seen, current) => [
    ["all", "All"],
    ...values.map((value) => [value, value, { disabled: !seen.has(value) && value !== current }]),
  ];
  const kind = segments(
    "Kind",
    [["all", "All"], ["native", "Native"], ["wasm", "WASM"]],
    state.view === "compare" ? "all" : state.kind,
    (value) => set({ kind: value }),
    "kind",
  );
  if (state.view === "compare") kind.classList.add("away");
  document.getElementById("filters").replaceChildren(
    segments("Platform", labels(PLATFORMS, platformsSeen, state.platform), state.platform, (value) => set({ platform: value }), "platform"),
    segments("Support", labels(["off", "normal", "tree"], supportsSeen, state.support), state.support, (value) => set({ support: value }), "support"),
    dropdown("Model", [["all", "All models"], ...caseTitles], state.case, (value) => set({ case: value }), "case"),
    kind,
  );
}

function glide(view, before) {
  if (still) return;
  for (const row of view.querySelectorAll("[data-flip]")) {
    const from = before.get(row.dataset.flip);
    if (from === undefined) continue;
    const shift = from - row.getBoundingClientRect().top;
    if (Math.abs(shift) < 1) continue;
    row.animate([{ transform: `translateY(${shift}px)` }, { transform: "translateY(0)" }], {
      duration: 380,
      easing: "cubic-bezier(.25,.85,.3,1)",
    });
  }
}

function render() {
  const view = document.getElementById("view");
  const entering = lastView !== state.view;
  const focused = document.activeElement?.dataset?.key;
  const before = new Map([...view.querySelectorAll("[data-flip]")].map((row) => [row.dataset.flip, row.getBoundingClientRect().top]));
  const scrolls = new Map(
    [...view.querySelectorAll("[data-scroll]")].map((node) => [node.dataset.scroll, [node.scrollLeft, node.scrollTop]]),
  );
  stopCharts();
  stopFaults();
  renderChrome();
  document.body.dataset.view = state.view;
  view.classList.toggle("enter", entering);
  if (entering) {
    const badge = document.getElementById("emblem");
    badge.style.removeProperty("--filament");
    emblem(badge, state.view);
    const tabs = document.getElementById("tabs");
    const tab = tabs.querySelector('[aria-current="page"]');
    tabs.scrollLeft = tab.offsetLeft - tabs.offsetLeft - (tabs.clientWidth - tab.offsetWidth) / 2;
  }
  const ctx = {
    data,
    state,
    set,
    entering,
    rows: summarize(),
    runsFor,
    visibleFaults,
    runFaults,
    countFaults,
    slicerTitle,
    caseTitle,
    isOk,
    runStatus,
    openFault,
    single,
    memory,
    size,
  };
  const renderers = { leaderboard: renderLeaderboard, charts: renderCharts, faults: renderFaults, compare: renderCompare };
  const page = renderers[state.view](ctx);
  view.replaceChildren(page.node);
  page.mounted();
  for (const node of view.querySelectorAll("[data-scroll]")) {
    const saved = scrolls.get(node.dataset.scroll);
    if (saved) [node.scrollLeft, node.scrollTop] = saved;
  }
  if (!entering) glide(view, before);
  lastView = state.view;
  lastOpen = state.open;
  if (focused) document.querySelector(`[data-key="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
}

function index(bundle) {
  data = {
    ...bundle,
    slicers: (bundle.slicers || []).map((slicer) => ({ ...slicer, display_name: slicer.display_name || slicer.name })),
    cases: bundle.cases || [],
    runs: bundle.runs || [],
    faults: bundle.faults || [],
  };
  slicers = new Map(data.slicers.map((slicer) => [slicer.name, slicer]));
  caseTitles = new Map(data.cases.map((item) => [item.id, item.title || item.id]));
  caseOrder = new Map([...caseTitles.keys()].map((id, position) => [id, position]));
  faultsById = new Map(data.faults.map((fault) => [fault.id, fault]));
  platformsSeen = new Set(data.runs.map((run) => run.platform));
  supportsSeen = new Set(data.runs.map((run) => run.support_mode));
  faultPlatforms = new Map();
  for (const run of data.runs) {
    for (const id of run.fault_ids || []) {
      if (!faultPlatforms.has(id)) faultPlatforms.set(id, new Set());
      faultPlatforms.get(id).add(run.platform);
    }
  }
}

async function start() {
  const response = await fetch("data/benchmark.json", { cache: "no-cache" });
  if (!response.ok) throw new Error(`data/benchmark.json returned ${response.status}`);
  index(await response.json());
  const machines = [...new Set(Object.values(data.hardware || {}))];
  document.getElementById("meta").replaceChildren(
    ...[
      machines.length === 1 ? el("span", null, machines[0].replace(/ \d+-Core Processor$/, "")) : null,
      data.sample ? el("span", { class: "sample" }, "Sample data") : null,
      data.suite ? el("span", null, `${data.suite} suite`) : null,
      data.generated_at ? el("span", null, data.generated_at.slice(0, 10)) : null,
    ].filter(Boolean),
  );
  const badge = document.getElementById("emblem");
  let printed = 0;
  badge.addEventListener("click", () => {
    printed += 1;
    badge.style.setProperty("--filament", COLORS[(printed * 4 + 6) % COLORS.length]);
    emblem(badge, SHAPE_NAMES[(printed + 3) % SHAPE_NAMES.length]);
  });
  document.addEventListener("pointerover", (event) => {
    if (badge.contains(event.target)) return;
    const source = event.target.closest?.("[data-spool]");
    if (source) badge.style.setProperty("--filament", filament(source.dataset.spool));
    else badge.style.removeProperty("--filament");
  });
  const viewer = document.getElementById("viewer");
  viewer.addEventListener("click", (event) => {
    if (event.target === viewer) viewer.close();
  });
  document.getElementById("viewer-close").addEventListener("click", () => viewer.close());
  window.addEventListener("popstate", () => {
    viewer.close();
    state = readHash();
    render();
  });
  state = readHash();
  render();
}

start().catch((error) => {
  document.getElementById("view").replaceChildren(el("div", { class: "empty" }, error.message));
});
