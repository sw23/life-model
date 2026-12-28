# Configuration file for the Sphinx documentation builder.
#
# For the full list of built-in configuration values, see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

import os
import sys
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version

# Make the package importable for autodoc (src layout).
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

# -- Project information -----------------------------------------------------

project = "life-model"
author = "Spencer Williams"
copyright = f"2022-2026, {author}"

try:
    release = _pkg_version("life-model")
except PackageNotFoundError:  # source checkout without an installed distribution
    release = "0.0.0+dev"
version = ".".join(release.split(".")[:2])

# -- General configuration ---------------------------------------------------

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.autosummary",
    "sphinx.ext.napoleon",  # Google-style docstrings
    "sphinx.ext.viewcode",
    "sphinx.ext.intersphinx",
    "myst_parser",
]

autosummary_generate = True


def _alias_modules() -> list[str]:
    """The alias modules (an old import path that is the module at a new path, ``life_model._aliases``): the API
    reference documents each module once, under its own path."""
    src = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
    found = []
    for folder, _, files in os.walk(os.path.join(src, "life_model")):
        for name in files:
            path = os.path.join(folder, name)
            if not name.endswith(".py") or name == "_aliases.py":
                continue
            with open(path, encoding="utf-8") as handle:
                if "\nalias_module(__name__, " not in handle.read():
                    continue
            parts = os.path.relpath(path, src)[: -len(".py")].split(os.sep)
            found.append(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return sorted(found)


# Read by the autosummary module template, which leaves the alias modules out.
autosummary_context = {"alias_modules": _alias_modules()}
autodoc_default_options = {
    "members": True,
    "undoc-members": True,
    "show-inheritance": True,
}
autodoc_typehints = "description"

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
}

# Slug anchors for level-1/2 headings, so the generated household-spec reference can link between its
# model sections (e.g. [Meta](#meta)).
myst_heading_anchors = 2

source_suffix = {
    ".rst": "restructuredtext",
    ".md": "markdown",
}

master_doc = "index"
language = "en"
templates_path = ["_templates"]
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]

# The package intentionally re-exports its public API at the top level
# (e.g. ``life_model.Person`` and ``life_model.people.person.Person``), which
# makes some docstring type cross-references ambiguous. Suppress those rather
# than littering docstrings with fully-qualified names.
suppress_warnings = ["ref.python"]

# -- Options for HTML output -------------------------------------------------

html_theme = "furo"
# The canonical address of the version being built, set by Read the Docs; empty in other builds.
html_baseurl = os.environ.get("READTHEDOCS_CANONICAL_URL", "")
html_static_path = ["_static"]
