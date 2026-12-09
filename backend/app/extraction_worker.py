"""Reading untrusted files in a separate process (design doc section 10: "run PyMuPDF and OCR in a restricted worker process").

Only the risky part runs here: opening the PDF/image, rendering pages and OCR. Turning the text into fields (plain regex) and the
model call stay in the API process. If a malformed file crashes the parser, hangs it or eats memory, only a worker dies: the
API answers "could not be read, enter it by hand", the worker is replaced, and the next upload works.

EXTRACTION_ISOLATION=process turns it on (the default in production); "inline" (default in development and tests) reads in-process,
which lets tests plug in a fake OCR engine."""
import logging
import sys
import threading
from concurrent.futures import ProcessPoolExecutor, TimeoutError as FutureTimeout
from concurrent.futures.process import BrokenProcessPool
from multiprocessing import get_context
from typing import Any

from .config import settings

log = logging.getLogger("extraction")


class WorkerFailed(Exception):
    """The worker timed out or died. The file stays stored; a person types the fields in."""


# ---- runs in the worker process ---------------------------------------------------------------------------------------

_engine = None


def _init_worker() -> None:
    global _engine
    if sys.platform != "win32" and settings.extraction_memory_mb > 0:  # a runaway parser cannot take the whole machine
        import resource

        cap = settings.extraction_memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    from .ocr import get_ocr_engine

    _engine = get_ocr_engine()  # loads the OCR model once per worker, not once per file


def _read(data: bytes, ext: str) -> list[dict[str, Any]]:
    from .extraction import read_pages

    return read_pages(data, ext, _engine)


# ---- runs in the API process ------------------------------------------------------------------------------------------

_pool: ProcessPoolExecutor | None = None
_lock = threading.Lock()


def _get_pool() -> ProcessPoolExecutor:
    global _pool
    with _lock:
        if _pool is None:
            _pool = ProcessPoolExecutor(max_workers=max(1, settings.ocr_max_concurrent), mp_context=get_context("spawn"),
                                        initializer=_init_worker, max_tasks_per_child=50)  # recycle workers so a slow leak cannot grow forever
        return _pool


def _discard_pool(kill: bool) -> None:
    global _pool
    with _lock:
        pool, _pool = _pool, None
    if pool is None:
        return
    if kill:  # a hung worker cannot be asked to stop: end the processes
        for p in list(getattr(pool, "_processes", {}).values()):
            try:
                p.kill()
            except Exception:
                pass
    pool.shutdown(wait=False, cancel_futures=True)


def read_pages_isolated(data: bytes, ext: str) -> list[dict[str, Any]]:
    """Same result as extraction.read_pages, computed in a worker process. Raises WorkerFailed on timeout/crash;
    an ordinary parse error (corrupt file) is raised as that error, exactly as it would be in-process."""
    for attempt in (1, 2):
        try:
            return _get_pool().submit(_read, data, ext).result(timeout=settings.extraction_timeout_seconds)
        except FutureTimeout:
            _discard_pool(kill=True)
            raise WorkerFailed(f"reading the file took longer than {settings.extraction_timeout_seconds:g}s") from None
        except BrokenProcessPool:  # a worker died (crash, killed, out of memory)
            _discard_pool(kill=True)
            if attempt == 2:
                raise WorkerFailed("the file reader crashed on this file") from None
            # a worker that died for an unrelated reason (e.g. recycled) deserves one fresh try
    raise WorkerFailed("unreachable")


def shutdown() -> None:
    _discard_pool(kill=True)
