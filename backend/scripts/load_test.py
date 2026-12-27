#!/usr/bin/env python
# backend/scripts/load_test.py
"""Concurrent load test (Phase 6, readiness scorecard: Scalability).

    python scripts/load_test.py --base-url https://staging.example.org --username loadtest \
        --users 50 --duration 120 [--think 1.0] [--output results.json]

Each virtual user signs in once, then requests a mix of read-only pages
(dashboard, journal list, chart of accounts, reports) until the time is up,
waiting --think seconds (randomised) between requests, like a person would.
It prints the requests per second, error rate and p50/p95/max latency per
endpoint, and exits 1 if the p95 of any endpoint exceeds --max-p95 (default 2 s)
or more than 1 % of requests fail.

Run it against a staging server built like production (same compose file,
gunicorn workers, a copy of the real data), never against production in
working hours. The password is read from the LOAD_TEST_PASSWORD environment
variable (or asked for), never from the command line. The user must not
require two-factor authentication; give it a read-only role such as Auditor.
Only GET requests are sent: the test never changes data.

A user may hold at most 3 sessions (services/session_service.py), so by
default the virtual users share ONE signed-in session. To sign each virtual
user in separately, create users loadtest1..loadtestN with the same password
and pass --username 'loadtest{n}'.
"""
import argparse
import getpass
import http.cookiejar
import json
import os
import random
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import date

YEAR = date.today().year


def endpoints():
    start, end = f'{YEAR}-01-01', date.today().isoformat()
    return [
        # (name, path, weight)
        ('Dashboard overview', '/api/v1/dashboard/overview', 4),
        ('Journal entries', '/api/v1/journal-entries?page=1&per_page=50', 4),
        ('Chart of accounts', '/api/v1/accounts', 2),
        ('Trial balance', f'/api/v1/reports/trial-balance?as_of_date={end}', 2),
        ('Income statement', f'/api/v1/reports/income-statement?start_date={start}&end_date={end}', 1),
        ('Balance sheet', f'/api/v1/reports/balance-sheet?as_of_date={end}', 1),
        ('Grant utilization', '/api/v1/reports/grant-utilization', 1),
    ]


class VirtualUser(threading.Thread):
    def __init__(self, base_url, username, password, stop_at, think, results, errors, lock, shared=None):
        super().__init__(daemon=True)
        self.base_url, self.username, self.password = base_url.rstrip('/'), username, password
        self.stop_at, self.think = stop_at, think
        self.results, self.errors, self.lock = results, errors, lock
        self.shared = shared  # (cookie jar, headers) of a session that is already signed in
        jar = shared[0] if shared else http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        self.headers = dict(shared[1]) if shared else {'Accept': 'application/json'}
        self.jar = jar

    def _request(self, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        headers = dict(self.headers, **({'Content-Type': 'application/json'} if data else {}))
        request = urllib.request.Request(self.base_url + path, data=data, headers=headers)
        with self.opener.open(request, timeout=60) as response:
            return response.status, response.read()

    def login(self):
        status, raw = self._request('/api/v1/auth/login', {'username': self.username, 'password': self.password})
        body = json.loads(raw or b'{}')
        if body.get('requires_2fa'):
            raise SystemExit('The load-test user requires two-factor authentication: use a user without it')
        if body.get('access_token'):  # AUTH_TOKENS_IN_BODY; otherwise the session cookies are used
            self.headers['Authorization'] = f"Bearer {body['access_token']}"

    def run(self):
        try:
            if not self.shared:
                self.login()
        except (urllib.error.URLError, OSError, ValueError) as error:
            with self.lock:
                self.errors['login'].append(str(error))
            return
        choices = endpoints()
        weights = [weight for *_, weight in choices]
        while time.monotonic() < self.stop_at:
            name, path, _ = random.choices(choices, weights)[0]
            started = time.perf_counter()
            try:
                status, _ = self._request(path)
                ok = status == 200
            except urllib.error.HTTPError as error:
                ok, status = False, error.code
            except (urllib.error.URLError, OSError) as error:
                ok, status = False, str(error)
            elapsed = time.perf_counter() - started
            with self.lock:
                self.results[name].append(elapsed)
                if not ok:
                    self.errors[name].append(status)
            time.sleep(random.uniform(0.5, 1.5) * self.think)


def percentile(values, fraction):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--base-url', required=True)
    parser.add_argument('--username', required=True)
    parser.add_argument('--users', type=int, default=50)
    parser.add_argument('--duration', type=int, default=120, help='seconds')
    parser.add_argument('--think', type=float, default=1.0, help='average seconds between requests per user')
    parser.add_argument('--ramp', type=float, default=10.0, help='seconds over which users start')
    parser.add_argument('--max-p95', type=float, default=2.0)
    parser.add_argument('--output')
    args = parser.parse_args(argv)
    password = os.environ.get('LOAD_TEST_PASSWORD') or getpass.getpass(f'Password for {args.username}: ')

    results, errors, lock = defaultdict(list), defaultdict(list), threading.Lock()
    started = time.monotonic()
    stop_at = started + args.ramp + args.duration
    users = []
    shared = None
    if '{n}' not in args.username:
        first = VirtualUser(args.base_url, args.username, password, stop_at, args.think, results, errors, lock)
        try:
            first.login()
        except (urllib.error.URLError, OSError, ValueError) as error:
            raise SystemExit(f'Login failed: {error}')
        shared = (first.jar, first.headers)
    for number in range(args.users):
        username = args.username.replace('{n}', str(number + 1))
        user = VirtualUser(args.base_url, username, password, stop_at, args.think, results, errors, lock, shared)
        user.start()
        users.append(user)
        time.sleep(args.ramp / max(1, args.users))
    for user in users:
        user.join()
    wall = time.monotonic() - started

    total = sum(len(v) for v in results.values())
    failed = sum(len(v) for v in errors.values())
    report = {'users': args.users, 'duration_s': round(wall, 1), 'requests': total,
              'requests_per_s': round(total / wall, 1) if wall else 0,
              'error_rate': round(failed / total, 4) if total else 1.0, 'login_errors': len(errors.get('login', [])),
              'endpoints': {}}
    print(f"{args.users} users, {wall:.0f} s, {total} requests ({report['requests_per_s']}/s), "
          f"errors {failed} ({report['error_rate']:.2%})")
    codes = Counter(str(code) for values in errors.values() for code in values)
    if codes:
        report['error_codes'] = dict(codes.most_common(5))
        print('  most common errors: ' + ', '.join(f'{code} x{n}' for code, n in codes.most_common(5)))
    slow = []
    for name, *_ in endpoints():
        values = results.get(name) or []
        if not values:
            continue
        stats = {'count': len(values), 'p50_ms': round(statistics.median(values) * 1000, 1),
                 'p95_ms': round(percentile(values, 0.95) * 1000, 1), 'max_ms': round(max(values) * 1000, 1),
                 'errors': len(errors.get(name, []))}
        report['endpoints'][name] = stats
        print(f"  {name:<20} n={stats['count']:<6} p50 {stats['p50_ms']:>8.1f} ms  p95 {stats['p95_ms']:>8.1f} ms  "
              f"max {stats['max_ms']:>8.1f} ms  errors {stats['errors']}")
        if stats['p95_ms'] > args.max_p95 * 1000:
            slow.append(name)
    if args.output:
        with open(args.output, 'w', encoding='utf-8') as handle:
            json.dump(report, handle, indent=2)
    passed = not slow and report['error_rate'] <= 0.01 and total > 0
    print('PASSED' if passed else f"FAILED: {', '.join(slow) or 'error rate'}")
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())
