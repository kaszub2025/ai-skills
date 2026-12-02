#!/usr/bin/env python3
"""Rank `composer audit` findings and pick the next item to fix.

Usage:
  composer_audit.py rank [--input FILE] [--json]
  composer_audit.py show PACKAGE [--input FILE]
  composer_audit.py skip PACKAGE [PACKAGE ...] --reason {declined,conflict,not-easy,fixed} --detail TEXT [--input FILE]
  composer_audit.py unskip PACKAGE [PACKAGE ...]
  composer_audit.py skipped

Input: by default runs `composer audit --locked --format=json` in the dev container
(dln-backend-php-fpm-site-dev). --input reads a saved JSON report instead (no docker needed).

Ordering rule (cheapest safe win first, without burying dangerous items):
  1. effort tier: patch (fix inside the installed major) -> major (fix crosses a major) -> replace
     (abandoned, or no fixed release exists)
  2. prod (composer.lock "packages") before dev-only ("packages-dev")
  3. worst severity: critical > high > medium > low > unscored
  4. more advisories first
  5. package name
Siblings (same vendor + tier + scope + fixed version) move as one unit at the position of their best member.
Abandoned packages without advisories are listed separately (opt-in) after all advisory items.
Items in tier major/replace that are prod and high/critical, or auth/crypto-related, get a HIGH RISK flag.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
VAR_DIR = os.path.join(REPO_ROOT, 'var')
SKIP_FILE = os.path.join(VAR_DIR, 'composer_audit_skipped.json')
DEV_SERVICE = 'dln-backend-php-fpm-site-dev'
SKIP_REASONS = ['declined', 'conflict', 'not-easy', 'fixed']
TIERS = ['patch', 'major', 'replace']
SEVERITY_RANK = {'critical': 4, 'high': 3, 'medium': 2, 'moderate': 2, 'low': 1}
SENSITIVE = re.compile(r'jwt|jose|token|oauth|auth|crypt|ssl|tls|rsa|password|session', re.I)


# ---------------------------------------------------------------- input

def load_audit(path):
    if path:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    cmd = ['docker', 'compose', 'exec', '-T', DEV_SERVICE, 'composer', 'audit', '--locked', '--format=json']
    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True)
    # composer audit exits non-zero when it finds something; that is not an error here.
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        sys.exit(f'could not read composer audit output (is `make start` running?)\n{proc.stderr.strip()}')


def load_lock():
    with open(os.path.join(REPO_ROOT, 'composer.lock'), encoding='utf-8') as f:
        lock = json.load(f)
    pkgs = {}
    for scope, key in (('prod', 'packages'), ('dev', 'packages-dev')):
        for p in lock.get(key, []):
            pkgs[p['name']] = {'version': p['version'], 'scope': scope}
    return pkgs


def load_root_requires():
    with open(os.path.join(REPO_ROOT, 'composer.json'), encoding='utf-8') as f:
        cj = json.load(f)
    req = {}
    for key in ('require', 'require-dev'):
        for name, constraint in cj.get(key, {}).items():
            req[name] = f'{constraint} ({key})'
    return req


# ---------------------------------------------------------------- versions

def parse_version(v):
    m = re.match(r'^v?(\d+(?:\.\d+)*)', v.strip())
    if not m:
        return None
    parts = [int(x) for x in m.group(1).split('.')][:4]
    return tuple(float(x) for x in parts + [0] * (4 - len(parts)))


def fmt_version(t):
    if t is None:
        return 'none'
    if any(x != int(x) for x in t):  # "just above" marker from a <= bound
        base = tuple(int(x) for x in t)
        return '> ' + '.'.join(str(x) for x in base[:3])
    parts = [int(x) for x in t]
    while len(parts) > 3 and parts[-1] == 0:
        parts.pop()
    return '.'.join(str(x) for x in parts)


def parse_ranges(affected):
    """'>=1.0,<1.2|>=2.0,<=2.3' -> [[('>=', v), ('<', v)], [...]]"""
    ranges = []
    for alt in affected.split('|'):
        conds = []
        for c in alt.split(','):
            c = c.strip()
            m = re.match(r'^(>=|<=|>|<|==|=)?\s*(.+)$', c)
            if not m or not c:
                continue
            v = parse_version(m.group(2))
            if v is not None:
                conds.append((m.group(1) or '=', v))
        if conds:
            ranges.append(conds)
    return ranges


def in_range(v, conds):
    for op, b in conds:
        if op == '>=' and not v >= b: return False
        if op == '>' and not v > b: return False
        if op == '<=' and not v <= b: return False
        if op == '<' and not v < b: return False
        if op in ('=', '==') and not v == b: return False
    return True


def upper_exit(conds):
    """Smallest version just past this range, or None if unbounded above."""
    for op, b in conds:
        if op == '<':
            return b
        if op == '<=':
            return b[:3] + (b[3] + 0.5,)
    return None


def min_fixed_version(installed, ranges):
    v = installed
    for _ in range(200):
        containing = [r for r in ranges if in_range(v, r)]
        if not containing:
            return v
        exits = [upper_exit(r) for r in containing]
        if any(e is None for e in exits):
            return None
        v = max(exits)
    return None


def relevant_range(installed, affected):
    """The alternative of an affectedVersions string that contains the installed version."""
    if installed is None:
        return affected
    alts = [alt for alt in affected.split('|') if any(in_range(installed, r) for r in parse_ranges(alt))]
    return '|'.join(alts) or affected


def major_of(t):
    return (t[0],) if t[0] > 0 else (0, t[1])


# ---------------------------------------------------------------- model

def advisory_list(raw):
    return list(raw.values()) if isinstance(raw, dict) else list(raw)


def build(audit):
    lock = load_lock()
    root = load_root_requires()
    abandoned = audit.get('abandoned') or {}
    items = []
    for name, raw in (audit.get('advisories') or {}).items():
        advs = advisory_list(raw)
        info = lock.get(name, {'version': '?', 'scope': '?'})
        installed = parse_version(info['version'])
        ranges = [r for a in advs for r in parse_ranges(a.get('affectedVersions', ''))]
        fixed = min_fixed_version(installed, ranges) if installed else None
        fixed_is_release = fixed is not None and all(x == int(x) for x in fixed)
        if name in abandoned or not fixed_is_release:
            tier = 'replace'
        elif major_of(fixed) == major_of(installed):
            tier = 'patch'
        else:
            tier = 'major'
        severities = [SEVERITY_RANK.get((a.get('severity') or '').lower(), 0) for a in advs]
        worst = max(severities) if severities else 0
        text = name + ' ' + ' '.join(a.get('title', '') for a in advs)
        high_risk = tier != 'patch' and info['scope'] == 'prod' and (worst >= 3 or bool(SENSITIVE.search(text)))
        items.append({
            'package': name,
            'installed': info['version'],
            'scope': info['scope'],
            'direct': root.get(name),
            'tier': tier,
            'fixed': fmt_version(fixed),
            'worst_severity': next((k for k, v in SEVERITY_RANK.items() if v == worst), None) if worst else None,
            'advisory_count': len(advs),
            'abandoned': name in abandoned,
            'replacement': abandoned.get(name) if name in abandoned else None,
            'high_risk': high_risk,
            'advisories': [{
                'id': a.get('advisoryId'),
                'cve': a.get('cve'),
                'severity': a.get('severity'),
                'title': a.get('title'),
                'affected': a.get('affectedVersions'),
                'affected_here': relevant_range(installed, a.get('affectedVersions', '')),
                'link': a.get('link'),
            } for a in advs],
            '_worst': worst,
        })
    abandoned_only = []
    for name, repl in abandoned.items():
        if name in (audit.get('advisories') or {}):
            continue
        info = lock.get(name, {'version': '?', 'scope': '?'})
        abandoned_only.append({'package': name, 'installed': info['version'], 'scope': info['scope'],
                               'direct': root.get(name), 'replacement': repl})
    abandoned_only.sort(key=lambda p: (p['scope'] != 'prod', p['direct'] is None, p['package']))
    return items, abandoned_only


def sort_key(p):
    return (TIERS.index(p['tier']), p['scope'] != 'prod', -p['_worst'], -p['advisory_count'], p['package'])


def units(items):
    """Group siblings and order the groups by their best member."""
    groups = {}
    for p in sorted(items, key=sort_key):
        key = (p['package'].split('/')[0], p['tier'], p['scope'], p['fixed'])
        groups.setdefault(key, []).append(p)
    return sorted(groups.values(), key=lambda g: sort_key(g[0]))


# ---------------------------------------------------------------- skip list

def load_skips():
    if not os.path.exists(SKIP_FILE):
        return {'skipped': []}
    with open(SKIP_FILE, encoding='utf-8') as f:
        return json.load(f)


def save_skips(data):
    os.makedirs(VAR_DIR, exist_ok=True)
    with open(SKIP_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write('\n')


# ---------------------------------------------------------------- commands

def public(p):
    return {k: v for k, v in p.items() if not k.startswith('_')}


def cmd_rank(args):
    items, abandoned_only = build(load_audit(args.input))
    skips = {s['package']: s for s in load_skips()['skipped']}
    candidates = [p for p in items if p['package'] not in skips]
    ordered = units(candidates)
    ab_candidates = [p for p in abandoned_only if p['package'] not in skips]
    if args.json:
        json.dump({'units': [[public(p) for p in g] for g in ordered], 'abandoned_only': ab_candidates},
                  sys.stdout, indent=2)
        print()
        return
    print(f'packages with advisories: {len(items)} ({len(items) - len(candidates)} skipped), '
          f'units to work on: {len(ordered)}; abandoned-only: {len(abandoned_only)}')
    print()
    print(f'{"#":>3}  {"package":44} {"tier":8} {"scope":5} {"sev":8} {"adv":>3}  {"installed":12} fixed')
    for i, g in enumerate(ordered, 1):
        for j, p in enumerate(g):
            num = f'{i:>3}' if j == 0 else '  +'
            flag = '  HIGH RISK' if p['high_risk'] else ''
            print(f'{num}  {p["package"]:44} {p["tier"]:8} {p["scope"]:5} {p["worst_severity"] or "-":8} '
                  f'{p["advisory_count"]:>3}  {p["installed"]:12} {p["fixed"]}{flag}')
    if not ordered:
        print('(no advisory items left - everything is fixed or skipped)')
    risky = [p['package'] for g in ordered for p in g if p['high_risk']]
    if risky:
        print()
        print('HIGH RISK (ranked late by effort, but prod + high severity or auth/crypto): consider a dedicated ticket now:')
        print('  ' + ', '.join(risky))
    if ab_candidates:
        print()
        print('abandoned-only (no advisories, opt-in after the list above):')
        for p in ab_candidates:
            direct = 'direct' if p['direct'] else 'transitive'
            print(f'     {p["package"]:44} {p["scope"]:5} {direct:10} -> {p["replacement"] or "no replacement"}')
    present = set(p['package'] for p in items) | set(p['package'] for p in abandoned_only)
    still = [s for name, s in skips.items() if name in present]
    if still:
        print()
        print('skipped packages still reported:')
        current_ids = {p['package']: sorted(a['id'] for a in p['advisories']) for p in items}
        for s in still:
            changed = ''
            if s['package'] in current_ids and current_ids[s['package']] != s.get('advisories', []):
                changed = '  [advisories changed since skip - reconsider]'
            print(f'  {s["package"]:44} {s["reason"]:9} {s["date"]}  {s["detail"]}{changed}')
    if ordered:
        print()
        print_unit(ordered[0], header='NEXT UNIT')


def print_unit(group, header):
    names = ', '.join(p['package'] for p in group)
    print(f'== {header}: {names} ==')
    for p in group:
        print_package(p)


def print_package(p):
    print(f'{p["package"]}: installed {p["installed"]} ({p["scope"]}), tier {p["tier"]}, minimal fixed {p["fixed"]}')
    print(f'  root constraint: {p["direct"] or "transitive (not in composer.json)"}')
    if p['abandoned']:
        print(f'  abandoned -> {p["replacement"] or "no replacement suggested"}')
    if p['high_risk']:
        print('  HIGH RISK')
    for a in p['advisories']:
        cve = a['cve'] or 'no CVE'
        print(f'  - [{a["severity"] or "?"}] {cve}  {a["title"]}')
        print(f'      affected (installed line): {a["affected_here"]}  {a["link"]}')


def cmd_show(args):
    items, abandoned_only = build(load_audit(args.input))
    for g in units(items):
        if any(p['package'] == args.package for p in g):
            print_unit(g, header='UNIT')
            return
    for p in abandoned_only:
        if p['package'] == args.package:
            print(f'{p["package"]}: installed {p["installed"]} ({p["scope"]}), abandoned, no advisories')
            print(f'  root constraint: {p["direct"] or "transitive"}; replacement: {p["replacement"] or "none"}')
            return
    sys.exit(f'package {args.package!r} is not in the audit report')


def cmd_skip(args):
    items, _ = build(load_audit(args.input))
    ids = {p['package']: sorted(a['id'] for a in p['advisories']) for p in items}
    data = load_skips()
    for name in args.package:
        data['skipped'] = [s for s in data['skipped'] if s['package'] != name]
        data['skipped'].append({
            'package': name,
            'reason': args.reason,
            'detail': args.detail,
            'advisories': ids.get(name, []),
            'date': datetime.date.today().isoformat(),
        })
        print(f'skipped {name} ({args.reason})')
    save_skips(data)
    print(f'-> {os.path.relpath(SKIP_FILE, REPO_ROOT)}')


def cmd_unskip(args):
    data = load_skips()
    for name in args.package:
        before = len(data['skipped'])
        data['skipped'] = [s for s in data['skipped'] if s['package'] != name]
        print('removed' if len(data['skipped']) < before else 'not in skip list', name)
    save_skips(data)


def cmd_skipped(_args):
    skips = load_skips()['skipped']
    if not skips:
        print('(skip list is empty)')
    for s in skips:
        print(f'{s["date"]}  {s["package"]:44} {s["reason"]:9} {s["detail"]}')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('rank')
    r.add_argument('--input')
    r.add_argument('--json', action='store_true')
    r.set_defaults(func=cmd_rank)
    s = sub.add_parser('show')
    s.add_argument('package')
    s.add_argument('--input')
    s.set_defaults(func=cmd_show)
    k = sub.add_parser('skip')
    k.add_argument('package', nargs='+')
    k.add_argument('--reason', required=True, choices=SKIP_REASONS)
    k.add_argument('--detail', required=True)
    k.add_argument('--input')
    k.set_defaults(func=cmd_skip)
    u = sub.add_parser('unskip')
    u.add_argument('package', nargs='+')
    u.set_defaults(func=cmd_unskip)
    sub.add_parser('skipped').set_defaults(func=cmd_skipped)
    args = ap.parse_args()
    args.func(args)


if __name__ == '__main__':
    main()
