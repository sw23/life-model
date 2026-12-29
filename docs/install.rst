============
Installation
============

The `web app <https://sw23.github.io/life-model/>`_ needs no installation. This page is for using life-model from
the command line or Python.

The package needs Python 3.12 or newer. Install the latest release from PyPI:

.. code-block:: bash

    pip install life-model

Check that it works:

.. code-block:: bash

    life-model --version
    life-model examples

The second command lists the example households and the scenarios that come with the package. The
:doc:`quickstart` runs one of them.

Optional features
=================

.. list-table::
   :header-rows: 1

   * - Install
     - Adds
   * - ``pip install 'life-model[mcp]'``
     - The MCP server for Claude Code and other clients (:doc:`cli`)
   * - ``pip install 'life-model[parquet]'``
     - Parquet output (JSON and CSV need nothing extra)

The development version
=======================

The ``latest`` version of this documentation follows the ``main`` branch, so it can describe changes that are
not on PyPI yet. To use them before the next release:

.. code-block:: bash

    pip install git+https://github.com/sw23/life-model.git

:doc:`upgrading` lists what each release changes.

From a clone
============

To work on life-model itself, make an editable install with the development dependencies:

.. code-block:: bash

    git clone https://github.com/sw23/life-model.git
    cd life-model
    pip install -e . -r requirements.txt -r requirements-dev.txt

`CONTRIBUTING.md <https://github.com/sw23/life-model/blob/main/CONTRIBUTING.md>`_ covers the tests and checks.
