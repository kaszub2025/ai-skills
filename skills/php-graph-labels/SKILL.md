---
name: php-graph-labels
description: Edit the event markers (labels) of an existing trend graph under docs/graphs/ — change a label's text, delete a label, or add a new label (with a code-aware suggested caption for a chosen date). Use when asked to "edit graph labels", "rename/remove a marker", "add a label to the graph", or "annotate the chart". Accepts an optional graph name argument with the slash command. This skill edits labels only; it does not create graphs or change the plotted metric/data.
user-invocable: true
model: sonnet
---

## Scope
This skill **only edits the markers/labels** (the `annotations` array) of an existing graph. It does
**not** create graphs, change the metric, series, titles, or regenerate data. Creating graphs (and
data-only refreshes) is the `graph-create` skill.

## Context
Each graph in `docs/graphs/` is `<name>.html` (config + embedded data) driven by `lib/graph.js`.
Markers are **hand-maintained** in the HTML inside the `renderTrend({ ... annotations: [ ... ] })` call.
Each marker is an object:
```js
{ date: "YYYY-MM-DD", label: "Short caption", color: "#8250df" }
```
and renders as a labelled vertical dashed line (caption drawn as a flag above the plot). Labels are read
from the HTML at render time — editing the array **is** the change; no data refresh is needed. Do **not**
commit — repo policy; leave changes in the working tree.

## 1. Pick the graph
The slash command may pass a graph **name**, e.g. `/graph-labels phpstan-baseline`.
- List existing graphs (ignore `lib/`): `ls docs/graphs/*.html 2>/dev/null` (name = filename without `.html`).
- If a name was passed and matches, use it. If it doesn't match, or none was passed, use `ask_user` to
  let the user choose from the listed graphs.

## 2. Show the current labels
List the markers with their dates and index:
```sh
grep -nE '\{ *date:' docs/graphs/<name>.html
```
Present them to the user as a numbered list of `date — label`.

## 3. Ask what to do
Use `ask_user`. Options:
- **Change a label's text**
- **Delete a label**
- **Add a label**
(Allow more than one edit; loop back to this step until the user is done.)

### 3a. Change label text
Ask which marker (by date/number) and the new text. Then edit that entry in `<name>.html`, replacing only
the `label:` string — keep its `date` and `color`.

### 3b. Delete a label
Ask which marker (by date/number). Remove that entire `{ date: ..., label: ..., color: ... }` entry from
the `annotations` array. Keep the array valid JS (fix any trailing/!last commas).

### 3c. Add a label
1. **Ask for the date** (`YYYY-MM-DD`).
2. **Find what happened on/around that date** to suggest a caption. Prefer the graph's own data points
   (commits that moved the metric), then inspect the commit:
   ```sh
   # commit(s) the graph recorded on that date (nearest if no exact match):
   node -e 'const d=require("./docs/graphs/<name>-data.json");
   const t=new Date("<date>").getTime();
   const near=d.points.map(p=>({...p,dt:Math.abs(new Date(p.date).getTime()-t)}))
     .sort((a,b)=>a.dt-b.dt).slice(0,3);
   near.forEach(p=>console.log(p.date, p.commit, p.subject))'

   # what that commit actually changed (use the top commit hash above):
   git --no-pager show --stat <commit>
   # config-driven jumps often explain a step; inspect the relevant config file too, e.g.:
   git --no-pager show <commit> -- phpstan.dist.neon
   ```
   You can also widen to all commits that day for the tracked file (read it from the refresh script:
   `grep -oE 'git_history_json "[^"]+"' docs/graphs/refresh-<name>.sh`):
   ```sh
   git --no-pager log --since="<date> 00:00" --until="<date> 23:59" \
     --format='%h %s' -- "<tracked-file>"
   ```
3. **Suggest a short caption** (≈2–3 words) derived from the real change (e.g. a config flag that was
   enabled, a feature that was merged). Use `ask_user` to let the user **accept the suggestion or type
   their own**.
4. **Pick a distinct color** not already used by the graph's markers. Palette:
   `#8250df` `#1a7f37` `#bf3989` `#9a6700` `#0969da` `#cf222e`.
5. **Insert** `{ date: "<date>", label: "<caption>", color: "<color>" }` into the `annotations` array,
   keeping it valid JS (commas between entries, no trailing comma after the last).

## 4. Verify
Confirm the HTML (and its embedded data) still parse and the markers are what you expect:
```sh
grep -nE '\{ *date:' docs/graphs/<name>.html
node -e 'const h=require("fs").readFileSync("docs/graphs/<name>.html","utf8");
const m=h.match(/annotations:\s*(\[[\s\S]*?\])/);
console.log("annotations JS:", m ? m[1].replace(/\s+/g," ") : "NONE");
const g=h.match(/id="graph-data"[^>]*>([\s\S]*?)<\/script>/);
JSON.parse(g[1]); console.log("embedded data still valid")'
```
Labels take effect on next open of `docs/graphs/<name>.html` — no refresh needed (markers live in the
HTML, not in the data). Only run `./docs/graphs/refresh-<name>.sh` if the user *also* wants fresh data.

## Checklist
- [ ] Target graph chosen (from arg or `ask_user`).
- [ ] `annotations` array stays valid JS (correct commas, each entry has date/label/color).
- [ ] Added labels use a real `YYYY-MM-DD` date and a short, code-accurate caption the user approved.
- [ ] Added labels use a color not already in use.
- [ ] Embedded data still parses; no metric/series/data changes were made.
- [ ] No commit (left in working tree).
