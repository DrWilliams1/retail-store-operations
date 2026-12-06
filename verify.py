"""Run behavioral tests and save an evidence report for this exact source version."""
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
import hashlib
import json
import platform
import sys
import unittest

ROOT = Path(__file__).resolve().parent


class RecordedResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed_ids = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed_ids.append(test.id())


def main():
    suite = unittest.defaultTestLoader.discover(str(ROOT / 'tests'))
    result = unittest.TextTestRunner(verbosity=2, resultclass=RecordedResult).run(suite)
    sources = ['app.py', 'core.py', 'schema.sql', 'demo.py', 'verify.py', 'requirements.txt']
    for folder in ['templates', 'static', 'tests', 'data']:
        sources.extend(str(p.relative_to(ROOT)) for p in (ROOT / folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts)
    report = {'status': 'passed' if result.wasSuccessful() else 'failed',
              'created_utc': datetime.now(timezone.utc).isoformat(), 'python': platform.python_version(),
              'flask': version('Flask'), 'tests_run': result.testsRun, 'passed': sorted(result.passed_ids),
              'failures': [test.id() for test, _ in result.failures], 'errors': [test.id() for test, _ in result.errors],
              'skipped': [(test.id(), reason) for test, reason in result.skipped],
              'source_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in sorted(sources)},
              'scope': 'Behavioral core and Flask HTTP tests with synthetic fixtures. No availability, penetration, or production load certification.'}
    path = ROOT / 'results/test_report.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
