"""Core layer: configuration, events, logging and assistant orchestration.

Must remain independent of PySide6 so a future FastAPI backend can reuse it.
Stage 3 provides :class:`app.core.assistant.Assistant`, plain-Python events and
the :func:`app.core.bootstrap.create_assistant` factory.
"""
