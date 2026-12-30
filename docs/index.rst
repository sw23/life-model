==========
life-model
==========

**Simulate and visualize how life events impact financial growth.**

life-model simulates a household's finances month by month: people, jobs, accounts, insurance, debt,
housing and taxes. Describe a household, run it, then change one thing at a time to see how it affects
the outcome. Use it in your browser, or as a Python package with a command line. It is built on the
`Mesa <https://mesa.readthedocs.io/>`_ agent-based modeling framework.

.. container:: buttons

   .. button-link:: https://sw23.github.io/life-model/
      :color: primary

      Open the web app

   .. button-ref:: quickstart
      :ref-type: doc
      :color: primary
      :outline:

      Use the Python package

.. admonition:: Beta software
   :class: warning

   life-model has not reached a stable version. Interfaces can change before 1.0, and results can be
   wrong. :doc:`upgrading` lists what each release changed, and problems are tracked in the
   `issue tracker <https://github.com/sw23/life-model/issues>`_.

The web app
===========

The `web app <https://sw23.github.io/life-model/>`_ builds a household in a form and simulates it in your
browser, with nothing to install. The household stays on your computer.

.. image:: ../img/web-app.png
   :alt: The web app, with a household's form beside charts of its net worth, income and costs
   :target: https://sw23.github.io/life-model/

:doc:`web-app` explains the form and the results, and how to try a change.

A first run with the package
============================

.. code-block:: bash

   pip install life-model
   life-model run --example married_homeowners --seed 1

This simulates one of the example households that come with the package, and prints a row per year,
then a summary (shortened here):

.. code-block:: text

   Year    Income    Taxes  Spending  Housing  Bank Balance      Debt   Net Worth
   2026  $116,800  $17,633   $36,140  $22,848       $81,117  $241,170    $544,171
   2027  $124,445  $19,239   $37,580  $23,154       $95,463  $228,339    $632,676
   2028  $127,158  $19,591   $39,087  $23,473      $104,794  $214,842    $726,009
   ...

   Married homeowners: 2026-2072, seed 1, nominal dollars
   final net worth (2072): $6,749,525
   shortfall years (bills carried as debt): none

The :doc:`quickstart` goes on from here: edit the household, explain a year, and compare a decision.

Where to go next
================

.. grid:: 1 2 2 2
   :gutter: 3
   :padding: 0

   .. grid-item-card:: Model your own household
      :link: modeling-a-household
      :link-type: doc

      The whole workflow, from bank statements and pay stubs to results.

   .. grid-item-card:: See what is covered
      :link: features
      :link-type: doc

      The accounts, taxes, insurance, debts and life events the model knows.

   .. grid-item-card:: Look up a field
      :link: household-spec
      :link-type: doc

      Every field of the household file, with its unit and default.

   .. grid-item-card:: Use the command line, Python or MCP
      :link: cli
      :link-type: doc

      Every command and flag, the matching functions, and the server for AI agents.

   .. grid-item-card:: Change the assumptions
      :link: configuration
      :link-type: doc

      Tax constants, scenarios, inflation, returns and Monte Carlo studies.

   .. grid-item-card:: Check the results
      :link: reconciliation
      :link-type: doc

      Compare a simulated year with a filed return, and see how the model is tested.

Help and contributing
=====================

Report a bug or ask a question in the `issue tracker <https://github.com/sw23/life-model/issues>`_. Leave real
household data out of it: reproduce the problem with one of the example households if you can.

Contributions are welcome. `CONTRIBUTING.md <https://github.com/sw23/life-model/blob/main/CONTRIBUTING.md>`_
covers the development setup, and `AGENTS.md <https://github.com/sw23/life-model/blob/main/AGENTS.md>`_ the
architecture and conventions, for people and coding agents alike.

Citing life-model
=================

If you use life-model in your research, please cite it with the version you ran, which
``life-model --version`` prints:

.. code-block:: bibtex

   @software{life_model,
     author = {Spencer Williams},
     title = {life-model: Personal Finance Simulation Framework},
     url = {https://github.com/sw23/life-model},
     version = {<the version you ran>},
     year = 2026
   }

.. toctree::
   :hidden:
   :caption: Getting started

   Using the web app <web-app>
   Installation <install>
   Quickstart <quickstart>
   What life-model covers <features>

.. toctree::
   :hidden:
   :caption: Guides

   Modeling a household <modeling-a-household>
   Configuration and scenarios <configuration>
   Checking the model <reconciliation>
   Backtest example 2020-2025 <backtest-2020-2025>
   Claude Code skill <agent-skills/model-household/SKILL>

.. toctree::
   :hidden:
   :caption: Reference

   Command line, Python and MCP <cli>
   Household spec <household-spec>
   Units and conventions <units-and-conventions>
   Outputs glossary <outputs>
   Constructor cheat sheet <constructor-cheatsheet>
   Python API <apidoc>

.. toctree::
   :hidden:
   :caption: Countries

   Countries and tax systems <countries>
   Moving between countries <moving-between-countries>

.. toctree::
   :hidden:
   :caption: Project

   Upgrading <upgrading>
   Migrating household specs <migrating-specs>
   Migrating Python code <migrating-python>
   Contributing <https://github.com/sw23/life-model/blob/main/CONTRIBUTING.md>
   License <license>
