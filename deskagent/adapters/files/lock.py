"""One process at a time in a run folder. Two would each start calls the other had started."""

import fcntl
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from deskagent.ports import RunFolderError


@contextmanager
def run_lock(folder: Path, *, create: bool = False) -> Iterator[None]:
    """Locks the folder itself, so no file is left behind. A crash frees it."""
    try:
        if create:
            folder.mkdir(parents=True, exist_ok=True)
        held = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        raise RunFolderError("the run folder is missing or cannot be opened") from None
    try:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RunFolderError("another run is using the run folder") from None
        except OSError:
            raise RunFolderError("the run folder cannot be locked") from None
        yield
    finally:
        os.close(held)
