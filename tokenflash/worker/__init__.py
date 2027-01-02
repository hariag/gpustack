"""Import the worker process lazily so offline tools stay lightweight."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .worker import Worker

__all__ = ["Worker"]


def __getattr__(name: str):
    if name == "Worker":
        from .worker import Worker

        globals()[name] = Worker
        return Worker
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
