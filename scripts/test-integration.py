"""Integration test runner with per-stage timing and a machine-readable report.

P0.1/P0.2 scope: serial, one subprocess per test file, per-case and class
fixture timing, TestBed trace aggregation, JSON + human summaries. Timeouts,
process-group cleanup, watchdogs and parallel workers are follow-up tasks.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import platform
import subprocess
import sys
import time
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INTEGRATIONS = ROOT / 'integrations'
REPORT_ROOT = ROOT / 'test-results' / 'integration'

SMOKE_FILES = (
    'test_smoke.py',
    'test_log_platform.py',
    'test_deploy_scripts.py',
    'test_skeleton.py',
)
LIVE_FILES = ('test_log_platform_live.py',)
HELPER_FILES = ('test_bed.py',)
SUITES = ('smoke', 'full', 'live')


def _git(*args):
    try:
        return subprocess.check_output(['git', *args], cwd=ROOT, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return ''


def _suite_files(suite):
    if suite == 'live':
        return [INTEGRATIONS / name for name in LIVE_FILES]
    available = sorted(p.name for p in INTEGRATIONS.glob('test_*.py'))
    excluded = set(LIVE_FILES) | set(HELPER_FILES)
    normal = [name for name in available if name not in excluded]
    if suite == 'full':
        return [INTEGRATIONS / name for name in normal]
    missing = [name for name in SMOKE_FILES if not (INTEGRATIONS / name).exists()]
    if missing:
        raise SystemExit(
            'smoke references missing files: ' + ', '.join(missing)
            + ' (smoke lands with P1.2)')
    return [INTEGRATIONS / name for name in SMOKE_FILES]


def _build_suite(path):
    loader = unittest.TestLoader()
    return loader.discover(str(INTEGRATIONS), pattern=path.name,
                           top_level_dir=str(INTEGRATIONS))


def _walk_cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _walk_cases(item)
        else:
            yield item


class FixtureTimings:
    def __init__(self):
        self.class_fixtures = {}
        self.case_fixtures = {}


def _instrument(classes, timings):
    for cls in classes:
        for name in ('setUpClass', 'tearDownClass'):
            raw = cls.__dict__.get(name)
            if raw is None:
                continue
            func = raw.__func__ if isinstance(raw, classmethod) else raw

            def class_wrapper(cls_, *args, __func=func, __name=name, **kwargs):
                start = time.monotonic()
                try:
                    return __func(cls_, *args, **kwargs)
                finally:
                    key = f'{cls_.__module__}.{cls_.__qualname__}'
                    timings.class_fixtures.setdefault(key, {})[f'{__name}_seconds'] = (
                        time.monotonic() - start)

            setattr(cls, name, classmethod(class_wrapper))
        for name in ('setUp', 'tearDown'):
            raw = cls.__dict__.get(name)
            if raw is None:
                continue

            def case_wrapper(self_, *args, __func=raw, __name=name, **kwargs):
                start = time.monotonic()
                try:
                    return __func(self_, *args, **kwargs)
                finally:
                    timings.case_fixtures.setdefault(self_.id(), {})[f'{__name}_seconds'] = (
                        time.monotonic() - start)

            setattr(cls, name, case_wrapper)


class TimingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.records = {}

    def _record(self, test):
        return self.records.setdefault(test.id(), {})

    def startTest(self, test):
        super().startTest(test)
        self._record(test)['started'] = time.monotonic()

    def stopTest(self, test):
        record = self._record(test)
        record['case_seconds'] = time.monotonic() - record.get('started', time.monotonic())
        record.setdefault('outcome', 'passed')
        super().stopTest(test)

    def addSuccess(self, test):
        self._record(test)['outcome'] = 'passed'
        super().addSuccess(test)

    def addError(self, test, err):
        self._record(test)['outcome'] = 'error'
        super().addError(test, err)

    def addFailure(self, test, err):
        self._record(test)['outcome'] = 'failed'
        super().addFailure(test, err)

    def addSkip(self, test, reason):
        self._record(test)['outcome'] = 'skipped'
        self._record(test)['skip_reason'] = reason
        super().addSkip(test, reason)

    def addExpectedFailure(self, test, err):
        self._record(test)['outcome'] = 'expected_failure'
        super().addExpectedFailure(test, err)

    def addUnexpectedSuccess(self, test):
        self._record(test)['outcome'] = 'unexpected_success'
        super().addUnexpectedSuccess(test)


def _run_file(path, json_out, verbosity):
    sys.path.insert(0, str(INTEGRATIONS))
    suite = _build_suite(path)
    collected = suite.countTestCases()
    timings = FixtureTimings()
    _instrument({type(case) for case in _walk_cases(suite)}, timings)

    runner = unittest.TextTestRunner(verbosity=verbosity, resultclass=TimingResult)
    start = time.monotonic()
    result = runner.run(suite)
    wall = time.monotonic() - start

    for test_id, fixtures in timings.case_fixtures.items():
        result.records.setdefault(test_id, {}).update(fixtures)

    tests = []
    counts = {'passed': 0, 'failed': 0, 'error': 0, 'skipped': 0,
              'expected_failure': 0, 'unexpected_success': 0}
    for test_id, record in result.records.items():
        outcome = record.get('outcome', 'passed')
        counts[outcome] = counts.get(outcome, 0) + 1
        tests.append({
            'id': test_id,
            'outcome': outcome,
            'case_seconds': record.get('case_seconds'),
            'setUp_seconds': record.get('setUp_seconds'),
            'tearDown_seconds': record.get('tearDown_seconds'),
            'skip_reason': record.get('skip_reason'),
        })
    tests.sort(key=lambda item: item['case_seconds'] or 0, reverse=True)

    payload = {
        'file': path.name,
        'wall_seconds': wall,
        'collected': collected,
        'executed': len(result.records),
        'counts': counts,
        'success': result.wasSuccessful(),
        'tests': tests,
        'class_fixtures': timings.class_fixtures,
    }
    Path(json_out).write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if result.wasSuccessful() else 1


def _read_trace(path):
    events = []
    if not path.exists():
        return events
    for line in path.read_text(encoding='utf-8').splitlines():
        if line.strip():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return events


def _run_serial(files, report_dir):
    file_reports = []
    overall_start = time.monotonic()
    for index, path in enumerate(files):
        child_json = report_dir / f'{index:02d}-{path.stem}.json'
        trace_path = report_dir / f'{index:02d}-{path.stem}.bed.jsonl'
        log_path = report_dir / f'{index:02d}-{path.stem}.log'
        env = dict(os.environ)
        env['INTEGRATION_BED_TRACE'] = str(trace_path)
        command = [
            sys.executable, str(Path(__file__).resolve()),
            '--_run-file', str(path),
            '--_json-out', str(child_json),
            '--_verbosity', '1',
        ]
        print(f'[{index + 1}/{len(files)}] {path.name} ...', flush=True)
        start = time.monotonic()
        with open(log_path, 'w', encoding='utf-8') as log:
            try:
                completed = subprocess.run(command, cwd=str(INTEGRATIONS), env=env,
                                           stdout=log, stderr=subprocess.STDOUT)
                returncode = completed.returncode
            except OSError as exc:
                log.write(f'failed to start runner: {exc!r}\n')
                returncode = 127
        wall = time.monotonic() - start
        payload = {}
        if child_json.exists():
            try:
                payload = json.loads(child_json.read_text(encoding='utf-8'))
            except json.JSONDecodeError:
                payload = {}
        payload.setdefault('file', path.name)
        payload['wall_seconds'] = wall
        payload['returncode'] = returncode
        payload['log'] = str(log_path)
        payload['bed_events'] = _read_trace(trace_path)
        if not payload.get('tests'):
            payload['error'] = payload.get('error') or 'no tests collected or child crashed'
        file_reports.append(payload)
        status = 'ok' if returncode == 0 else f'FAIL({returncode})'
        print(f'    {status} collected={payload.get("collected", "?")} '
              f'executed={payload.get("executed", "?")} {wall:.2f}s', flush=True)
    return file_reports, time.monotonic() - overall_start


def _summarize(files, wall):
    totals = {'collected': 0, 'executed': 0, 'passed': 0, 'failed': 0,
              'error': 0, 'skipped': 0, 'unexpected_success': 0}
    tests = []
    bed_ready = []
    bed_events_by_kind = {}
    for report in files:
        totals['collected'] += report.get('collected') or 0
        totals['executed'] += report.get('executed') or 0
        counts = report.get('counts') or {}
        totals['passed'] += counts.get('passed', 0)
        totals['failed'] += counts.get('failed', 0)
        totals['error'] += counts.get('error', 0)
        totals['skipped'] += counts.get('skipped', 0)
        totals['unexpected_success'] += counts.get('unexpected_success', 0)
        for test in report.get('tests') or []:
            tests.append({**test, 'file': report.get('file')})
        for event in report.get('bed_events') or []:
            kind = event.get('event')
            bucket = bed_events_by_kind.setdefault(kind, {'count': 0, 'seconds': 0.0})
            bucket['count'] += 1
            bucket['seconds'] += event.get('elapsed') or 0.0
            if kind == 'bed_ready':
                bed_ready.append(event.get('elapsed') or 0.0)
    tests.sort(key=lambda item: item['case_seconds'] or 0, reverse=True)
    return {
        'wall_seconds': wall,
        'counts': totals,
        'slowest_tests': tests[:10],
        'bed_ready_seconds': bed_ready,
        'bed_events': bed_events_by_kind,
    }


def _print_summary(run_id, suite, report_dir, summary, files):
    counts = summary['counts']
    print()
    print(f'run {run_id} suite={suite} files={len(files)} '
          f'wall={summary["wall_seconds"]:.2f}s')
    print(f'collected={counts["collected"]} executed={counts["executed"]} '
          f'passed={counts["passed"]} failed={counts["failed"]} '
          f'error={counts["error"]} skipped={counts["skipped"]}')
    bed_ready = summary['bed_ready_seconds']
    if bed_ready:
        print(f'bed_ready: count={len(bed_ready)} '
              f'total={sum(bed_ready):.2f}s max={max(bed_ready):.2f}s')
    waits = summary['bed_events'].get('wait')
    if waits:
        print(f'wait_until: calls={waits["count"]} total={waits["seconds"]:.2f}s')
    for event in ('bus_message', 'bus_card', 'drain_acks', 'health_wait'):
        bucket = summary['bed_events'].get(event)
        if bucket:
            print(f'{event}: calls={bucket["count"]} total={bucket["seconds"]:.2f}s')
    print('slowest tests:')
    for test in summary['slowest_tests'][:5]:
        seconds = test['case_seconds'] or 0.0
        print(f'  {seconds:7.2f}s  {test["id"]}')
    print(f'report: {report_dir}')


def _run_suite(args):
    run_id = (time.strftime('%Y%m%d-%H%M%S') + '-' + (_git('rev-parse', '--short', 'HEAD') or 'nogit')
              + '-' + uuid.uuid4().hex[:6])
    report_dir = Path(args.report_dir) if args.report_dir else REPORT_ROOT / run_id
    report_dir.mkdir(parents=True, exist_ok=True)
    files = _suite_files(args.suite)
    if not files:
        raise SystemExit(f'no files collected for suite={args.suite}')
    print(f'run {run_id} suite={args.suite} files={len(files)} report={report_dir}')
    file_reports, wall = _run_serial(files, report_dir)
    summary = _summarize(file_reports, wall)
    report = {
        'run_id': run_id,
        'suite': args.suite,
        'started_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'python': sys.version,
        'platform': platform.platform(),
        'cpu_count': os.cpu_count(),
        'git_head': _git('rev-parse', 'HEAD'),
        'git_status': _git('status', '--porcelain').splitlines(),
        'files': file_reports,
        'summary': summary,
    }
    (report_dir / 'report.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    _print_summary(run_id, args.suite, report_dir, summary, file_reports)
    failed = any(report['returncode'] != 0 or not report.get('tests')
                 for report in file_reports)
    return 1 if failed else 0


def _list_suite(args):
    sys.path.insert(0, str(INTEGRATIONS))
    files = _suite_files(args.suite)
    total = 0
    for path in files:
        suite = _build_suite(path)
        ids = [case.id() for case in _walk_cases(suite)]
        if not ids:
            raise SystemExit(f'{path.name}: empty suite')
        for test_id in ids:
            print(f'{path.name}\t{test_id}')
        total += len(ids)
    print(f'# {args.suite}: {total} tests in {len(files)} files')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite', choices=SUITES, default='full')
    parser.add_argument('--list', action='store_true', help='list collected test ids')
    parser.add_argument('--workers', type=int, default=1,
                        help='accepted for forward compatibility; only 1 is implemented')
    parser.add_argument('--report-dir', default='')
    parser.add_argument('--_run-file', dest='run_file', default='')
    parser.add_argument('--_json-out', dest='json_out', default='')
    parser.add_argument('--_verbosity', type=int, default=1)
    args = parser.parse_args(argv)

    if args.run_file:
        return _run_file(Path(args.run_file), args.json_out, args._verbosity)
    if args.workers != 1:
        raise SystemExit('--workers > 1 is not implemented yet (P3.1)')
    if args.list:
        return _list_suite(args)
    return _run_suite(args)


if __name__ == '__main__':
    sys.exit(main())
