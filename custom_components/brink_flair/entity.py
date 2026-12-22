"""Shared entity base classes for Brink Flair."""
from __future__ import annotations

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import BrinkFlairCoordinator


class BrinkFlairControlEntity(CoordinatorEntity[BrinkFlairCoordinator]):
    """A control or setting: unavailable while HA control is off."""

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.ha_control
