"""Offline dataset preparation pipeline for CivicSignal AI (Issue #19).

This package stays strictly outside the FastAPI serving application (`ai-service/app`)
and never imports serving dependencies or database drivers.
"""

from __future__ import annotations

__all__ = ["__version__", "SCHEMA_VERSION"]

__version__ = "0.1.0"
SCHEMA_VERSION = "1.0.0"
