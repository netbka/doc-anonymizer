"""PDF true-redaction pipeline (parallel to :mod:`src.docx`).

Only PDF-specific I/O and redaction mechanics live here; entity detection goes
through the shared :class:`src.anonymization.presidio_engine.DetectionEngine`.
"""
