---
name: php-graph-create
description: Create a NEW interactive trend graph under docs/graphs/ — a time series (one point per date) of some metric, rendered as an interactive chart. Use when asked to "create a graph", "add a graph", or "chart <metric> over time". Accepts an optional graph name/description argument with the slash command. Creates new graphs; for an existing graph it can only refresh its data (no label/marker/config edits — those are a separate skill).
user-invocable: true
model: sonnet
---

## Scope
This skill **creates new graphs**, and for an **existing** graph it may **only refresh its data**
(re-run the refresh script, which regenerates the embedded data). It must **not** edit labels,
markers/annotations, titles, series, colors, or any other config — those edits are handled by a separate
skill. If the request targets an existing graph, see "Handle an existing graph".

## Context
`docs/graphs/` holds small, self-contained interactive trend charts. A graph is a **time series**: a list
of points `{ "date": "YYYY-MM-DD", <metric fields...> }` plotted over time. **The data can come from
anywhere** — it does not have to be the git history of a single file. That's just the most common
producer; a graph may equally derive its points from running a command over many commits, aggregating
logs, calling a tool, or any other logic.

Design (flat layout, shared `lib/`):
- `lib/graph.js` — generic `renderTrend({ title, xTitle, yTitle, series, annotations, footer })`:
  Chart.js line chart, dynamic series toggles, vertical dashed **event markers**. Reads the embedded
  `<script id="graph-data">` JSON block. Each `series[].key` reads that field from every point.
- `lib/graph.css` — shared styles.
- `lib/refresh-lib.sh` — data helpers:
  - `points_json <source-label>` — wrap point objects (one compact JSON object per line on stdin) into
    the full `{ generated_at, source, points: [...] }` document. **Use this for any custom data source.**
  - `git_history_points <tracked-file> <metric-fn> <from-commit>` — producer for the common case: one
    metric per commit of a single tracked file, restricted to `<from>^..HEAD` when given.
  - `log_range <from-commit>` — `"<from>^..HEAD"` or empty; use **unquoted** in a `git log` so an empty
    value adds no argument.
  - `incremental_refresh <data.json> <source-label> <producer-fn>` — the entry point (see below).
  - `embed_json <data.json> <index.html>` — rewrite the embedded data block in the HTML.
- `lib/templates/` — generic `graph.html.template` + `refresh.sh.template` (`{{NAME}}`/`{{NAME_FN}}`
  placeholders). **New graphs are scaffolded from these templates, never by copying an existing graph.**
- `lib/new-graph.sh <name>` — fills the templates into `<name>.html` + `refresh-<name>.sh`.

Per graph there are **three files**, only **two hand-written**:
- `<name>.html` — config + embedded data (the `renderTrend({...})` call).
- `refresh-<name>.sh` — produces the data + embeds it.
- `<name>-data.json` — **generated** by the refresh script (do not hand-edit).

The page is **self-sufficient**: data is embedded, `lib/*.js|css` load via `<script src>`/`<link>`
(work under `file://`), so it opens by double-clicking. Only Chart.js comes from a CDN (needs internet).
Do **not** commit — repo policy; leave changes in the working tree.

## Key facts
- A point needs a `date` ("YYYY-MM-DD") and one field per metric. `series[].key` in the HTML must match
  those field names. A `commit` field is required for incremental refresh; `subject` shows in tooltips
  (both set automatically by `git_history_points`).
- **Incremental refresh (mandatory):** a refresh must **never recompute old points**. It keeps every
  existing point except the **last** and recomputes only from the last point's commit forward (the last
  point may have been captured early on its day, before later commits landed). This is handled for you by
  `incremental_refresh`, which calls your `emit_points <from-commit>` producer: when `<from-commit>` is
  non-empty, emit points **only** for commits in `"<from>^..HEAD"` (via `log_range`); when empty, emit the
  full history. Especially important for slow producers (e.g. running a tool per commit).
- The refresh script is **idempotent** — re-running replaces only the embedded data block, and an
  up-to-date graph recomputes just its last point.

## 1. Get the graph name (and any description)
The slash command may pass a graph **name and/or description**, e.g.
`/graph-create deptrac-baseline` or `/graph-create number of deptrac violations over time`.
- Treat a kebab-case single token as the **name**; free text as a **description**.
- If no name was given, ask the user for one (kebab-case) — see step 3.

## 2. Handle an existing graph (collision check)
List the current graphs (ignore `lib/`):
```sh
ls docs/graphs/*.html 2>/dev/null
grep -h -o '<title>[^<]*</title>' docs/graphs/*.html   # purposes, for description matches
```
If the requested **name** matches an existing `docs/graphs/<name>.html`, **or** the **description**
clearly matches an existing graph's purpose, **do not create a new graph**. Use `ask_user` to ask whether
they want to **update that existing graph's data** (re-run its refresh script):
- **Yes, refresh data** → run `./docs/graphs/refresh-<name>.sh`, then verify (step 7). Do **not** touch
  labels/markers/titles/series/config — that's a separate skill. Then stop.
- **No, it's a different graph** → pick a new, non-colliding name and continue.

Make clear you will **not** edit labels/markers/config here; only create a graph or refresh data.

## 3. Decide what the graph represents
You have a **name**. If the name makes the subject obvious (e.g. `phpstan-baseline` → PHPStan baseline
size over time) and a description was given, proceed. Otherwise use `ask_user` to clarify **what the
graph should represent** and how to get the data:
- **What is plotted** — the metric(s) and axis labels (e.g. "number of skipped deptrac violations",
  y-axis "Violations").
- **Where the data comes from** — e.g. "the git history of `deptrac-baseline.yaml`", or "run `<command>`
  at each commit", or "from `<some source>`". This determines how the refresh script produces points —
  it is **not** assumed to be a single file.
Inspect the source so the metric is correct, e.g.:
```sh
head -40 <some-file>                 # if it derives from a file's content
git --no-pager log --oneline | head  # if it derives from commit history
```

## 4. Scaffold from the templates
Do **not** copy an existing graph:
```sh
./docs/graphs/lib/new-graph.sh <name>
```
Creates `docs/graphs/<name>.html` and `docs/graphs/refresh-<name>.sh` (placeholders filled, refresh
script executable). It refuses to overwrite existing files.

## 5. Edit `refresh-<name>.sh` — produce the points
Define an `emit_points <from-commit>` producer and hand it to `incremental_refresh` (never write the data
file directly — that would recompute old points). The producer emits one compact point object per line,
restricting to `"<from>^..HEAD"` (via `log_range`) when `<from-commit>` is non-empty, else the full history.
- **Common case (metric per commit of one file):** keep the scaffolded `<name_fn>_metrics` callback
  (`<name_fn>` = name with hyphens → underscores; reads file content on stdin, prints JSON fields) and:
  ```sh
  emit_points() { git_history_points "<tracked-file>" <name_fn>_metrics "$1"; }
  incremental_refresh "$here/<name>-data.json" "what this data is" emit_points
  ```
- **Any other source:** write the producer yourself, honouring the incremental range:
  ```sh
  emit_points() {
    local range; range="$(log_range "$1")"            # "" for a full build
    git -C "$repo_root" log --reverse $range --format='%H|%ci|%s' -- <path> \
    | while IFS='|' read -r hash date subject; do
        value="$(... compute for this commit ...)"
        printf '{"date": "%s", "commit": "%s", "subject": "%s", "value": %s}\n' \
          "${date%% *}" "${hash:0:9}" "$(json_escape "$subject")" "${value:-0}"
      done
  }
  incremental_refresh "$here/<name>-data.json" "what this data is" emit_points
  ```
  For a sampled series (e.g. monthly/daily), apply the `$range` to the `git log` and pick one commit per
  period with `awk`. For an expensive per-commit metric, keep every `commit` field so incremental works.
Each metric field name must match a `series[].key` in `<name>.html`, and every point must include `commit`.

## 6. Edit `<name>.html`
Set `<title>` and the `renderTrend` config (titles, `series`, optional initial `annotations`). Keep the
`lib/` includes and the `<script id="graph-data">…</script><!--/graph-data-->` block untouched. Each
`series[].key` must match a field your points carry:
```js
renderTrend({
  title: "Deptrac baseline size over time",
  xTitle: "Date", yTitle: "Violations",
  footer: 'Refresh with <code>docs/graphs/refresh-<name>.sh</code>',
  series: [{ key: "value", label: "Violations", color: "#d1242f" }],
  annotations: []
});
```

## 7. Generate + verify
```sh
./docs/graphs/refresh-<name>.sh
node -e 'const h=require("fs").readFileSync("docs/graphs/<name>.html","utf8");
const m=h.match(/id="graph-data"[^>]*>([\s\S]*?)<\/script>/);
console.log("points:", JSON.parse(m[1]).points.length)'
```
Re-run the refresh once and confirm it's idempotent (still one `id="graph-data"` block, and the data is
unchanged except the last point). Open `docs/graphs/<name>.html` in a browser to view (data embedded;
Chart.js needs internet).

Optionally sanity-check the incremental logic: full build == incremental (`rm <name>-data.json` then
refresh gives the same points as a normal re-run), and a seeded sentinel on an **early** point survives a
re-run (keep the real one-object-per-line format — do not reformat the JSON) while the last point is
recomputed.

## 8. Suggest markers for the biggest changes (always do this)
After the data exists, **always** propose a few event markers for the most significant movements, so the
chart is self-explanatory. Do not label noise.
1. **Find the biggest jumps** between consecutive points (per metric):
   ```sh
   node -e 'const p=require("./docs/graphs/<name>-data.json").points;
   const k="<metric-key>";              // e.g. "loc", "cases", "total"
   let r=[]; for(let i=1;i<p.length;i++) r.push({date:p[i].date,commit:p[i].commit,
     d:p[i][k]-p[i-1][k], v:p[i][k], subject:p[i].subject});
   r.sort((a,b)=>Math.abs(b.d)-Math.abs(a.d));
   r.slice(0,8).forEach(x=>console.log(x.date,x.commit,(x.d>0?"+":"")+x.d,"->",x.v,"|",x.subject))'
   ```
2. **Explain each honestly, not from the commit subject alone.** Sampled/aggregated points accumulate
   many commits, so a single subject can mislead. Verify *what actually changed* in that window —
   inspect the diff, or diff the file/module lists between the two points:
   ```sh
   git --no-pager show --stat <commit>
   # e.g. modules added/removed between two sampled commits:
   comm -3 <(git ls-tree -r <prevCommit> --name-only -- src | sed -E 's#(src/[^/]+)/.*#\1#' | sort -u) \
           <(git ls-tree -r <commit>      --name-only -- src | sed -E 's#(src/[^/]+)/.*#\1#' | sort -u)
   ```
3. **Derive short captions** (≈2–3 words) from the real cause and present them to the user with their
   dates. Use `ask_user` to let them accept, tweak, or drop any before applying.
4. **Add the accepted markers** to the `annotations` array in `<name>.html`
   (`{ date, label, color }`, each a `YYYY-MM-DD` matching a data point; distinct colors; keep the array
   valid JS). Then re-verify (step 7's node check). Markers live in the HTML — no data refresh needed.
   (Later marker edits are the `graph-labels` skill.)

## Checklist
- [ ] Not a collision with an existing graph (or the user confirmed a new, distinct graph).
- [ ] The graph's subject/data source is understood (asked if the name wasn't obvious) — not assumed to
      be a single file.
- [ ] `series[].key` names match the fields in each produced point; every point has a `commit`.
- [ ] Refresh is **incremental** via `incremental_refresh` + `emit_points <from-commit>` (keeps old
      points, recomputes only from the last point forward); full build == incremental.
- [ ] Embedded JSON parses; point count looks right.
- [ ] Markers for the biggest changes were suggested (step 8) and the approved ones added.
- [ ] No commit (left in working tree).
