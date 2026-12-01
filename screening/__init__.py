"""Independent literature screening and deduplication utilities for MIRIPS.

This package is deliberately isolated from :mod:`mirips` scoring code.  It
handles bibliographic imports, deduplication and human screening only.
"""

from .bibliography import BibliographicRecord, load_records, normalize_doi

__all__ = ["BibliographicRecord", "load_records", "normalize_doi"]

__version__ = "1.0.0"
