"""Backward-compatible alias for the acquisition-agent command."""

from core.management.commands.run_acquisition_agent import Command, _acquisition_fingerprint

__all__ = ["Command", "_acquisition_fingerprint"]
