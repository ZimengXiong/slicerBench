import { drawPairs, el, faultLinks, fmt, geomean, hue, logo, mean, mountPlots, plot, present, segments } from "./charts.js?v=5";

const HOST = { wasm: "linux-x64" };

const pairKey = (run) => [HOST[run.platform] || run.platform, run.case, run.support_mode, run.profile].join("|");

function pairRuns(ctx, a, b) {
  const runs = ctx.runsFor({ anyKind: true });
  const right = new Map();
  for (const run of runs) if (run.slicer === b) right.set(pairKey(run), run);
  return runs
    .filter((run) => run.slicer === a && right.has(pairKey(run)))
    .sort((one, two) => ctx.casePlace(one) - ctx.casePlace(two))
    .map((run) => [run, right.get(pairKey(run))]);
}

function onlyIn(ctx, run, other) {
  const known = new Set(ctx.runFaults(other).map((fault) => fault.fault_class));
  const open = (fault) =>
    ctx.set(
      {
        view: "faults",
        platform: "all",
        kind: "all",
        case: run.case,
        support: run.support_mode,
        slicer: run.slicer,
        category: "all",
        cls: fault.fault_class,
        severity: "all",
        fault: fault.id,
      },
      true,
    );
  return faultLinks(ctx.runFaults(run).filter((fault) => !known.has(fault.fault_class)), open);
}

const ratioText = (value) => (present(value) ? `${fmt.number(value, value < 2 ? 2 : value < 100 ? 1 : 0)}x` : "–");

function verdict(left, right, higher) {
  if (!present(left) || !present(right) || left === right) return "";
  return left > right === Boolean(higher) ? "good" : "bad";
}

function difference(left, right, { higher, points, digits = 0, neutral, percent }) {
  if (!present(left) || !present(right)) return el("span", { class: "muted" }, "–");
  const tone = neutral ? "muted" : verdict(left, right, higher) || "muted";
  let text = ratioText(right ? left / right : null);
  if (points) text = fmt.signed(left - right, digits);
  if (percent) text = `${fmt.signed(right ? ((left - right) / right) * 100 : null)}%`;
  return el("span", { class: tone }, text);
}

const CHARTS = {
  "1t": { label: "Speed (1T)", read: (ctx, run) => ctx.single(run), show: fmt.time, mode: "log" },
  mt: { label: "Speed (MT)", read: (ctx, run) => run.wall_mt_ms, show: fmt.time, mode: "log" },
  memory: { label: "Peak RAM", read: (ctx, run) => ctx.memory(run), show: fmt.megabytes, mode: "log" },
  score: { label: "Correctness", read: (ctx, run) => run.oracle_score, show: (value) => fmt.number(value), mode: "score", higher: true },
};

export function renderCompare(ctx) {
  const { state, data } = ctx;
  const names = data.slicers.map((slicer) => slicer.name);
  const a = names.includes(state.a) ? state.a : names.includes("makoslicer") ? "makoslicer" : names[0];
  const preferred = [state.b, "orcaslicer", ...names].filter((name) => names.includes(name));
  const b = names.includes(state.b) ? state.b : preferred.find((name) => name !== a) || a;
  const slicers = [a, b].map((name) => data.slicers.find((slicer) => slicer.name === name));
  const pairs = pairRuns(ctx, a, b);
  const done = pairs.filter(([left, right]) => ctx.isOk(left) && ctx.isOk(right));

  const count = (index, level) => (done.length ? ctx.countFaults(done.map((pair) => pair[index]), level) : null);
  const average = (read, combine) => {
    const values = done.map((pair) => pair.map(read));
    const both = values.filter((pair) => pair.every(present));
    const used = both.length ? both : values;
    return { left: combine(used.map(([value]) => value)), right: combine(used.map(([, value]) => value)) };
  };
  const threads = (run) => run.wall_mt_ms;
  const measures = [
    {
      label: "Correctness",
      ...average((run) => run.oracle_score, mean),
      show: (value) => fmt.number(value, 1),
      higher: true,
      points: true,
      digits: 1,
    },
    { label: "1T geomean (ms)", ...average(ctx.single, geomean), show: fmt.ms },
    { label: "MT geomean (ms)", ...average(threads, geomean), show: fmt.ms },
    { label: "Peak RAM geomean (MB)", ...average(ctx.memory, geomean), show: fmt.number },
    { label: "Size (MB)", ...average(ctx.size, geomean), show: fmt.size },
    { label: "Major faults", left: count(0, "major"), right: count(1, "major"), show: fmt.number, points: true },
    { label: "Minor faults", left: count(0, "minor"), right: count(1, "minor"), show: fmt.number, points: true },
  ];

  const printing = state.group === "print";
  const hasThreads = pairs.some((pair) => pair.every((run) => present(threads(run))));
  const groups = printing
    ? [
        { label: "Filament (g)", read: (run) => run.filament_g, show: (value) => fmt.number(value, 1), neutral: true, percent: true },
        { label: "Print time", read: (run) => run.planner_print_time_s, show: fmt.duration, neutral: true, percent: true },
      ]
    : [
        { label: "1T (ms)", read: ctx.single, show: fmt.ms },
        ...(hasThreads ? [{ label: "MT (ms)", read: threads, show: fmt.ms }] : []),
        { label: "Peak RAM (MB)", read: ctx.memory, show: fmt.number },
      ];
  groups.push({
    label: "Score",
    read: (run) => run.oracle_score,
    show: (value) => fmt.number(value, 1),
    higher: true,
    points: true,
    digits: 1,
  });

  const picker = (index) => {
    const slicer = slicers[index];
    const key = index ? "b" : "a";
    return el(
      "label",
      { class: "picker" },
      logo(slicer, 28),
      el(
        "select",
        {
          "aria-label": `Slicer ${key.toUpperCase()}`,
          "data-key": `compare-${key}`,
          onchange: (event) => ctx.set({ a, b, [key]: event.target.value }),
        },
        data.slicers.map((item) => el("option", { value: item.name, selected: item.name === slicer.name }, item.display_name)),
      ),
      el("span", { class: "muted" }, slicer.version || ""),
    );
  };
  const mark = (index) => el("span", { class: "who" }, logo(slicers[index], 16), el("span", null, slicers[index].display_name));
  const small = (index) =>
    el("th", { scope: "col", class: "num", "aria-label": slicers[index].display_name }, logo(slicers[index], 16));
  const value = (text, leads) => (leads ? el("b", null, text) : text);

  const summary = el(
    "table",
    { class: "summary" },
    el(
      "thead",
      null,
      el(
        "tr",
        null,
        el("th", { scope: "col" }, `${done.length} models`),
        small(0),
        small(1),
        el("th", { scope: "col", class: "num" }, "Difference"),
      ),
    ),
    el(
      "tbody",
      null,
      measures.map((measure) => {
        const tone = verdict(measure.left, measure.right, measure.higher);
        return el(
          "tr",
          null,
          el("td", null, measure.label),
          el("td", { class: "num" }, value(measure.show(measure.left), tone === "good")),
          el("td", { class: "num" }, value(measure.show(measure.right), tone === "bad")),
          el("td", { class: "num" }, difference(measure.left, measure.right, measure)),
        );
      }),
    ),
  );

  const metric = CHARTS[state.pair] && (state.pair !== "mt" || hasThreads) ? state.pair : "1t";
  const chart = CHARTS[metric];
  const colors = [a, b].map(hue);
  const paired = {
    ...chart,
    colors,
    names: slicers.map((slicer) => slicer.display_name),
    rows: pairs.map((pair) => ({
      title: ctx.caseTitle(pair[0].case),
      short: ctx.shortTitle(pair[0].case),
      values: pair.map((run) => (ctx.isOk(run) ? chart.read(ctx, run) : null)),
      states: pair.map((run) => (ctx.isOk(run) ? "–" : fmt.words(run.status))),
    })),
  };
  const visual = el(
    "section",
    null,
    el(
      "div",
      { class: "tools" },
      segments(
        "Metric",
        Object.entries(CHARTS).map(([id, { label }]) => [id, label, { disabled: id === "mt" && !hasThreads }]),
        metric,
        (pair) => ctx.set({ pair }),
        "pair",
      ),
      el(
        "div",
        { class: "legend" },
        slicers.map((slicer, index) =>
          el("span", null, el("span", { class: "key", style: `background:${colors[index]}` }), slicer.display_name),
        ),
      ),
    ),
    pairs.length ? plot((host) => drawPairs(host, paired), pairs.length * 38 + 26) : el("div", { class: "empty" }, "No matching runs"),
  );

  const body = pairs.map(([left, right]) =>
    el(
      "tr",
      null,
      el(
        "td",
        null,
        ctx.caseTitle(left.case),
        left.platform === right.platform ? null : el("small", null, `${left.platform} / ${right.platform}`),
      ),
      groups.map((group, index) => {
        const values = [left, right].map(group.read);
        const tone = group.neutral ? "" : verdict(...values, group.higher);
        const failed = (run) => (!index && !ctx.isOk(run) ? el("span", { class: "bad" }, fmt.words(run.status)) : null);
        return [
          el("td", { class: "num start" }, failed(left) || value(group.show(values[0]), tone === "good")),
          el("td", { class: "num" }, failed(right) || value(group.show(values[1]), tone === "bad")),
          el("td", { class: "num" }, difference(...values, group)),
        ];
      }),
      el("td", { class: "start only" }, onlyIn(ctx, left, right)),
      el("td", { class: "only" }, onlyIn(ctx, right, left)),
    ),
  );
  const node = el(
    "div",
    { class: "compare" },
    el(
      "div",
      { class: "pickers" },
      picker(0),
      el("button", { type: "button", "data-key": "compare-swap", onclick: () => ctx.set({ a: b, b: a }) }, "Swap"),
      picker(1),
    ),
    el("div", { class: "showdown" }, visual, summary),
    el(
      "div",
      { class: "controls" },
      segments("Show", [["slicing", "Slicing"], ["print", "Print"]], printing ? "print" : "slicing", (group) => ctx.set({ group }), "group"),
    ),
    pairs.length
      ? el(
          "div",
          { class: "scroll", "data-scroll": "compare" },
          el(
            "table",
            { class: "models" },
            el(
              "thead",
              null,
              el(
                "tr",
                { class: "group" },
                el("th", null),
                groups.map((group) => el("th", { scope: "colgroup", colspan: 3, class: "num" }, group.label)),
                el("th", { scope: "colgroup", colspan: 2, class: "start" }, "Unique faults"),
              ),
              el(
                "tr",
                null,
                el("th", { scope: "col" }, "Model"),
                groups.map((group) => [small(0), small(1), el("th", { scope: "col", class: "num" }, group.points || group.percent ? "Δ" : "Ratio")]).flat(),
                el("th", { scope: "col", class: "start" }, mark(0)),
                el("th", { scope: "col" }, mark(1)),
              ),
            ),
            el("tbody", null, body),
          ),
        )
      : null,
  );
  return { node, mounted: mountPlots };
}
