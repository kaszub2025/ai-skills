#!/usr/bin/env python3
"""Parse a Trivy "Critical open findings" HTML report and pick the next package to fix.

Usage:
  trivy_report.py rank [--report PATH] [--json]
  trivy_report.py show PACKAGE [--report PATH]
  trivy_report.py skip PACKAGE --reason {declined,conflict,not-easy,rebuild-only,fixed} --detail TEXT [--report PATH]
  trivy_report.py unskip PACKAGE
  trivy_report.py skipped

Ranking (scope = images built from this repo only):
  1. fewest distinct CVEs
  2. lowest worst-case score (the package's highest CVE score; unscored CVEs rank last)
  3. package name
Packages listed in the skip file are excluded.
"""
import argparse
import datetime
import glob
import html
import json
import os
import re
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
VAR_DIR = os.path.join(REPO_ROOT, 'var')
SKIP_FILE = os.path.join(VAR_DIR, 'trivy_skipped_packages.json')
REPORT_GLOB = os.path.join(VAR_DIR, 'trivy_report_*.html')

# Services built from this repo's Dockerfile (php-fpm-dist / nginx-dist). Redis images are stock upstream images.
IN_SCOPE_PREFIX = 'eob/dln-backend-'
OUT_OF_SCOPE_SUFFIXES = ('-redis',)
SKIP_REASONS = ['declined', 'conflict', 'not-easy', 'rebuild-only', 'fixed']


def find_report(explicit):
    if explicit:
        return explicit
    reports = sorted(glob.glob(REPORT_GLOB), key=os.path.getmtime, reverse=True)
    if not reports:
        sys.exit(f'No report found matching {REPORT_GLOB}')
    if len(reports) > 1:
        print(f'note: {len(reports)} reports found, using newest: {os.path.basename(reports[0])}', file=sys.stderr)
    return reports[0]


def in_scope(service):
    return service.startswith(IN_SCOPE_PREFIX) and not service.endswith(OUT_OF_SCOPE_SUFFIXES)


def field(block, label):
    m = re.search(r'<span class="label">' + re.escape(label) + r'</span>(.*?)</div>', block, re.S)
    return html.unescape(m.group(1).strip()) if m else ''


def parse(report_path):
    text = open(report_path, encoding='utf-8').read()
    findings = []
    for svc_block in re.split(r'<div class="service">', text)[1:]:
        h2 = re.search(r'<h2>(.*?)</h2>', svc_block, re.S)
        if not h2:
            continue
        service = re.sub(r'\s*\(\d+\)\s*$', '', html.unescape(h2.group(1)).strip())
        for comp in re.split(r'<div class="component">', svc_block)[1:]:
            h3 = re.search(r'<h3>(.*?)</h3>', comp, re.S)
            if not h3:
                continue
            links = re.findall(r'<a href="([^"]+)"', comp)
            badges = re.findall(r'<span class="badge">(.*?)</span>', comp, re.S)
            for i, badge in enumerate(badges):
                parts = [p.strip() for p in html.unescape(badge).split('\u00b7')]
                score = None
                if len(parts) > 1:
                    try:
                        score = float(parts[1])
                    except ValueError:
                        pass
                findings.append({
                    'service': service,
                    'package': html.unescape(h3.group(1)).strip(),
                    'current_version': field(comp, 'Current version'),
                    'fix_version': field(comp, 'Fix version'),
                    'cve': parts[0],
                    'score': score,
                    'link': links[i] if i < len(links) else None,
                })
    return findings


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


def group(findings):
    packages = {}
    for f in findings:
        p = packages.setdefault(f['package'], {'package': f['package'], 'cves': {}, 'services': {}})
        cve = p['cves'].setdefault(f['cve'], {'cve': f['cve'], 'scores': [], 'links': []})
        if f['score'] is not None:
            cve['scores'].append(f['score'])
        if f['link']:
            cve['links'].append(f['link'])
        p['services'][f['service']] = {'current_version': f['current_version'], 'fix_version': f['fix_version']}
    result = []
    for p in packages.values():
        cves = []
        for c in p['cves'].values():
            cves.append({'cve': c['cve'], 'max_score': max(c['scores']) if c['scores'] else None, 'links': c['links']})
        cves.sort(key=lambda c: -(c['max_score'] or 0))
        scored = [c['max_score'] for c in cves if c['max_score'] is not None]
        result.append({
            'package': p['package'],
            'cve_count': len(cves),
            'worst_score': max(scored) if scored else None,
            'has_unscored': any(c['max_score'] is None for c in cves),
            'cves': cves,
            'services': p['services'],
        })
    result.sort(key=lambda p: (p['cve_count'], p['has_unscored'], p['worst_score'] or 0, p['package']))
    return result


def cmd_rank(args):
    report = find_report(args.report)
    findings = parse(report)
    scoped = [f for f in findings if in_scope(f['service'])]
    skips = {s['package']: s for s in load_skips()['skipped']}
    ranked = group(scoped)
    candidates = [p for p in ranked if p['package'] not in skips]
    if args.json:
        json.dump({'report': report, 'candidates': candidates}, sys.stdout, indent=2)
        print()
        return
    print(f'report: {os.path.relpath(report, REPO_ROOT)}')
    print(f'findings: {len(findings)} total, {len(scoped)} in repo scope; '
          f'packages in scope: {len(ranked)}, skipped: {len(ranked) - len(candidates)}, candidates: {len(candidates)}')
    print()
    print(f'{"#":>3}  {"package":40} {"cves":>4} {"worst":>5}  services')
    for i, p in enumerate(candidates, 1):
        worst = f'{p["worst_score"]:.1f}' if p['worst_score'] is not None else '?'
        if p['has_unscored']:
            worst += '*'
        print(f'{i:>3}  {p["package"]:40} {p["cve_count"]:>4} {worst:>5}  {len(p["services"])}')
    if not candidates:
        print('(no candidates left - everything in scope is skipped)')
    still_reported = [skips[p['package']] for p in ranked if p['package'] in skips]
    if still_reported:
        print()
        print('skipped packages still present in this report:')
        for s in still_reported:
            print(f'  {s["package"]:40} {s["reason"]:12} {s["date"]}  {s["detail"]}')
    if candidates:
        print()
        print_package(candidates[0], header='NEXT CANDIDATE')


def print_package(p, header=None):
    if header:
        print(f'== {header}: {p["package"]} ==')
    print(f'distinct CVEs: {p["cve_count"]}, worst score: {p["worst_score"]}')
    for c in p['cves']:
        score = c['max_score'] if c['max_score'] is not None else '?'
        links = sorted(set(c['links']))
        more = f' (+{len(links) - 3} more)' if len(links) > 3 else ''
        print(f'  {c["cve"]:22} {score:>5}  {" ".join(links[:3])}{more}')
    print('services:')
    for s, v in sorted(p['services'].items()):
        print(f'  {s}: current={v["current_version"]} fix={v["fix_version"]}')


def cmd_show(args):
    report = find_report(args.report)
    scoped = [f for f in parse(report) if in_scope(f['service'])]
    for p in group(scoped):
        if p['package'] == args.package:
            print_package(p, header='PACKAGE')
            return
    sys.exit(f'package {args.package!r} not found in repo-scoped findings')


def cmd_skip(args):
    report = find_report(args.report)
    scoped = [f for f in parse(report) if in_scope(f['service'])]
    cves = sorted({f['cve'] for f in scoped if f['package'] == args.package})
    data = load_skips()
    data['skipped'] = [s for s in data['skipped'] if s['package'] != args.package]
    data['skipped'].append({
        'package': args.package,
        'reason': args.reason,
        'detail': args.detail,
        'cves': cves,
        'report': os.path.basename(report),
        'date': datetime.date.today().isoformat(),
    })
    save_skips(data)
    print(f'skipped {args.package} ({args.reason}) -> {os.path.relpath(SKIP_FILE, REPO_ROOT)}')


def cmd_unskip(args):
    data = load_skips()
    before = len(data['skipped'])
    data['skipped'] = [s for s in data['skipped'] if s['package'] != args.package]
    save_skips(data)
    print('removed' if len(data['skipped']) < before else 'not in skip list', args.package)


def cmd_skipped(_args):
    skips = load_skips()['skipped']
    if not skips:
        print('(skip list is empty)')
    for s in skips:
        print(f'{s["date"]}  {s["package"]:40} {s["reason"]:12} {s["detail"]}')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('rank')
    r.add_argument('--report')
    r.add_argument('--json', action='store_true')
    r.set_defaults(func=cmd_rank)
    s = sub.add_parser('show')
    s.add_argument('package')
    s.add_argument('--report')
    s.set_defaults(func=cmd_show)
    k = sub.add_parser('skip')
    k.add_argument('package')
    k.add_argument('--reason', required=True, choices=SKIP_REASONS)
    k.add_argument('--detail', required=True)
    k.add_argument('--report')
    k.set_defaults(func=cmd_skip)
    u = sub.add_parser('unskip')
    u.add_argument('package')
    u.set_defaults(func=cmd_unskip)
    sub.add_parser('skipped').set_defaults(func=cmd_skipped)
    args = ap.parse_args()
    args.func(args)


if __name__ == '__main__':
    main()
