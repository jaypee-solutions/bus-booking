"""One service process or one offline deployment operation per local volume."""

import fcntl

from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def offline(data_dir: Path) -> Generator[None]:
    with (data_dir / '.service.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError('Installation in use') from error
        yield
