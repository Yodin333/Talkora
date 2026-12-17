"""Desktop interface layer (PySide6). UI shell from Stage 2, live engine bridge in Stage 3.

The interface talks to core services through :class:`app.interface.bridge.EngineBridge`
(queued signals/events) and must never contain AI, audio or database logic
directly.
"""
