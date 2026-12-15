"""Ready-file announcements used by the port-0 integration bed."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from meeting_shared.ready import write_ready


class ReadyFileTests(unittest.TestCase):
    def test_writes_pid_address_and_extra_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'nested' / 'auth.ready'
            write_ready(path, 'auth', '127.0.0.1', 54321,
                        api={'host': '127.0.0.1', 'port': 54321})
            data = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(data['service'], 'auth')
            self.assertEqual(data['pid'], os.getpid())
            self.assertEqual(data['host'], '127.0.0.1')
            self.assertEqual(data['port'], 54321)
            self.assertEqual(data['api']['port'], 54321)
            self.assertEqual(
                [item.name for item in path.parent.iterdir()], [path.name])

    def test_none_path_is_a_noop(self):
        write_ready(None, 'auth', '127.0.0.1', 1)


if __name__ == '__main__':
    unittest.main()
