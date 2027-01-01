"""
Coordination module for TokenFlash.

This module provides coordination capabilities for server instances.
Ships with a local implementation for single-node deployments; plugins
can register alternative implementations (e.g. distributed coordinators
for multi-instance deployments).

Usage:
    from tokenflash.server.coordinator import Coordinator, LocalCoordinator, Event

    # Single node mode (default)
    coordinator = LocalCoordinator(config)
    await coordinator.start()

    # Plugins may contribute distributed implementations via
    # the plugin system.
"""

from tokenflash.server.coordinator.base import Coordinator, Event, EventType
from tokenflash.server.coordinator.local import LocalCoordinator

__all__ = [
    'Coordinator',
    'Event',
    'EventType',
    'LocalCoordinator',
]
