import { dropdown, el, fmt, geomean, mean, present } from "./charts.js";

const HOST = { wasm: "linux-x64" };

const pairKey = (run) => [HOST[run.platform] || run.platform, run.case, run.support_mode, run.profile].join("|");

const divide = (a, b) => (present(a) && present(b) && b > 0 ? a / b : null);
const subtract = (a, b) => (present(a) && present(b) ? a - b : null);

function pairRuns(ctx, a, b) {
  const runs = ctx.runsFor({ anyKind: true });
  const right = new Map();
  for (const run of runs) if (run.slicer === b) right.set(pairKey(run), run);
  return runs.filter((run) => run.slicer === a && right.has(pairKey(run))).map((run) => [run, right.get(pairKey(run))]);
}

function onlyIn(ctx, run, other) {
  const known = new Set(ctx.runFaults(other).map((fault) => fault.fault_class));
  const groups = new Map();
  for (const fault of ctx.runFaults(run)) {
    if (known.has(fault.fault_class)) continue;
    groups.set(fault.fault_class, [...(groups.get(fault.fault_class) || []), fault]);
  }
  return el(
    "td",
    { class: "start only" },
    groups.size
      ? [...groups.values()].map((faults) =>
          el(
            "button",
            {
              type: "button",
              class: "link",
              onclick: () =>
                ctx.set(
                  {
                    view: "faults",
                    platform: "all",
                    kind: "all",
                    case: run.case,
                    support: run.support_mode,
                    slicer: run.slicer,
                    category: "all",
                    cls: faults[0].fault_class,
                    severity: "all",
                    fault: faults[0].id,
                  },
                  true,
                ),
            },
            `${fmt.words(faults[0].fault_class)}${faults.length > 1 ? ` (${faults.length})` : ""}`,
          ),
        )
      : "–",
  );
}

export function renderCompare(ctx) {
  const { state, data } = ctx;
  const names = data.slicers.map((slicer) => slicer.name);
  const a = names.includes(state.a) ? state.a : names.includes("makoslicer") ? "makoslicer" : names[0];
  const preferred = [state.b, "orcaslicer", ...names].filter((name) => names.includes(name));
  const b = names.includes(state.b) ? state.b : preferred.find((name) => name !== a) || a;
  const options = data.slicers.map((slicer) => [slicer.name, slicer.display_name]);
  const pairs = pairRuns(ctx, a, b);
  const done = pairs.filter(([left, right]) => ctx.isOk(left) && ctx.isOk(right));

  const measures = [
    { label: "Correctness", read: (run) => run.oracle_score, how: "mean", show: (value) => fmt.number(value, 1), higher: true },
    { label: "1T geomean (ms)", read: ctx.single, how: "ratio", show: fmt.ms },
    { label: "MT geomean (ms)", read: (run) => run.wall_mt_ms, how: "ratio", show: fmt.ms },
    { label: "Peak RAM geomean (MB)", read: ctx.memory, how: "ratio", show: fmt.number },
    { label: "Size (MB)", read: ctx.size, how: "ratio", show: fmt.size },
    { label: "Major faults", count: "major" },
    { label: "Minor faults", count: "minor" },
  ].map((measure) => {
    if (measure.count) {
      const left = done.length ? ctx.countFaults(done.map(([run]) => run), measure.count) : null;
      const right = done.length ? ctx.countFaults(done.map(([, run]) => run), measure.count) : null;
      return { ...measure, left: fmt.number(left), right: fmt.number(right), delta: fmt.signed(subtract(left, right), 0) };
    }
    const both = done.map((pair) => pair.map(measure.read)).filter(([left, right]) => present(left) && present(right));
    const average = measure.how === "mean" ? mean : geomean;
    const left = average(both.map(([value]) => value));
    const right = average(both.map(([, value]) => value));
    return {
      ...measure,
      left: measure.show(left),
      right: measure.show(right),
      delta: measure.how === "mean" ? fmt.signed(subtract(left, right)) : fmt.ratio(divide(left, right)),
    };
  });

  const titleA = ctx.slicerTitle(a);
  const titleB = ctx.slicerTitle(b);
  const summaryRow = (title, field, strong) =>
    el(
      "tr",
      null,
      el("th", { scope: "row", class: strong ? "name" : null }, title),
      measures.map((measure) => el("td", { class: strong ? "num name" : "num" }, measure[field])),
    );

  const cells = (left, right, show, ratio, higher) => {
    const worse = (value, other) => present(value) && present(other) && (higher ? value < other : value > other);
    return [
      el("td", { class: `num start${worse(left, right) ? " worse" : ""}` }, show(left)),
      el("td", { class: `num${worse(right, left) ? " worse" : ""}` }, show(right)),
      ratio ? el("td", { class: "num" }, fmt.ratio(divide(left, right))) : null,
    ];
  };
  const neutral = (left, right, show) => [
    el("td", { class: "num start" }, show(left)),
    el("td", { class: "num" }, show(right)),
  ];
  const score = (run) => (ctx.isOk(run) ? run.oracle_score : null);
  const body = pairs.map(([left, right]) =>
    el(
      "tr",
      null,
      el("td", null, ctx.caseTitle(left.case)),
      el("td", null, left.support_mode),
      el("td", null, left.platform === right.platform ? left.platform : `${left.platform} / ${right.platform}`),
      cells(ctx.single(left), ctx.single(right), fmt.ms, true),
      cells(left.wall_mt_ms, right.wall_mt_ms, fmt.ms, true),
      cells(ctx.memory(left), ctx.memory(right), fmt.number, true),
      neutral(left.filament_g, right.filament_g, (value) => fmt.number(value, 1)),
      neutral(left.planner_print_time_s, right.planner_print_time_s, fmt.duration),
      ctx.isOk(left) && ctx.isOk(right)
        ? cells(score(left), score(right), (value) => fmt.number(value, 1), false, true)
        : [left, right].map((run, index) =>
            el(
              "td",
              { class: `num${index ? "" : " start"}${ctx.isOk(run) ? "" : " bad"}` },
              ctx.isOk(run) ? fmt.number(run.oracle_score, 1) : fmt.words(run.status),
            ),
          ),
      onlyIn(ctx, left, right),
      onlyIn(ctx, right, left),
    ),
  );
  const group = (label, span) => el("th", { class: "num start", colspan: span, scope: "colgroup" }, label);
  const sub = (label, start) => el("th", { class: `num${start ? " start" : ""}`, scope: "col" }, label);

  const node = el(
    "div",
    { class: "compare" },
    el(
      "div",
      { class: "controls" },
      dropdown("Slicer A", options, a, (value) => ctx.set({ a: value, b }), "compare-a"),
      dropdown("Slicer B", options, b, (value) => ctx.set({ a, b: value }), "compare-b"),
    ),
    el(
      "section",
      { class: "scroll" },
      el(
        "table",
        null,
        el(
          "thead",
          null,
          el("tr", null, el("th", null), measures.map((measure) => el("th", { class: "num", scope: "col" }, measure.label))),
        ),
        el("tbody", null, summaryRow(titleA, "left"), summaryRow(titleB, "right"), summaryRow("A vs B", "delta", true)),
      ),
    ),
    el(
      "section",
      { class: "scroll", "data-scroll": "compare" },
      pairs.length
        ? el(
            "table",
            null,
            el(
              "thead",
              null,
              el(
                "tr",
                { class: "group" },
                el("th", { colspan: 3 }),
                group("1T (ms)", 3),
                group("MT (ms)", 3),
                group("Peak RAM (MB)", 3),
                group("Filament (g)", 2),
                group("Print time", 2),
                group("Correctness", 2),
                el("th", { class: "start", colspan: 2, scope: "colgroup" }, "Unique faults"),
              ),
              el(
                "tr",
                null,
                ["Model", "Support", "Platform"].map((label) => el("th", { scope: "col" }, label)),
                [3, 3, 3, 2, 2, 2].flatMap((span) => [sub("A", true), sub("B"), span === 3 ? sub("A / B") : null]),
                el("th", { class: "start", scope: "col" }, "A"),
                el("th", { class: "start", scope: "col" }, "B"),
              ),
            ),
            el("tbody", null, body),
          )
        : el("div", { class: "empty" }, "No matching runs"),
    ),
  );
  return { node, mounted: () => {} };
}
