"""Atomic ready-file announcements for services started on port 0."""
import json
import os
import tempfile


def write_ready(path, service, host, port, **extra):
    if path is None:
        return
    target = os.path.abspath(path)
    directory = os.path.dirname(target) or '.'
    os.makedirs(directory, exist_ok=True)
    payload = {'service': service, 'pid': os.getpid(),
               'host': host, 'port': int(port)}
    payload.update(extra)
    descriptor, temporary = tempfile.mkstemp(prefix='.ready-', dir=directory)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
            json.dump(payload, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        try:
            os.unlink(temporary)
        except OSError:
            pass
