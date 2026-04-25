"""Plugin discovery via importlib.metadata entry points.

Installed packages that want to provide VCAIAS plugins declare them in
their ``pyproject.toml``::

    [project.entry-points."vcaias.plugins"]
    my-plugin = "my_package:MyPlugin"

Calling :func:`discover_plugins` returns all loadable ``VcaiasPlugin``
subclasses found under the ``vcaias.plugins`` entry-point group.
"""

from __future__ import annotations

import importlib.metadata

from vcaias.plugins.interface import VcaiasPlugin
from vcaias.utils.logging import get_logger

logger = get_logger("plugins.loader")

_ENTRY_POINT_GROUP = "vcaias.plugins"


def discover_plugins() -> list[type[VcaiasPlugin]]:
    """Return all VcaiasPlugin subclasses registered in installed packages.

    Entry points that fail to load, or that do not resolve to a
    VcaiasPlugin subclass, are logged as warnings and skipped.
    """
    found: list[type[VcaiasPlugin]] = []

    try:
        eps = importlib.metadata.entry_points(group=_ENTRY_POINT_GROUP)
    except Exception as exc:
        logger.debug("Could not query '%s' entry points: %s", _ENTRY_POINT_GROUP, exc)
        return found

    for ep in eps:
        cls = _load_entry_point(ep)
        if cls is not None:
            found.append(cls)
            logger.debug("Discovered plugin '%s' -> %s", ep.name, cls.__qualname__)

    if not found:
        logger.debug("No plugins discovered in '%s' group", _ENTRY_POINT_GROUP)

    return found


def _load_entry_point(ep: importlib.metadata.EntryPoint) -> type[VcaiasPlugin] | None:
    try:
        obj = ep.load()
    except Exception as exc:
        logger.warning("Could not load plugin entry point '%s': %s", ep.name, exc)
        return None

    if not isinstance(obj, type):
        logger.warning(
            "Entry point '%s' resolved to a non-class object (%r), skipping",
            ep.name,
            type(obj).__name__,
        )
        return None

    if not issubclass(obj, VcaiasPlugin):
        logger.warning(
            "Entry point '%s' resolved to %s which is not a VcaiasPlugin subclass, skipping",
            ep.name,
            obj.__qualname__,
        )
        return None

    return obj
