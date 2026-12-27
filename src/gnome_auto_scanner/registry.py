"""Discover and select pluggable scanner backends."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from importlib.metadata import EntryPoint, entry_points
from typing import Any

from gnome_auto_scanner.backend import SaneBackend
from gnome_auto_scanner.logutil import get_logger
from gnome_auto_scanner.sane import ScanError
from gnome_auto_scanner.simulate import SimulatedBackend

log = get_logger()

ENTRY_POINT_GROUP = "gnome_auto_scanner.backends"
AUTO_BACKEND = "auto"
BUILTIN_BACKENDS: dict[str, Callable[..., Any]] = {
    "sane": SaneBackend,
    "simulate": SimulatedBackend,
}
AUTO_PREFERENCE = ("sane",)


def _entry_points() -> list[EntryPoint]:
    selected = entry_points()
    if hasattr(selected, "select"):
        return list(selected.select(group=ENTRY_POINT_GROUP))
    return list(selected.get(ENTRY_POINT_GROUP, []))  # type: ignore[union-attr]


def discover_backends() -> dict[str, Callable[..., Any]]:
    """Return backend factories keyed by name.

    Built-in plugins are always present. Third-party packages can add or
    override backends by publishing ``gnome_auto_scanner.backends`` entry points.
    """
    found: dict[str, Callable[..., Any]] = dict(BUILTIN_BACKENDS)
    for entry in _entry_points():
        try:
            loaded = entry.load()
        except Exception as exc:
            log.warning("failed to load scanner backend %s: %s", entry.name, exc)
            continue
        found[entry.name] = loaded
    return found


def list_backend_names() -> list[str]:
    return sorted(discover_backends())


def create_backend(name: str, **kwargs: Any):
    factories = discover_backends()
    if name not in factories:
        known = ", ".join(sorted(factories)) or "(none)"
        raise ScanError(f"Unknown scanner backend {name!r}. Available: {known}")
    factory = factories[name]
    try:
        backend = factory(**kwargs)
    except TypeError:
        backend = factory()
    if not getattr(backend, "name", None):
        backend.name = name
    return backend


def select_backend(
    requested: str | None = None,
    *,
    simulate: bool = False,
    factories: Mapping[str, Callable[..., Any]] | None = None,
    **kwargs: Any,
):
    """Create the backend named in config, or pick one automatically."""
    if simulate:
        requested = "simulate"
    name = (requested or AUTO_BACKEND).strip().lower() or AUTO_BACKEND
    available = dict(factories) if factories is not None else discover_backends()

    if name != AUTO_BACKEND:
        if name not in available:
            known = ", ".join(sorted(available)) or "(none)"
            raise ScanError(f"Unknown scanner backend {name!r}. Available: {known}")
        return _instantiate(name, available[name], kwargs)

    for candidate in AUTO_PREFERENCE:
        factory = available.get(candidate)
        if factory is None:
            continue
        backend = _instantiate(candidate, factory, kwargs if candidate == "simulate" else {})
        if _is_available(backend):
            log.info("auto-selected scanner backend %s", candidate)
            return backend

    for candidate, factory in available.items():
        if candidate in AUTO_PREFERENCE or candidate == "simulate":
            continue
        backend = _instantiate(candidate, factory, {})
        if _is_available(backend):
            log.info("auto-selected scanner backend %s", candidate)
            return backend

    # Keep the default SANE backend even if scanimage is temporarily missing;
    # the engine already treats that as a recoverable wait/error.
    log.info("auto-selected scanner backend sane")
    return _instantiate("sane", available.get("sane", SaneBackend), {})


def _instantiate(name: str, factory: Callable[..., Any], kwargs: Mapping[str, Any]):
    try:
        backend = factory(**kwargs)
    except TypeError:
        backend = factory()
    if not getattr(backend, "name", None):
        try:
            backend.name = name
        except Exception:
            pass
    return backend


def _is_available(backend: Any) -> bool:
    checker = getattr(backend, "available", None)
    if checker is None:
        return True
    try:
        return bool(checker())
    except Exception:
        return False
