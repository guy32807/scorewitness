"""What a server starts: `uvicorn scorewitness.entrypoints.http.server:app`. Vercel finds it through pyproject.toml."""

from ...bootstrap import Settings, build
from .app import create_app, serve_web
from .telemetry import log_as_json

log_as_json()
settings = Settings()
app = create_app(build(settings))
if settings.web:
    serve_web(app, str(settings.web))
