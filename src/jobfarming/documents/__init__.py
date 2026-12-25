"""Checking and rendering what Claude writes: the trace checker every line about the user passes (`trace`), the fit report
(`fit`), the prep document and mock summary (`coaching`), and the renderer that turns a checked document into the page,
letter or text the user delivers (`render`). PDFs are printed by `jobfarming.pdf`, which setup also uses.

What other features use is exported here."""

from jobfarming.documents.trace import check_source, has_count

__all__ = ["check_source", "has_count"]
