"""Validate stage counts and print Markdown for one or more EasyJob load runs."""
import argparse
import json
from pathlib import Path


def verify_isolation(file):
    """Check the documented two-node workload against the default service budgets."""
    rows = [json.loads(line) for line in file.read_text().splitlines()]
    expected = {
        ('mixed', 450): (('article', 'search'), 300, 'auth', 45),
        ('authHot', 200): (('auth',), 50, 'article', 100),
        ('searchHot', 300): (('search',), 175, 'article', 60),
    }
    for row in rows:
        key = row['profile'], row['rate']
        if row['nodes'] != 2 or row['skipped'] or set(row['results']) - {'200', '429'}:
            raise ValueError(f'{key}: incomplete two-node workload')
        if key not in expected:
            if row['results'].get('429'):
                raise ValueError(f'{key}: unexpected throttling')
            continue
        busy, cap, protected, rate = expected.pop(key)
        seconds = row['seconds']
        routes = [(k.split('/'), n) for k, n in row['perRoute'].items()]
        passed = sum(n for (name, _, status), n in routes if name in busy and status == '200')
        other = sum(n for (name, _, status), n in routes if name == protected and status == '200')
        # Allow the initial partial refill interval near a Redis second boundary.
        if not (seconds - 1) * cap <= passed <= (seconds + 1) * cap:
            raise ValueError(f'{key}: shared quota outside expected range')
        if other != rate * seconds or row['retryAfter'].get('1', 0) != row['results'].get('429', 0):
            raise ValueError(f'{key}: protected requests lost or wrong retry delay')
    if expected:
        raise ValueError(f'Missing isolation stages: {list(expected)}')


def summarize(file):
    print(f'\n### {file.stem}\n')
    print('| 场景 | 目标 QPS | 秒 | 成功 | 429 | 其他失败 | 未发 | 成功 QPS | P50 | P95 | P99 |')
    print('|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|')
    for line in file.read_text().splitlines():
        r = json.loads(line)
        counts = r['results']
        ok = counts.get('200', 0)
        limited = counts.get('429', 0)
        failed = sum(counts.values()) - ok - limited
        if r['seconds'] * r['rate'] != sum(counts.values()) + r['skipped']:
            raise ValueError('Stage count mismatch')
        for status, count in counts.items():
            if sum(n for key, n in r['perRoute'].items() if key.endswith('/'+status)) != count:
                raise ValueError(f'Route count mismatch for {status}')
        if 'retryAfter' in r and sum(r['retryAfter'].values()) != limited:
            raise ValueError('Missing retries')
        fields = [r['profile'], r['rate'], r['seconds'], ok, limited, failed, r['skipped'],
                  round(ok/r['seconds'], 2), *r['ms'][:3]]
        print('| ' + ' | '.join(map(str, fields)) + ' |')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--verify-isolation', action='store_true')
    parser.add_argument('files', nargs='+', type=Path)
    args = parser.parse_args()
    for file in args.files:
        summarize(file)
        if args.verify_isolation:
            verify_isolation(file)
