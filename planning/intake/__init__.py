# Copyright 2026 Spencer Williams
#
# Use of this source code is governed by an MIT license:
# https://github.com/sw23/life-model/blob/main/LICENSE

"""From a plain-language description to a household spec, and to advice: ``python -m planning.intake FILE``.

* :mod:`planning.intake.session`: the whole session, from the description to the adviser's report.
* :mod:`planning.intake.form`: :class:`~planning.intake.form.IntakeForm` (every fact a person states about their
  household, every field optional) and :func:`~planning.intake.form.form_to_spec` (the spec, the required fields that are
  missing and the assumptions made for what was not stated).
* :mod:`planning.intake.extractors` and :mod:`planning.intake.model_extractor`: what reads the description, by patterns or
  with a local language model (:mod:`planning.intake.adapter` loads the fine-tuned one).
* :mod:`planning.intake.review`: what a person is asked to confirm.

How they are scored and trained is :mod:`planning.lab.intake`.
"""
