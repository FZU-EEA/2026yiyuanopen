"""Smart home backend service.

Phase A: in-memory state store with JSON persistence and a REST + WS API.
Phase B (planned): swap InMemoryDriver for MqttDriver / HassDriver / etc
without changing the API surface.
"""
__version__ = "0.1.0"
