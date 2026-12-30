import {
  dropdown,
  el,
  faultLinks,
  fmt,
  geomean,
  hideTooltip,
  logo,
  mean,
  median,
  present,
  renderOverview,
  segments,
  showTip,
  stopCharts,
} from "./charts.js?v=6";
import { renderCompare } from "./compare.js?v=6";
import { renderFaults, stopFaults } from "./faults.js?v=6";

const VIEWS = [
  ["overview", "Overview"],
  ["leaderboard", "Leaderboard"],
  ["faults", "Fault Explorer"],
  ["compare", "Head-to-Head"],
];
const ALIASES = { charts: "overview" };
const SHORT_TITLES = {
  cube_20: "Cube",
  thin_wall_comb: "Thin wall",
  bridge_span: "Bridge",
  overhang_tower: "Overhang+",
  hollow_ring_holes: "Holes",
  benchy: "Benchy",
  pi4_case: "Pi 4",
  mini_z_bottom: "MINI Z",
  gridfinity_5x3: "Gridfinity",
  nema23_gearbox: "Gearbox",
  moon_tycho: "Moon",
  so101_arm_supports: "SO-101+",
};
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
  view: "overview",
  platform: "all",
  kind: "all",
  support: "all",
  case: "all",
  sort: "score",
  dir: "desc",
  open: "",
  rank: "1t",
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
  pair: "1t",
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
const shortTitle = (id) => SHORT_TITLES[id] || caseTitle(id);
const casePlace = (run) => caseOrder.get(run.case) ?? caseOrder.size;
const caseKey = (run) => [run.case, run.support_mode, run.profile].join("|");

function readHash() {
  const [name, query] = location.hash.slice(1).split("?");
  const view = ALIASES[name] || name;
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

function runsFor({ anyKind = false, anyCase = false } = {}) {
  return data.runs.filter(
    (run) =>
      slicers.has(run.slicer) &&
      (state.platform === "all" || run.platform === state.platform) &&
      (anyKind || state.kind === "all" || slicers.get(run.slicer).kind === state.kind) &&
      (state.support === "all" || run.support_mode === state.support) &&
      (anyCase || state.case === "all" || run.case === state.case),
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
  const attempted = new Map();
  for (const { runs } of groups) {
    for (const key of new Set(runs.map(caseKey))) attempted.set(key, (attempted.get(key) || 0) + 1);
  }
  const shared = new Set([...attempted.entries()].filter(([, count]) => count === groups.length).map(([key]) => key));
  const speedKey = (run) => `${HOST[run.platform] || run.platform}|${caseKey(run)}`;
  const fastest = new Map();
  for (const run of groups.flatMap((group) => group.done)) {
    const value = single(run);
    if (present(value)) fastest.set(speedKey(run), Math.min(fastest.get(speedKey(run)) ?? Infinity, value));
  }
  return groups.map(({ slicer, runs, done, platform, timed }) => {
    const fair = shared.size ? timed.filter((run) => shared.has(caseKey(run))) : timed;
    const comparable = fair.length ? fair : timed;
    const checked = done.filter((run) => typeof run.determinism_1t_mt === "boolean");
    const score = mean(done.map((run) => run.oracle_score));
    const multi = median(comparable.map((run) => run.wall_mt_ms));
    const preview = median(comparable.map((run) => run.time_to_preview_ms));
    return {
      slicer,
      runs,
      platform,
      score,
      grade: gradeFor(score),
      major: done.length ? countFaults(done, "major") : null,
      minor: done.length ? countFaults(done, "minor") : null,
      single: median(comparable.map(single)),
      ratio: geomean(comparable.map((run) => single(run) / fastest.get(speedKey(run)))),
      multi,
      preview,
      parallel: slicer.kind === "wasm" ? preview : multi,
      memory: median(comparable.map(memory)),
      size: median(timed.map(size)) ?? size({ slicer: slicer.name }),
      filament: median(comparable.map((run) => run.filament_delta_pct)),
      printTime: median(comparable.map((run) => run.print_time_delta_pct)),
      done: done.length,
      total: runs.length,
      determinism: checked.length ? checked.filter((run) => run.determinism_1t_mt).length / checked.length : null,
      matched: checked.filter((run) => run.determinism_1t_mt).length,
      checked: checked.length,
    };
  });
}

const typeLabel = (slicer) => {
  const language = LANGUAGES[slicer.language] || slicer.language;
  const kind = slicer.kind === "wasm" ? "WASM" : "Native";
  return language && language !== kind ? `${kind} · ${language}` : kind;
};

const scoreText = (score, grade) =>
  present(score)
    ? el("span", { class: "score" }, fmt.number(score, 1), el("span", { class: `grade g${(grade || "F")[0]}` }, grade || ""))
    : "–";

function runStatus(run) {
  if (run.status === "timeout") return "none";
  if (!isOk(run) || run.major_faults) return "major";
  if (run.oracle_score >= 100) return "clean";
  return run.oracle_score >= 90 ? "minor" : "fair";
}

const SEVERITY_ORDER = ["major", "fair", "minor", "clean", "none"];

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

const square = (status) => el("span", { class: `square ${status}` });

function modelSquares(row) {
  return el(
    "span",
    { class: "squares" },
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
            el("div", { class: "tip-line" }, el("b", null, caseTitle(item.id)), run && isOk(run) ? scoreText(run.oracle_score, run.oracle_grade) : null),
            run ? (isOk(run) ? null : el("div", { class: "muted" }, fmt.words(run.status))) : el("div", { class: "muted" }, "Not run"),
            ...[...new Set(faults.map((fault) => fault.fault_class))].map((name) => el("div", { class: "muted" }, fmt.words(name))),
          );
        const props = { class: "cell", onpointermove: tip, onpointerleave: hideTooltip };
        if (!faults.length) return el("span", props, square(status));
        return el(
          "button",
          {
            ...props,
            type: "button",
            tabindex: -1,
            "aria-label": `${caseTitle(item.id)}, ${fmt.words(faults[0].fault_class)}`,
            onclick: (event) => {
              event.stopPropagation();
              openFault(faults[0]);
            },
          },
          square(status),
        );
      }),
  );
}

function hairline(value, values) {
  const known = values.filter((item) => present(item) && item > 0).map(Math.log);
  if (!present(value) || value <= 0 || !known.length) return null;
  const low = Math.min(...known);
  const span = Math.max(...known) - low;
  const share = span ? 4 + (96 * (Math.log(value) - low)) / span : 100;
  return el("span", { class: "hairline", "aria-hidden": "true" }, el("span", { style: `width:${share.toFixed(1)}%` }));
}

const COLUMNS = [
  { id: "name", label: "Slicer", width: 16.5, value: (row) => row.slicer.display_name.toLowerCase() },
  { id: "kind", label: "Type", width: 9.5, value: (row) => typeLabel(row.slicer), cell: (row) => typeLabel(row.slicer) },
  { id: "done", label: "Models", width: 11.5, value: (row) => row.done / row.total, first: "desc", cell: modelSquares },
  { id: "score", label: "Score", width: 7, value: (row) => row.score, best: "desc", cell: (row) => scoreText(row.score, row.grade) },
  { id: "major", label: "Major faults", width: 8, value: (row) => row.major, best: "asc" },
  { id: "single", label: "1T (ms)", width: 8.5, value: (row) => row.single, best: "asc", cell: (row) => fmt.ms(row.single) },
  { id: "parallel", label: "MT / Preview (ms)", width: 11, value: (row) => row.parallel, best: "asc", cell: (row) => fmt.ms(row.parallel) },
  { id: "memory", label: "Peak RAM (MB)", width: 9.5, value: (row) => row.memory, best: "asc", cell: (row) => fmt.number(row.memory) },
  { id: "size", label: "Size (MB)", width: 7, value: (row) => row.size, best: "asc", cell: (row) => fmt.size(row.size) },
  { id: "filament", label: "Filament Δ%", width: 8, value: (row) => row.filament, best: "asc", cell: (row) => fmt.signed(row.filament) },
  {
    id: "determinism",
    label: "1T = MT",
    width: 6.5,
    value: (row) => row.determinism,
    best: "desc",
    cell: (row) =>
      row.checked
        ? el("span", { class: row.matched < row.checked ? "bad" : null }, `${row.matched}/${row.checked}`)
        : el("span", { class: "muted" }, "–"),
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
      class: "link bad",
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
  const many = new Set(row.runs.map((run) => run.platform)).size > 1;
  const columns = [
    ["Model", (run) => el("span", { class: "model" }, square(runStatus(run)), caseTitle(run.case))],
    ...(many ? [["Platform", (run) => run.platform]] : []),
    [
      "Score",
      (run) =>
        isOk(run) ? scoreText(run.oracle_score, run.oracle_grade) : el("span", { class: "bad" }, fmt.words(run.status)),
      true,
    ],
    ["Faults", (run) => faultLinks(runFaults(run), openFault)],
    ["1T (ms)", (run) => fmt.ms(single(run)), true],
    wasm ? ["Preview (ms)", (run) => fmt.ms(run.time_to_preview_ms), true] : ["MT (ms)", (run) => fmt.ms(run.wall_mt_ms), true],
    wasm ? ["Init (ms)", (run) => fmt.ms(run.wasm_init_ms), true] : ["Cold (ms)", (run) => fmt.ms(run.cold_wall_ms), true],
    ["Peak RAM (MB)", (run) => fmt.number(memory(run)), true],
    ["Filament (g)", (run) => fmt.number(run.filament_g, 2), true],
    ["Δ%", (run) => fmt.signed(run.filament_delta_pct), true],
    ["Print time", (run) => fmt.duration(run.planner_print_time_s), true],
    ["Δ%", (run) => fmt.signed(run.print_time_delta_pct), true],
    ["G-code lines", (run) => fmt.number(run.gcode_lines), true],
  ];
  const runs = [...row.runs].sort(
    (a, b) =>
      casePlace(a) - casePlace(b) ||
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
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  document
    .querySelector(`[data-key="row:${CSS.escape(name)}"]`)
    ?.closest("tr")
    .scrollIntoView({ block: "center", behavior: calm ? "auto" : "smooth" });
}

function openBreakdown(name) {
  set({ view: "leaderboard", open: name }, true);
  reveal(name);
}

function leaders(rows) {
  const threaded = rows.some((row) => present(row.multi));
  const boards = [
    { label: "Fastest 1T", value: (row) => row.single, show: fmt.ms, unit: () => "ms" },
    {
      label: threaded ? "Fastest MT" : "Fastest preview",
      value: (row) => (threaded ? row.multi : row.preview),
      show: fmt.ms,
      unit: () => "ms",
    },
    {
      label: "Top correctness",
      value: (row) => row.score,
      show: (value) => fmt.number(value, 1),
      unit: (row) => `${row.done}/${row.total} models`,
      higher: true,
    },
    { label: "Smallest size", value: (row) => row.size, show: fmt.size, unit: () => "MB" },
  ];
  return el(
    "div",
    { class: "leaders" },
    boards.map(({ label, value, show, unit, higher }) => {
      const first = rows
        .filter((row) => present(value(row)))
        .sort((a, b) => (higher ? value(b) - value(a) : value(a) - value(b)) || a.single - b.single)[0];
      if (!first) return el("div", { class: "leader" }, el("span", { class: "muted" }, label), el("strong", null, "–"));
      return el(
        "button",
        { type: "button", class: "leader", "data-key": `leader:${label}`, onclick: () => reveal(first.slicer.name) },
        el("span", { class: "muted" }, label),
        el("strong", null, show(value(first)), el("small", null, unit(first))),
        el("span", { class: "who" }, logo(first.slicer, 20), el("span", null, first.slicer.display_name)),
      );
    }),
  );
}

function renderLeaderboard(ctx) {
  const rows = sortRows(ctx.rows);
  const times = rows.map((row) => row.single);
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
        class: column.best ? "num" : null,
        "aria-sort": active ? (state.dir === "asc" ? "ascending" : "descending") : null,
      },
      el(
        "button",
        { type: "button", "data-key": `sort:${column.id}`, "data-active": String(active), onclick: () => sortBy(column) },
        column.label,
        el("span", { class: "arrow", "aria-hidden": "true" }, active ? (state.dir === "asc" ? "↑" : "↓") : ""),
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
          null,
          el(
            "button",
            {
              type: "button",
              class: "slicer",
              "data-key": `row:${name}`,
              "aria-expanded": String(open),
              onclick: (event) => {
                event.stopPropagation();
                toggle();
              },
            },
            logo(row.slicer, 22),
            el("span", null, el("b", null, row.slicer.display_name), el("small", null, row.slicer.version || "")),
          ),
        );
      }
      if (column.id === "major") return el("td", { class: "num" }, faultLink(row.major, { slicer: name, severity: "major" }));
      return el(
        "td",
        { class: column.best ? "num" : null },
        column.cell(row),
        column.id === "single" ? hairline(row.single, times) : null,
      );
    });
    const main = el("tr", { class: `row${open ? " open" : ""}`, onclick: toggle }, cells);
    return open ? [main, el("tr", { class: "detail" }, el("td", { colspan: COLUMNS.length }, breakdown(row)))] : [main];
  });
  const hardware = Object.entries(data.hardware || {});
  const node = el(
    "div",
    null,
    leaders(rows),
    rows.length
      ? el(
          "div",
          { class: "scroll", "data-scroll": "board" },
          el(
            "table",
            { class: "board" },
            el("colgroup", null, COLUMNS.map((column) => el("col", { style: `width:${column.width}%` }))),
            el("thead", null, el("tr", null, head)),
            el("tbody", null, body),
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
  if (state.view === "compare") kind.style.visibility = "hidden";
  document.getElementById("filters").replaceChildren(
    segments("Platform", labels(PLATFORMS, platformsSeen, state.platform), state.platform, (value) => set({ platform: value }), "platform"),
    segments("Support", labels(["off", "normal", "tree"], supportsSeen, state.support), state.support, (value) => set({ support: value }), "support"),
    dropdown("Model", [["all", "All models"], ...caseTitles], state.case, (value) => set({ case: value }), "case"),
    kind,
  );
}

function render() {
  const view = document.getElementById("view");
  const entering = lastView !== state.view;
  const focused = document.activeElement?.dataset?.key;
  const scrolls = new Map(
    [...view.querySelectorAll("[data-scroll]")].map((node) => [node.dataset.scroll, [node.scrollLeft, node.scrollTop]]),
  );
  stopCharts();
  stopFaults();
  renderChrome();
  if (entering) {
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
    openFault,
    openBreakdown,
    slicerTitle,
    caseTitle,
    shortTitle,
    casePlace,
    isOk,
    single,
    memory,
    size,
  };
  const renderers = { overview: renderOverview, leaderboard: renderLeaderboard, faults: renderFaults, compare: renderCompare };
  const page = renderers[state.view](ctx);
  view.replaceChildren(page.node);
  page.mounted();
  for (const node of view.querySelectorAll("[data-scroll]")) {
    const saved = scrolls.get(node.dataset.scroll);
    if (saved) [node.scrollLeft, node.scrollTop] = saved;
  }
  lastView = state.view;
  if (focused) document.querySelector(`[data-key="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
}

function index(bundle) {
  const known = Object.keys(SHORT_TITLES);
  const order = ({ id }) => (known.includes(id) ? known.indexOf(id) : known.length);
  data = {
    ...bundle,
    slicers: (bundle.slicers || []).map((slicer) => ({ ...slicer, display_name: slicer.display_name || slicer.name })),
    cases: [...(bundle.cases || [])].sort((a, b) => order(a) - order(b)),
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
  document.getElementById("meta").textContent = [
    machines.length === 1 ? machines[0].replace(/ \d+-Core Processor$/, "") : null,
    data.sample ? "Sample data" : null,
    data.suite,
    data.generated_at?.slice(0, 10),
  ]
    .filter(Boolean)
    .join(" · ");
  const viewer = document.getElementById("viewer");
  viewer.addEventListener("click", (event) => {
    if (event.target === viewer) viewer.close();
  });
  document.getElementById("viewer-close").addEventListener("click", () => viewer.close());
  const load = () => {
    state = readHash();
    if (location.hash.slice(1).split("?")[0] in ALIASES) writeHash();
    render();
  };
  window.addEventListener("popstate", () => {
    viewer.close();
    load();
  });
  window.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && state.view === "overview" && state.chosen) set({ chosen: "" });
  });
  load();
}

start().catch((error) => {
  document.getElementById("view").replaceChildren(el("div", { class: "empty" }, error.message));
});
