"""Structural boundaries behind the T39 "logic aggregation" acceptance.

The HTTP-facing ``api`` module is the composition root: nothing else may
import it, so use cases never call back into API privates. Identity judgment
and application services receive data instead of running SQL themselves.
"""
import ast
import unittest
from pathlib import Path

import advisor

SRC = Path(advisor.__file__).parent
DATA_ONLY = ('meeting_identity.py', 'session_creation.py', 'supervisor_mode.py')


def imports(module):
    tree = ast.parse((SRC / module).read_text())
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module:
            found.add(node.module.split('.')[0])
    return found


class ModuleBoundaryTests(unittest.TestCase):
    def test_only_the_cli_entry_point_imports_the_http_module(self):
        offenders = sorted(path.name for path in SRC.glob('*.py')
                           if path.name not in ('api.py', '__main__.py')
                           and 'api' in imports(path.name))
        self.assertEqual(offenders, [])

    def test_creation_and_identity_modules_do_not_run_sql(self):
        for module in DATA_ONLY:
            tree = ast.parse((SRC / module).read_text())
            sql_calls = [node.lineno for node in ast.walk(tree)
                         if isinstance(node, ast.Call)
                         and isinstance(node.func, ast.Attribute)
                         and node.func.attr in ('execute', 'executemany', 'executescript')]
            self.assertEqual(sql_calls, [], module)

    def test_supervisor_use_case_receives_the_creation_service_by_injection(self):
        api_imports = imports('api.py')
        self.assertTrue({'session_creation', 'supervisor_mode'} <= api_imports)
        self.assertEqual(imports('supervisor_mode.py'), {'errors', 'auth_client'})

    def test_contract_errors_live_outside_the_http_module(self):
        errors = ast.parse((SRC / 'errors.py').read_text())
        names = {node.name for node in errors.body if isinstance(node, ast.ClassDef)}
        self.assertTrue({'ApiError', 'CalendarError', 'StateError'} <= names)
        self.assertIn('errors', imports('calendar.py'))
