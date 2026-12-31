# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Interrupts (Ctrl-C) that cannot be lost.

Python's own SIGINT handler raises ``KeyboardInterrupt`` wherever the main thread is. In a finalizer, a weak reference's
callback or a garbage-collection callback an exception cannot propagate: Python reports it as "Exception ignored in" and
goes on, and the interrupt is lost. Compiled code can also raise an error of its own in the interrupt's place: pydantic
makes a ``PydanticSerializationError`` of whatever a serializer function raises. Inside :func:`kept` the interrupt is also
remembered: what runs long calls :func:`check` where it can stop (the month loop of a run, and a Monte Carlo study between
its trials and while it waits for its worker processes), and an error that leaves the block after an interrupt is the
interrupt. Outside :func:`kept`, :func:`check` does nothing.
"""

import contextlib
import signal
import sys
import threading
from collections.abc import Iterator
from typing import Any

#: Whether an interrupt came since the outermost :func:`kept` block began.
_interrupted = False


def _raise(number: int, frame: Any) -> None:
    global _interrupted
    _interrupted = True
    signal.default_int_handler(number, frame)


def check() -> None:
    """Raise ``KeyboardInterrupt`` if an interrupt came inside the current :func:`kept` block and the exception it
    raised did not end the work. Only the main thread, which interrupts go to, is ended."""
    if _interrupted and threading.current_thread() is threading.main_thread():
        raise KeyboardInterrupt


@contextlib.contextmanager
def kept() -> Iterator[None]:
    """Remember an interrupt that comes inside the block, for :func:`check` and for the end of the block, which raises
    ``KeyboardInterrupt`` for one that was lost, also when the block ends with another error (its ``__cause__``). Every
    interrupt still raises at once where it can. The record is the block's: it starts empty, and nothing clears it before
    the block ends, so an interrupt always ends the block and never touches an error of a later one.

    It replaces only Python's own SIGINT handler, in the main thread, and puts it back: where interrupts are ignored (a
    background job) or handled another way, and in any other thread, the block changes nothing.
    """
    global _interrupted
    if (
        threading.current_thread() is not threading.main_thread()
        or signal.getsignal(signal.SIGINT) is not signal.default_int_handler
    ):
        yield
        return
    report = sys.unraisablehook

    def report_others(unraisable: Any) -> None:
        if not (_interrupted and issubclass(unraisable.exc_type, KeyboardInterrupt)):
            report(unraisable)

    _interrupted = False
    try:
        sys.unraisablehook = report_others
        signal.signal(signal.SIGINT, _raise)
        yield
    except KeyboardInterrupt:
        raise
    except BaseException as error:
        if _interrupted:
            raise KeyboardInterrupt from error
        raise
    finally:
        signal.signal(signal.SIGINT, signal.default_int_handler)
        sys.unraisablehook = report
        lost, _interrupted = _interrupted, False
    if lost:
        raise KeyboardInterrupt
