# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""Alias modules: an old import path that is the module at a new path.

A module that lives at a new path keeps its old path as an *alias module*, a file that holds only a docstring and
one call::

    \"\"\"``life_model.people.mortality`` is :mod:`life_model.countries.us.mortality` (the same module).\"\"\"

    from .._aliases import alias_module

    alias_module(__name__, "life_model.countries.us.mortality")

:func:`alias_module` imports the new module and puts that module object into ``sys.modules`` under the old name,
so ``import`` and ``from ... import`` of the old path give the same module: its private names, its module-level
state, ``is`` identity and ``unittest.mock.patch("<old path>.name")`` (which patches the one module) all hold.

**Deprecation.** :data:`DEPRECATED_IN` is the switch: None (the default) imports every alias silently; a release
string makes each alias module warn with a ``DeprecationWarning`` the first time it is imported, naming the new
path. An alias module may pass its own ``deprecated_in=`` to override the switch.
"""

import importlib
import sys
import warnings
from types import ModuleType

__all__ = ["ALIASES", "DEPRECATED_IN", "alias_module"]

#: The release from which every alias module warns when imported (None: no warning).
DEPRECATED_IN: str | None = None

#: The alias modules imported so far: ``{old path: new path}``.
ALIASES: dict[str, str] = {}


def alias_module(old: str, new: str, *, deprecated_in: str | None = None) -> ModuleType:
    """Make the import path ``old`` the module at ``new`` (the same module object) and return it.

    Called from the module at ``old`` with its ``__name__``. Warns with a ``DeprecationWarning`` naming ``new`` when
    ``deprecated_in`` (else :data:`DEPRECATED_IN`) is set.
    """
    module = importlib.import_module(new)
    since = deprecated_in if deprecated_in is not None else DEPRECATED_IN
    if since is not None:
        warnings.warn(
            f"{old} is deprecated since {since}; import {new} instead",
            DeprecationWarning,
            stacklevel=3,
        )
    ALIASES[old] = new
    sys.modules[old] = module
    parent, _, name = old.rpartition(".")
    if parent in sys.modules:
        setattr(sys.modules[parent], name, module)
    return module
