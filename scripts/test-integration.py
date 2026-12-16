"""Integration test runner with timing, bounded execution and JSON reports.

P0.1/P0.2 scope: serial, one subprocess per test file, per-case and class
fixture timing, TestBed trace aggregation, file/suite/case timeouts,
process-group cleanup and failure-log retention. Files run in parallel with
`--workers` (default 4; use 1 for serial diagnosis).
"""
from __future__ import annotations

import argparse
import functools
import json
import os
import platform
import signal
import subprocess
import sys
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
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

# File/suite budgets per plan §4.6. Case budget bounds one test body; the
# parent file timeout remains the backstop for blocking C calls.
FILE_TIMEOUTS = {'smoke': 45.0, 'full': 120.0, 'live': 300.0}
SUITE_TIMEOUTS = {'smoke': 120.0, 'full': 300.0, 'live': 900.0}
CASE_TIMEOUT = 60.0
CLEANUP_GRACE = 5.0
_PRINT_LOCK = threading.Lock()


def _say(text):
    with _PRINT_LOCK:
        print(text, flush=True)


class CaseTimeout(Exception):
    """Raised by the per-case SIGALRM watchdog inside the child process."""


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
    def __init__(self, *args, case_timeout=0.0, **kwargs):
        super().__init__(*args, **kwargs)
        self.records = {}
        self.case_timeout = case_timeout

    def _record(self, test):
        return self.records.setdefault(test.id(), {})

    def startTest(self, test):
        super().startTest(test)
        self._record(test)['started'] = time.monotonic()
        if self.case_timeout and hasattr(signal, 'setitimer'):
            signal.setitimer(signal.ITIMER_REAL, self.case_timeout)

    def stopTest(self, test):
        if self.case_timeout and hasattr(signal, 'setitimer'):
            signal.setitimer(signal.ITIMER_REAL, 0)
        record = self._record(test)
        record['case_seconds'] = time.monotonic() - record.get('started', time.monotonic())
        record.setdefault('outcome', 'passed')
        super().stopTest(test)

    def addSuccess(self, test):
        self._record(test)['outcome'] = 'passed'
        super().addSuccess(test)

    def addError(self, test, err):
        self._record(test)['outcome'] = 'error'
        if isinstance(err[1], CaseTimeout):
            self._record(test)['timed_out'] = True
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


def _watch_parent(original_ppid):
    """If the runner is killed (even SIGKILL), terminate our whole group.

    The file child is the process-group leader, so this prevents TestBed
    subprocesses from outliving the parent runner.
    """
    while True:
        time.sleep(1.0)
        if os.getppid() != original_ppid:
            try:
                os.killpg(os.getpgrp(), signal.SIGTERM)
            except OSError:
                pass
            return


def _run_file(path, json_out, verbosity, case_timeout=0.0):
    sys.path.insert(0, str(INTEGRATIONS))
    if hasattr(os, 'killpg'):
        threading.Thread(target=_watch_parent, args=(os.getppid(),), daemon=True).start()
    suite = _build_suite(path)
    collected = suite.countTestCases()
    timings = FixtureTimings()
    _instrument({type(case) for case in _walk_cases(suite)}, timings)

    if case_timeout and hasattr(signal, 'SIGALRM'):
        def handler(_signum, _frame):
            raise CaseTimeout(f'case exceeded {case_timeout:g}s')
        signal.signal(signal.SIGALRM, handler)

    result_class = functools.partial(TimingResult, case_timeout=case_timeout)
    runner = unittest.TextTestRunner(verbosity=verbosity, resultclass=result_class)
    start = time.monotonic()
    result = runner.run(suite)
    wall = time.monotonic() - start

    for test_id, fixtures in timings.case_fixtures.items():
        result.records.setdefault(test_id, {}).update(fixtures)

    tests = []
    counts = {'passed': 0, 'failed': 0, 'error': 0, 'skipped': 0,
              'expected_failure': 0, 'unexpected_success': 0, 'timed_out': 0}
    for test_id, record in result.records.items():
        outcome = record.get('outcome', 'passed')
        counts[outcome] = counts.get(outcome, 0) + 1
        if record.get('timed_out'):
            counts['timed_out'] += 1
        tests.append({
            'id': test_id,
            'outcome': outcome,
            'timed_out': bool(record.get('timed_out')),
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


def _group_alive(pgid):
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        # macOS reports EPERM when the group leader is an unreaped zombie.
        return True


def _signal_group(pgid, sig):
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _terminate_proc(proc, grace):
    """Terminate one file process and its group; returns (clean, forced).

    Reaping the leader before probing the group avoids macOS's EPERM-on-zombie
    behavior, which otherwise looks like a live-but-unkillable group.
    """
    pgid = proc.pid
    forced = False
    if proc.poll() is None:
        _signal_group(pgid, signal.SIGTERM)
        try:
            proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            _signal_group(pgid, signal.SIGKILL)
            forced = True
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass
    else:
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            pass
    if _group_alive(pgid):
        _signal_group(pgid, signal.SIGTERM)
        deadline = time.monotonic() + grace
        while time.monotonic() < deadline and _group_alive(pgid):
            time.sleep(0.05)
        if _group_alive(pgid):
            _signal_group(pgid, signal.SIGKILL)
            forced = True
            time.sleep(0.1)
    return not _group_alive(pgid), forced


def _collect_payload(path, child_json, trace_path, log_path, wall, returncode):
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
    return payload


def _run_one(index, total, path, report_dir, *, file_timeout, suite_deadline,
             case_timeout, cleanup_grace, stop_event):
    if stop_event.is_set():
        return {'file': path.name, 'index': index, 'not_run': True,
                'reason': 'interrupted'}
    remaining = suite_deadline - time.monotonic()
    if remaining <= 0:
        _say(f'[{index + 1}/{total}] {path.name} skipped: suite timeout')
        return {'file': path.name, 'index': index, 'not_run': True,
                'reason': 'suite timeout'}
    child_json = report_dir / f'{index:02d}-{path.stem}.json'
    trace_path = report_dir / f'{index:02d}-{path.stem}.bed.jsonl'
    log_path = report_dir / f'{index:02d}-{path.stem}.log'
    env = dict(os.environ)
    env['INTEGRATION_BED_TRACE'] = str(trace_path)
    env['INTEGRATION_BED_ARTIFACT_DIR'] = str(report_dir / 'bed-artifacts')
    command = [
        sys.executable, str(Path(__file__).resolve()),
        '--_run-file', str(path),
        '--_json-out', str(child_json),
        '--_verbosity', '1',
        '--timeout-case', str(case_timeout),
    ]
    limit = min(file_timeout, remaining)
    timeout_reason = 'file' if file_timeout <= remaining else 'suite'
    _say(f'[{index + 1}/{total}] {path.name} (limit {limit:.0f}s) ...')
    start = time.monotonic()
    timed_out = False
    interrupted = False
    with open(log_path, 'w', encoding='utf-8') as log:
        try:
            proc = subprocess.Popen(command, cwd=str(INTEGRATIONS), env=env,
                                    stdout=log, stderr=subprocess.STDOUT,
                                    start_new_session=True)
        except OSError as exc:
            log.write(f'failed to start runner: {exc!r}\n')
            payload = {'file': path.name, 'index': index, 'returncode': 127,
                       'log': str(log_path), 'error': f'failed to start: {exc!r}'}
            _say('    FAIL(127) spawn error')
            return payload
        pgid = proc.pid
        while True:
            if stop_event.is_set():
                interrupted = True
                clean, _forced = _terminate_proc(proc, cleanup_grace)
                returncode = proc.returncode if proc.returncode is not None else -1
                log.write(f'\n[runner] interrupted; group_killed={clean}\n')
                break
            try:
                returncode = proc.wait(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() - start >= limit:
                    timed_out = True
                    clean, _forced = _terminate_proc(proc, cleanup_grace)
                    returncode = proc.returncode if proc.returncode is not None else -1
                    log.write(f'\n[runner] {timeout_reason} timeout after {limit:.1f}s; '
                              f'group_killed={clean}\n')
                    break
    wall = time.monotonic() - start
    if _group_alive(pgid):
        deadline = time.monotonic() + cleanup_grace
        while time.monotonic() < deadline and _group_alive(pgid):
            time.sleep(0.05)
    leftovers = _group_alive(pgid)
    if leftovers:
        _terminate_proc(proc, cleanup_grace)
        leftovers = _group_alive(pgid)
    payload = _collect_payload(path, child_json, trace_path, log_path, wall, returncode)
    payload['index'] = index
    payload['timed_out'] = timed_out
    payload['timeout_limit'] = limit if timed_out else None
    payload['timeout_reason'] = timeout_reason if timed_out else None
    payload['cleanup_ok'] = not leftovers
    if leftovers and returncode == 0:
        payload['returncode'] = returncode = 1
        payload['error'] = 'leftover child processes after test file exited'
    if timed_out:
        status = f'TIMEOUT({timeout_reason},{limit:.0f}s)'
    elif interrupted:
        status = 'INTERRUPTED'
    else:
        status = 'ok' if returncode == 0 else f'FAIL({returncode})'
    _say(f'    [{index + 1}/{total}] {path.name} {status} '
         f'collected={payload.get("collected", "?")} '
         f'executed={payload.get("executed", "?")} {wall:.2f}s')
    return payload


def _run_files(files, report_dir, *, file_timeout, suite_timeout, case_timeout,
               cleanup_grace, workers):
    overall_start = time.monotonic()
    suite_deadline = overall_start + suite_timeout
    stop_event = threading.Event()
    results = {}
    interrupted = False
    futures = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for index, path in enumerate(files):
            future = pool.submit(
                _run_one, index, len(files), path, report_dir,
                file_timeout=file_timeout, suite_deadline=suite_deadline,
                case_timeout=case_timeout, cleanup_grace=cleanup_grace,
                stop_event=stop_event)
            futures[future] = index
        try:
            for future in as_completed(futures):
                index = futures[future]
                try:
                    results[index] = future.result()
                except BaseException as exc:  # noqa: BLE001 - runner must report it
                    results[index] = {
                        'file': files[index].name, 'index': index, 'returncode': 1,
                        'error': f'runner crashed: {exc!r}', 'cleanup_ok': False}
        except KeyboardInterrupt:
            interrupted = True
            stop_event.set()
            for future in futures:
                if not future.done():
                    future.cancel()
    for future, index in futures.items():
        if index in results:
            continue
        if future.cancelled():
            results[index] = {'file': files[index].name, 'index': index,
                              'not_run': True,
                              'reason': 'interrupted' if interrupted else 'not started'}
        else:
            try:
                results[index] = future.result()
            except BaseException as exc:  # noqa: BLE001
                results[index] = {
                    'file': files[index].name, 'index': index, 'returncode': 1,
                    'error': f'runner crashed: {exc!r}', 'cleanup_ok': False}
    ordered = [results[index] for index in range(len(files))]
    return ordered, time.monotonic() - overall_start, interrupted


def _summarize(files, wall, workers):
    totals = {'collected': 0, 'executed': 0, 'passed': 0, 'failed': 0,
              'error': 0, 'skipped': 0, 'unexpected_success': 0,
              'file_timeouts': 0, 'case_timeouts': 0, 'not_run': 0,
              'cleanup_failures': 0}
    tests = []
    bed_ready = []
    bed_profiles = {'default': 0, 'fast': 0}
    bed_events_by_kind = {}
    for report in files:
        if report.get('not_run'):
            totals['not_run'] += 1
            continue
        totals['collected'] += report.get('collected') or 0
        totals['executed'] += report.get('executed') or 0
        counts = report.get('counts') or {}
        totals['passed'] += counts.get('passed', 0)
        totals['failed'] += counts.get('failed', 0)
        totals['error'] += counts.get('error', 0)
        totals['skipped'] += counts.get('skipped', 0)
        totals['unexpected_success'] += counts.get('unexpected_success', 0)
        totals['case_timeouts'] += counts.get('timed_out', 0)
        if report.get('timed_out'):
            totals['file_timeouts'] += 1
        if report.get('cleanup_ok') is False:
            totals['cleanup_failures'] += 1
        for test in report.get('tests') or []:
            tests.append({**test, 'file': report.get('file')})
        for event in report.get('bed_events') or []:
            kind = event.get('event')
            bucket = bed_events_by_kind.setdefault(kind, {'count': 0, 'seconds': 0.0})
            bucket['count'] += 1
            bucket['seconds'] += event.get('elapsed') or 0.0
            if kind == 'bed_ready':
                bed_ready.append(event.get('elapsed') or 0.0)
                bed_profiles['fast' if event.get('fast') else 'default'] += 1
    tests.sort(key=lambda item: item['case_seconds'] or 0, reverse=True)
    return {
        'wall_seconds': wall,
        'workers': workers,
        'counts': totals,
        'slowest_tests': tests[:10],
        'bed_ready_seconds': bed_ready,
        'bed_profiles': bed_profiles,
        'bed_events': bed_events_by_kind,
    }


def _print_summary(run_id, suite, report_dir, summary, files):
    counts = summary['counts']
    print()
    print(f'run {run_id} suite={suite} files={len(files)} workers={summary["workers"]} '
          f'wall={summary["wall_seconds"]:.2f}s')
    print(f'collected={counts["collected"]} executed={counts["executed"]} '
          f'passed={counts["passed"]} failed={counts["failed"]} '
          f'error={counts["error"]} skipped={counts["skipped"]}')
    if (counts['file_timeouts'] or counts['case_timeouts'] or counts['not_run']
            or counts['cleanup_failures']):
        print(f'file_timeouts={counts["file_timeouts"]} '
              f'case_timeouts={counts["case_timeouts"]} '
              f'not_run={counts["not_run"]} '
              f'cleanup_failures={counts["cleanup_failures"]}')
    bed_ready = summary['bed_ready_seconds']
    if bed_ready:
        print(f'bed_ready: count={len(bed_ready)} '
              f'total={sum(bed_ready):.2f}s max={max(bed_ready):.2f}s')
        profiles = summary['bed_profiles']
        if profiles['fast']:
            print(f'bed_profiles: fast={profiles["fast"]} '
                  f'default={profiles["default"]}')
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
    report_dir = (Path(args.report_dir) if args.report_dir else REPORT_ROOT / run_id).resolve()
    report_dir.mkdir(parents=True, exist_ok=True)
    files = _suite_files(args.suite)
    if not files:
        raise SystemExit(f'no files collected for suite={args.suite}')
    if args.workers > 1:
        # Longest-expected first: file size is a cheap proxy and avoids a slow tail.
        files = sorted(files, key=lambda path: path.stat().st_size, reverse=True)
    file_timeout = args.timeout_file or FILE_TIMEOUTS[args.suite]
    suite_timeout = args.timeout_suite or SUITE_TIMEOUTS[args.suite]
    print(f'run {run_id} suite={args.suite} files={len(files)} workers={args.workers} '
          f'file_timeout={file_timeout:.0f}s suite_timeout={suite_timeout:.0f}s '
          f'report={report_dir}')
    file_reports, wall, interrupted = _run_files(
        files, report_dir, file_timeout=file_timeout, suite_timeout=suite_timeout,
        case_timeout=args.timeout_case, cleanup_grace=args.cleanup_grace,
        workers=args.workers)
    summary = _summarize(file_reports, wall, args.workers)
    report = {
        'run_id': run_id,
        'suite': args.suite,
        'started_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'python': sys.version,
        'platform': platform.platform(),
        'cpu_count': os.cpu_count(),
        'git_head': _git('rev-parse', 'HEAD'),
        'git_status': _git('status', '--porcelain').splitlines(),
        'timeouts': {'file': file_timeout, 'suite': suite_timeout,
                     'case': args.timeout_case, 'cleanup_grace': args.cleanup_grace},
        'workers': args.workers,
        'interrupted': interrupted,
        'files': file_reports,
        'summary': summary,
    }
    (report_dir / 'report.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    _print_summary(run_id, args.suite, report_dir, summary, file_reports)
    failed = interrupted or any(
        report.get('not_run') or report.get('timed_out')
        or report.get('cleanup_ok') is False
        or report.get('returncode') != 0 or not report.get('tests')
        for report in file_reports)
    if interrupted:
        return 130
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
    parser.add_argument('--workers', type=int, default=4,
                        help='parallel test-file workers (default 4; use 1 to diagnose)')
    parser.add_argument('--report-dir', default='')
    parser.add_argument('--timeout-file', type=float, default=0,
                        help='per-file hard timeout (0 = suite default)')
    parser.add_argument('--timeout-suite', type=float, default=0,
                        help='whole-suite hard timeout (0 = suite default)')
    parser.add_argument('--timeout-case', type=float, default=CASE_TIMEOUT,
                        help='per-case watchdog budget (0 disables)')
    parser.add_argument('--cleanup-grace', type=float, default=CLEANUP_GRACE,
                        help='seconds to wait after SIGTERM before SIGKILL')
    parser.add_argument('--_run-file', dest='run_file', default='')
    parser.add_argument('--_json-out', dest='json_out', default='')
    parser.add_argument('--_verbosity', type=int, default=1)
    args = parser.parse_args(argv)

    for name in ('timeout_file', 'timeout_suite', 'timeout_case', 'cleanup_grace'):
        value = getattr(args, name)
        if value < 0:
            parser.error(f'--{name.replace("_", "-")} must be >= 0')

    if args.run_file:
        return _run_file(Path(args.run_file), args.json_out, args._verbosity,
                         case_timeout=args.timeout_case)
    if args.workers < 1:
        parser.error('--workers must be >= 1')
    if args.list:
        return _list_suite(args)
    return _run_suite(args)


if __name__ == '__main__':
    sys.exit(main())
