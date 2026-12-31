# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Rebuilding the records of a saved result (:meth:`life_model.results.RunResult.load`)."""

from collections.abc import Mapping
from dataclasses import fields
from typing import Any

__all__ = ["LaterVersionError", "rebuild"]


class LaterVersionError(ValueError):
    """A saved result that a later version of life-model wrote, with something this one does not know."""


def rebuild[T](cls: type[T], data: Mapping[str, Any]) -> T:
    """The dataclass ``cls`` with the saved fields ``data``. A field it does not have is one that a later version added
    (:class:`LaterVersionError`)."""
    unknown = sorted(data.keys() - {field.name for field in fields(cls)})  # type: ignore[arg-type]
    if unknown:
        names = ", ".join(map(repr, unknown))
        raise LaterVersionError(
            f"this result was written by a later version of life-model: its {cls.__name__} has {names}, which this version "
            "does not know. Upgrade life-model to read it."
        )
    return cls(**data)
