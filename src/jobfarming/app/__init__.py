"""The localhost app (docs/app/, ADR 0003): plain pages over the same data/ and modules as the CLI."""

from jobfarming.app.core import App, Request, Response

__all__ = ["App", "Request", "Response"]
