"""Structured logging configuration compatible with SightQA's log analyzer."""

from __future__ import annotations

import logging

from sightqa.core.config import settings

LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"


def setup_logging() -> None:
    """Configure root logging with SightQA's pipe-delimited format."""
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    logging.basicConfig(level=level, format=LOG_FORMAT, force=True)
