"""Observatory API.

FastAPI routers for Observatory backend functionality.
These replace the TanStack Start server functions and enable
Observatory to run as a pure SPA with a Python backend.

This package provides the provider-neutral Observatory API.

The ``/api/observatory`` routes were removed in 0.20.0 (ADR 0053 decision 3).
The ``/api/v1`` routers in ``phlo_api.api`` reuse the read models and helpers
kept here.
"""
