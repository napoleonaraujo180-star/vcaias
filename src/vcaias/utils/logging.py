"""Structured logging setup for VCAIAS."""

import logging
import sys


def setup_logging(verbose: bool = False) -> logging.Logger:
    """Configure and return the VCAIAS root logger."""
    logger = logging.getLogger("vcaias")

    if logger.handlers:
        return logger

    level = logging.DEBUG if verbose else logging.INFO
    logger.setLevel(level)

    handler = logging.StreamHandler(sys.stderr)
    handler.setLevel(level)

    fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    if verbose:
        fmt = "%(asctime)s [%(levelname)s] %(name)s (%(filename)s:%(lineno)d): %(message)s"

    handler.setFormatter(logging.Formatter(fmt, datefmt="%H:%M:%S"))
    logger.addHandler(handler)

    return logger


def get_logger(name: str) -> logging.Logger:
    """Get a child logger under the vcaias namespace."""
    return logging.getLogger(f"vcaias.{name}")
