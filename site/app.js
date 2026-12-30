import { dropdown, el, fmt, geomean, mean, median, present, renderCharts, segments, stopCharts } from "./charts.js";
import { renderCompare } from "./compare.js";
import { renderFaults, stopFaults } from "./faults.js";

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
const LANGUAGES = { cpp: "C++", rust: "Rust", swift: "Swift", js: "JS", asm: "ASM", go: "Go", zig: "Zig", c: "C", blood: "Blood", wasm: "WASM" };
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
};

let data = null;
let state = { ...DEFAULTS };
let slicers = new Map();
let caseTitles = new Map();
let caseOrder = new Map();
let faultsById = new Map();
let faultPlatforms = new Map();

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

const gradeClass = (grade) => ({ A: "good", D: "bad", F: "bad" })[grade?.[0]] || null;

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

const kindLabel = (slicer) =>
  `${slicer.kind === "wasm" ? "WASM" : "Native"} / ${LANGUAGES[slicer.language] || slicer.language || "–"}`;

const scoreText = (score, grade) =>
  present(score) ? [fmt.number(score, 1), " ", el("span", { class: gradeClass(grade) }, grade || "")] : "–";

const COLUMNS = [
  { id: "name", label: "Slicer", value: (row) => row.slicer.display_name.toLowerCase() },
  { id: "kind", label: "Kind / Lang", value: (row) => kindLabel(row.slicer), cell: (row) => kindLabel(row.slicer) },
  { id: "version", label: "Version", value: (row) => row.slicer.version, cell: (row) => row.slicer.version || "–" },
  { id: "score", label: "Correctness", value: (row) => row.score, best: "desc", cell: (row) => scoreText(row.score, row.grade) },
  { id: "major", label: "Major faults", value: (row) => row.major, best: "asc" },
  { id: "single", label: "1T (ms)", value: (row) => row.single, best: "asc", cell: (row) => fmt.ms(row.single) },
  { id: "ratio", label: "vs fastest", value: (row) => row.ratio, best: "asc", cell: (row) => fmt.ratio(row.ratio) },
  { id: "parallel", label: "MT / preview (ms)", value: (row) => row.parallel, best: "asc", cell: (row) => fmt.ms(row.parallel) },
  { id: "memory", label: "Peak RAM (MB)", value: (row) => row.memory, best: "asc", cell: (row) => fmt.number(row.memory) },
  { id: "size", label: "Size (MB)", value: (row) => row.size, best: "asc", cell: (row) => fmt.size(row.size) },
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
  { id: "done", label: "Completed", value: (row) => row.done / row.runs.length, best: "desc", cell: (row) => `${row.done}/${row.runs.length}` },
  { id: "platform", label: "Timed on", value: (row) => row.platform, cell: (row) => row.platform },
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
  if (!count) return "0";
  return el(
    "button",
    {
      type: "button",
      class: `link${patch.severity === "major" ? " bad" : ""}`,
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
  const columns = [
    ["Model", (run) => caseTitle(run.case)],
    ["Support", (run) => run.support_mode],
    ["Platform", (run) => run.platform],
    ["Status", (run) => el("span", { class: isOk(run) ? null : "bad" }, isOk(run) ? "ok" : fmt.words(run.status))],
    ["Correctness", (run) => scoreText(run.oracle_score, run.oracle_grade), true],
    [
      "Major",
      (run) =>
        faultLink(isOk(run) ? run.major_faults : null, {
          slicer: run.slicer,
          case: run.case,
          support: run.support_mode,
          severity: "major",
        }),
      true,
    ],
    [
      "Minor",
      (run) =>
        faultLink(isOk(run) ? run.minor_faults : null, {
          slicer: run.slicer,
          case: run.case,
          support: run.support_mode,
          severity: "minor",
        }),
      true,
    ],
    ["1T (ms)", (run) => fmt.ms(single(run)), true],
    ...(wasm
      ? [
          ["Init (ms)", (run) => fmt.ms(run.wasm_init_ms), true],
          ["Preview (ms)", (run) => fmt.ms(run.time_to_preview_ms), true],
        ]
      : [
          ["MT (ms)", (run) => fmt.ms(run.wall_mt_ms), true],
          ["Cold (ms)", (run) => fmt.ms(run.cold_wall_ms), true],
        ]),
    ["Peak RAM (MB)", (run) => fmt.number(memory(run)), true],
    ["Filament (g)", (run) => fmt.number(run.filament_g, 2), true],
    ["Δ%", (run) => fmt.signed(run.filament_delta_pct), true],
    ["Print time", (run) => fmt.duration(run.planner_print_time_s), true],
    ["Δ%", (run) => fmt.signed(run.print_time_delta_pct), true],
    ["G-code lines", (run) => fmt.number(run.gcode_lines), true],
    [
      "Failed checks",
      (run) =>
        Object.entries(run.category_scores || {})
          .filter(([, result]) => result && result.passed === false)
          .map(([name]) => fmt.words(name))
          .join(", ") || "–",
    ],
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

function renderLeaderboard(ctx) {
  const rows = sortRows(ctx.rows);
  const sortBy = (column) => {
    const first = column.best || "asc";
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
              class: "link name",
              "data-key": `row:${name}`,
              "aria-expanded": String(open),
              onclick: (event) => {
                event.stopPropagation();
                toggle();
              },
            },
            row.slicer.display_name,
          ),
        );
      }
      if (column.id === "major") return el("td", { class: "num" }, faultLink(row.major, { slicer: name, severity: "major" }));
      return el("td", { class: column.best ? "num" : null }, column.cell(row));
    });
    const main = el("tr", { class: `row${open ? " open" : ""}`, onclick: toggle }, cells);
    return open ? [main, el("tr", { class: "detail" }, el("td", { colspan: COLUMNS.length }, breakdown(row)))] : [main];
  });
  const hardware = Object.entries(data.hardware || {});
  const node = el(
    "div",
    null,
    rows.length
      ? el(
          "div",
          { class: "scroll", "data-scroll": "board" },
          el("table", { class: "board" }, el("thead", null, el("tr", null, head)), el("tbody", null, body)),
        )
      : el("div", { class: "empty" }, "No results"),
    hardware.length
      ? el(
          "table",
          { class: "hardware" },
          el("thead", null, el("tr", null, el("th", { scope: "col" }, "Platform"), el("th", { scope: "col" }, "Hardware"))),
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
  const labels = (values) => [["all", "All"], ...values.map((value) => [value, value])];
  const kind = segments(
    "Kind",
    [["all", "All"], ["native", "Native"], ["wasm", "WASM"]],
    state.view === "compare" ? "all" : state.kind,
    (value) => set({ kind: value }),
    "kind",
  );
  if (state.view === "compare") kind.style.visibility = "hidden";
  document.getElementById("filters").replaceChildren(
    segments("Platform", labels(PLATFORMS), state.platform, (value) => set({ platform: value }), "platform"),
    segments("Support", labels(["off", "normal", "tree"]), state.support, (value) => set({ support: value }), "support"),
    dropdown("Model", [["all", "All models"], ...caseTitles], state.case, (value) => set({ case: value }), "case"),
    kind,
  );
}

function render() {
  const view = document.getElementById("view");
  const focused = document.activeElement?.dataset?.key;
  const scrolls = new Map(
    [...view.querySelectorAll("[data-scroll]")].map((node) => [node.dataset.scroll, [node.scrollLeft, node.scrollTop]]),
  );
  stopCharts();
  stopFaults();
  renderChrome();
  const ctx = {
    data,
    state,
    set,
    rows: summarize(),
    runsFor,
    visibleFaults,
    runFaults,
    countFaults,
    slicerTitle,
    caseTitle,
    isOk,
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
  document.getElementById("meta").replaceChildren(
    ...[
      data.sample ? el("span", { class: "sample" }, "Sample data") : null,
      data.suite ? el("span", null, `${data.suite} suite`) : null,
      data.generated_at ? el("span", null, data.generated_at.slice(0, 10)) : null,
    ].filter(Boolean),
  );
  const viewer = document.getElementById("viewer");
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
