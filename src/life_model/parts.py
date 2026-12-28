# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""What an agent that holds parts shares: :class:`PartAttribute`, a part's attribute read on the agent that holds it."""

from typing import Any

__all__ = ["PartAttribute"]


class PartAttribute:
    """An attribute (or method) of an agent that one of its parts holds: ``term_months = PartAttribute("repayment")``
    reads and sets ``debt.repayment.term_months``. ``name`` is the part's name for it, when it differs."""

    def __init__(self, part: str, name: str = ""):
        self.part = part
        self.name = name

    def __set_name__(self, owner: type, name: str) -> None:
        self.name = self.name or name
        self.__doc__ = f"``{self.part}.{self.name}``."

    def __get__(self, holder: Any, owner: type | None = None) -> Any:
        return self if holder is None else getattr(getattr(holder, self.part), self.name)

    def __set__(self, holder: Any, value: Any) -> None:
        setattr(getattr(holder, self.part), self.name, value)
