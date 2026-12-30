import { el, faultChip, fmt, geomean, groupFaults, mean, paint, present, printTile, segments, spool } from "./charts.js?v=2";

const HOST = { wasm: "linux-x64" };

const pairKey = (run) => [HOST[run.platform] || run.platform, run.case, run.support_mode, run.profile].join("|");

function pairRuns(ctx, a, b) {
  const runs = ctx.runsFor({ anyKind: true });
  const right = new Map();
  for (const run of runs) if (run.slicer === b) right.set(pairKey(run), run);
  return runs.filter((run) => run.slicer === a && right.has(pairKey(run))).map((run) => [run, right.get(pairKey(run))]);
}

function onlyIn(ctx, run, other) {
  const known = new Set(ctx.runFaults(other).map((fault) => fault.fault_class));
  const groups = groupFaults(ctx.runFaults(run).filter((fault) => !known.has(fault.fault_class)));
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
  return el("div", { class: "chips" }, groups.map((group) => faultChip(group, open)));
}

function winner(left, right, higher) {
  if (!present(left) || !present(right) || left === right) return "";
  return left > right === Boolean(higher) ? "a" : "b";
}

const factor = (left, right) => (Math.min(left, right) > 0 ? Math.max(left, right) / Math.min(left, right) : null);

const times = (value) => (present(value) ? `${fmt.number(value, value < 10 ? 2 : value < 100 ? 1 : 0)}x` : "–");

function split(share, names) {
  return el(
    "div",
    { class: "split", "aria-hidden": "true" },
    el("span", { class: "bead", style: `--w:${(share * 100).toFixed(2)}%;${paint(names[0])}` }),
    el("span", { class: "bead", style: `--w:${(100 - share * 100).toFixed(2)}%;${paint(names[1])}` }),
  );
}

function duel(measure, names, slicers) {
  const { left, right, show, higher, points } = measure;
  const side = winner(left, right, higher);
  const lead = side === "a" ? slicers[0] : side === "b" ? slicers[1] : null;
  let share = 0.5;
  if (present(left) && present(right) && left + right > 0) share = higher ? left / (left + right) : right / (left + right);
  const gap = points
    ? present(left) && present(right)
      ? `${left === right ? "" : higher ? "+" : "−"}${fmt.number(Math.abs(left - right), measure.digits || 0)}`
      : "–"
    : present(left) && present(right)
      ? times(factor(left, right))
      : "–";
  return el(
    "div",
    { class: "duel slab", style: lead ? paint(lead.name) : "--c:var(--edge)" },
    el("span", { class: "duel-label" }, measure.label),
    el("strong", null, lead ? spool(lead, 24) : null, gap),
    split(Math.min(0.97, Math.max(0.03, share)), names),
    el("div", { class: "duel-ends num" }, el("span", null, show(left)), el("span", null, show(right))),
  );
}

function tug(left, right, reach, names, { show, higher, plain, failed }) {
  const side = winner(left, right, higher);
  const ratio = present(left) && present(right) ? factor(left, right) : null;
  const width = ratio && reach ? (Math.log(ratio) / Math.log(reach)) * 100 : 0;
  const gap = plain && present(left) && present(right) ? `${fmt.signed(((left - right) / right) * 100)}%` : times(ratio);
  const value = (amount, note, role) =>
    el("span", { class: `tug-value${!plain && side && side !== role ? " worse" : ""}${note ? " bad" : ""}` }, note || show(amount));
  const pull = (role, name) =>
    el(
      "span",
      { class: `pull ${role}` },
      side === role ? el("span", { class: "bead", style: `--w:${Math.max(2, width).toFixed(2)}%;${paint(name)}` }) : null,
      side && side !== role ? el("span", { class: "tug-gap" }, gap) : null,
      !side && role === "b" && ratio ? el("span", { class: "tug-gap" }, "=") : null,
    );
  return el(
    "div",
    { class: "tug" },
    value(left, failed?.[0], "a"),
    pull("a", names[0]),
    pull("b", names[1]),
    value(right, failed?.[1], "b"),
  );
}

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
    const both = done.map((pair) => pair.map(read)).filter(([left, right]) => present(left) && present(right));
    return { left: combine(both.map(([value]) => value)), right: combine(both.map(([, value]) => value)) };
  };
  const threads = (run) => run.wall_mt_ms;
  const measures = [
    { label: "1T geomean (ms)", ...average(ctx.single, geomean), show: fmt.ms },
    { label: "MT geomean (ms)", ...average(threads, geomean), show: fmt.ms, optional: true },
    { label: "Peak RAM (MB)", ...average(ctx.memory, geomean), show: fmt.number },
    { label: "Size (MB)", ...average(ctx.size, geomean), show: fmt.size },
    {
      label: "Correctness",
      ...average((run) => run.oracle_score, mean),
      show: (value) => fmt.number(value, 1),
      higher: true,
      points: true,
      digits: 1,
    },
    { label: "Major faults", left: count(0, "major"), right: count(1, "major"), show: fmt.number, points: true },
    { label: "Minor faults", left: count(0, "minor"), right: count(1, "minor"), show: fmt.number, points: true },
  ].filter((measure) => !measure.optional || present(measure.left));

  const printing = state.group === "print";
  const hasThreads = pairs.some((pair) => pair.every((run) => present(threads(run))));
  const pulls = printing
    ? [
        { label: "Filament (g)", read: (run) => run.filament_g, show: (value) => fmt.number(value, 1), plain: true },
        { label: "Print time", read: (run) => run.planner_print_time_s, show: fmt.duration, plain: true },
      ]
    : [
        { label: "1T (ms)", read: ctx.single, show: fmt.ms },
        ...(hasThreads ? [{ label: "MT (ms)", read: threads, show: fmt.ms }] : []),
        { label: "Peak RAM (MB)", read: ctx.memory, show: fmt.number },
      ];
  for (const pull of pulls) {
    const ratios = pairs.map((pair) => pair.map(pull.read)).filter((pair) => pair.every(present)).map((pair) => factor(...pair));
    pull.reach = Math.max(1.05, ...ratios.filter(present));
  }

  const picker = (index) => {
    const slicer = slicers[index];
    const key = index ? "b" : "a";
    return el(
      "label",
      { class: `corner ${key} slab`, style: paint(slicer.name), "data-spool": slicer.name },
      spool(slicer, 72),
      el(
        "span",
        { class: "corner-text" },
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
      ),
    );
  };

  const scoreCell = (run) =>
    el(
      "span",
      { class: "score-pair" },
      printTile(ctx.runStatus(run)),
      el("span", { class: ctx.isOk(run) ? null : "bad" }, ctx.isOk(run) ? fmt.number(run.oracle_score, 1) : "–"),
    );
  const body = pairs.map(([left, right]) =>
    el(
      "tr",
      null,
      el("td", { class: "case" }, ctx.caseTitle(left.case), left.platform === right.platform ? null : el("small", null, `${left.platform} / ${right.platform}`)),
      pulls.map((pull, index) =>
        el(
          "td",
          null,
          tug(pull.read(left), pull.read(right), pull.reach, [a, b], {
            ...pull,
            failed: index ? null : [left, right].map((run) => (ctx.isOk(run) ? null : fmt.words(run.status))),
          }),
        ),
      ),
      el("td", { class: "scores" }, el("div", null, scoreCell(left), scoreCell(right))),
      el("td", { class: "only" }, onlyIn(ctx, left, right)),
      el("td", { class: "only" }, onlyIn(ctx, right, left)),
    ),
  );
  const mark = (index) => spool(slicers[index], 18);
  const node = el(
    "div",
    { class: "compare" },
    el(
      "div",
      { class: "ring" },
      picker(0),
      el(
        "button",
        { type: "button", class: "key swap", "aria-label": "Swap", "data-key": "compare-swap", onclick: () => ctx.set({ a: b, b: a }) },
        "⇄",
      ),
      picker(1),
    ),
    el("div", { class: "duels" }, measures.map((measure) => duel(measure, [a, b], slicers))),
    el(
      "div",
      { class: "controls" },
      segments("Show", [["slicing", "Slicing"], ["print", "Print"]], printing ? "print" : "slicing", (group) => ctx.set({ group }), "group"),
    ),
    pairs.length
      ? el(
          "section",
          { class: "slab board-slab" },
          el(
            "div",
            { class: "scroll", "data-scroll": "compare" },
            el(
              "table",
              { class: "bouts" },
              el(
                "thead",
                null,
                el(
                  "tr",
                  null,
                  el("th", { scope: "col" }, "Model"),
                  pulls.map((pull) => el("th", { scope: "col" }, el("span", { class: "tug-head" }, mark(0), pull.label, mark(1)))),
                  el("th", { scope: "col", class: "scores" }, "Correctness"),
                  el("th", { scope: "col" }, el("span", { class: "only-head" }, mark(0), "Unique faults")),
                  el("th", { scope: "col" }, el("span", { class: "only-head" }, mark(1), "Unique faults")),
                ),
              ),
              el("tbody", null, body),
            ),
          ),
        )
      : el("div", { class: "empty" }, "No matching runs"),
  );
  return { node, mounted: () => {} };
}
