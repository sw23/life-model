================================================================================
Welcome to life-model's documentation!
================================================================================

.. include:: warning.rst

life-model is a Python package for month-step personal-finance simulation built on
Mesa agent-based modeling. It models people, families, jobs, accounts, homes,
insurance and taxes over time. See :doc:`features` for everything it covers.

Agents and scripts drive the model from a household spec with the ``life-model`` command line,
the ``life_model.run`` / ``validate`` / ``explain`` / ``compare`` functions, or the optional MCP
server; start with :doc:`modeling-a-household` and :doc:`cli`. Contributors and coding agents:
see `AGENTS.md <https://github.com/sw23/life-model/blob/main/AGENTS.md>`_.

.. toctree::
   :maxdepth: 2

   Installation instructions <install.rst>
   What life-model covers <features.md>
   Modeling a household <modeling-a-household.md>
   Command line, Python functions and MCP <cli.md>
   Household spec <household-spec.md>
   Units and conventions <units-and-conventions.md>
   Countries and tax systems <countries.md>
   Moving between countries <moving-between-countries.md>
   Constructor cheat sheet <constructor-cheatsheet.md>
   Outputs glossary <outputs.md>
   Checking the model: reconciliation, goldens, invariants, backtests <reconciliation.md>
   Backtest example 2020-2025 <backtest-2020-2025.md>
   Configuration <configuration.md>
   Interactive dashboard <dashboard.md>
   Migrating household specs <migrating-specs.md>
   Upgrading <upgrading.md>
   API documentation <apidoc.rst>
   License <license.rst>

.. toctree::
   :maxdepth: 1
   :caption: Agent skills

   model-household (Claude Code skill) <agent-skills/model-household/SKILL.md>

Indices and tables
==================

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`
