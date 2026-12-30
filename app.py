"""Vercel looks for the app in a file at the top. The app itself is in src/scorewitness/entrypoints/http/server.py."""

from scorewitness.entrypoints.http.server import app

__all__ = ["app"]
