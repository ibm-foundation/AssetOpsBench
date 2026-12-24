"""Adapters for public models that sktime 1.2.0 has no wrapper for.

Each adapter follows the sktime (or scikit-learn) interface the recipe engine already uses,
imports its model package lazily, and loads weights from a local directory. None of them
trains. An adapter existing here is not evidence that a model works: the catalogue marks
these models experimental until runtime/tsfm/preflight.py has passed on the target image.
"""
