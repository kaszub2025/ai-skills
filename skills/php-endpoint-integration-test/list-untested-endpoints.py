#!/usr/bin/env python3
"""
List API endpoints and whether they have an HTTP integration test.

An endpoint = a `setRoute(...)` in a module RouterConfig (src/*/Config/RouterConfig.php). An endpoint
is "covered" if some test under tests/Integration/ makes a get()/post() call to a path that matches the
route's URL regex. Prints UNTESTED endpoints first (the candidates for this skill), then a coverage summary.

Usage:
  python3 .github/skills/endpoint-integration-test/list-untested-endpoints.py [--all]

  --all   also list the covered endpoints (default: only untested + a summary count)

Pure static analysis of committed files — no DB, no container, no running app.
"""
import os
import re
import sys
import glob


def repo_root() -> str:
    d = os.path.dirname(os.path.abspath(__file__))
    while d != "/":
        if os.path.exists(os.path.join(d, "composer.json")) and os.path.isdir(os.path.join(d, "src")):
            return d
        d = os.path.dirname(d)
    sys.exit("could not locate repo root (composer.json + src/)")


ROOT = repo_root()

SETROUTE_RE = re.compile(
    r"setRoute\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]*)['\"]\s*,\s*\[(.*?)\]\s*\)",
    re.DOTALL,
)
KV_RE = re.compile(r"['\"](\w+)['\"]\s*=>\s*['\"]([^'\"]*)['\"]")


def module_dir(module: str) -> str:
    # route 'module' is camelCase (api, userApi, fileApi, multibookPlus); dir = ucfirst, rest preserved
    return module[:1].upper() + module[1:]


def detect_method(module: str, controller: str, action: str) -> str:
    """Best-effort: read the controller action's @OA\\Get / @OA\\Post annotation. Falls back to '?'."""
    cls_file = os.path.join(ROOT, "src", module_dir(module), controller[:1].upper() + controller[1:] + "Controller.php")
    if not os.path.isfile(cls_file):
        return "?"
    try:
        src = open(cls_file, encoding="utf-8", errors="ignore").read()
    except OSError:
        return "?"
    m = re.search(r"function\s+" + re.escape(action) + r"Action\s*\(", src)
    if not m:
        return "?"
    head = src[max(0, m.start() - 1200): m.start()]  # the docblock immediately above the action
    last_get = head.rfind("@OA\\Get")
    last_post = head.rfind("@OA\\Post")
    if last_get == -1 and last_post == -1:
        # heuristic fallback from the action name
        return "GET" if action.startswith(("get", "check")) else "?"
    return "GET" if last_get > last_post else "POST"


def normalise_pattern(raw: str, arr_text: str):
    """Return (display_path, compiled_regex_or_None) for a route pattern string."""
    p = raw
    # strip PCRE delimiters + trailing flags:  /^...$/i  ->  ^...$
    if len(p) >= 2 and p[0] == "/":
        end = p.rfind("/")
        if end > 0:
            p = p[1:end]
    p = p.replace(r"\/", "/")
    # compiled matcher for coverage testing (patterns already carry ^ and $)
    try:
        rx = re.compile(p)
    except re.error:
        rx = None
    # human display: drop anchors + leading slash, name capture groups from the route's $1/$2 params
    disp = p
    if disp.startswith("^"):
        disp = disp[1:]
    if disp.endswith("$"):
        disp = disp[:-1]
    disp = disp.lstrip("/")
    params = [k for k, v in KV_RE.findall(arr_text) if re.fullmatch(r"\$\d+", v)]
    for name in params:
        disp = re.sub(r"\([^)]*\)", "{" + name + "}", disp, count=1)
    disp = re.sub(r"\([^)]*\)", "{param}", disp)  # any remaining unnamed groups
    return "/" + disp, rx


def collect_routes():
    routes = []
    files = glob.glob(os.path.join(ROOT, "src", "*", "Config", "RouterConfig.php"))
    for f in sorted(files):
        text = open(f, encoding="utf-8", errors="ignore").read()
        for name, raw, arr in SETROUTE_RE.findall(text):
            kv = dict(KV_RE.findall(arr))
            module = kv.get("module", "")
            controller = kv.get("controller", "")
            action = kv.get("action", "")
            disp, rx = normalise_pattern(raw, arr)
            routes.append({
                "name": name,
                "path": disp,
                "rx": rx,
                "module": module,
                "controller": controller,
                "action": action,
                "file": os.path.relpath(f, ROOT),
            })
    return routes


def collect_tested_paths():
    paths = set()
    for f in glob.glob(os.path.join(ROOT, "tests", "Integration", "*.php")):
        text = open(f, encoding="utf-8", errors="ignore").read()
        # any string literal that looks like a request path: '/api/v1/...'
        for m in re.findall(r"['\"](/[A-Za-z0-9_./{}\-]*)['\"]", text):
            paths.add(m)
    return paths


def main():
    show_all = "--all" in sys.argv[1:]
    routes = collect_routes()
    tested = collect_tested_paths()

    def covered(route):
        if route["rx"] is None:
            return False
        for tp in tested:
            if route["rx"].search(tp.lstrip("/")):
                return True
        return False

    untested = [r for r in routes if not covered(r)]
    done = [r for r in routes if covered(r)]

    def line(r):
        method = detect_method(r["module"], r["controller"], r["action"])
        target = f'{r["module"]}:{r["controller"]}:{r["action"]}'
        return f'  {method:4}  {r["path"]:<48}  {target:<40}  [{r["name"]}]'

    print(f"\nUNTESTED endpoints ({len(untested)} of {len(routes)}):\n")
    for r in sorted(untested, key=lambda x: x["path"]):
        print(line(r))

    if show_all:
        print(f"\nCOVERED endpoints ({len(done)}):\n")
        for r in sorted(done, key=lambda x: x["path"]):
            print(line(r))

    print(f"\nSummary: {len(done)} covered, {len(untested)} untested, {len(routes)} total.")
    print("Method column: GET/POST from @OA annotations (best-effort; '?' = confirm in the controller).\n")


if __name__ == "__main__":
    main()
