"""Reboot the HALNy ONT."""

import asyncio

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import HalnyConfigEntry


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HalnyConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the reboot button to the ONT device."""
    async_add_entities([HalnyRebootButton(entry)])


class HalnyRebootButton(ButtonEntity):
    """Run the same reboot action as the Device Management page."""

    _attr_device_class = ButtonDeviceClass.RESTART
    _attr_entity_category = EntityCategory.CONFIG
    _attr_has_entity_name = True
    _attr_translation_key = "reboot"

    def __init__(self, entry: HalnyConfigEntry) -> None:
        """Share the ONT client while staying available during polling failures."""
        coordinator = entry.runtime_data
        self._client = coordinator.client
        self._attr_device_info = coordinator.device_info
        self._attr_unique_id = f"{entry.entry_id}_reboot"
        self._press_lock = asyncio.Lock()

    async def async_press(self) -> None:
        """Request one reboot and surface any failure to Home Assistant."""
        if self._press_lock.locked():
            raise HomeAssistantError("A HALNy reboot request is already in progress")
        async with self._press_lock:
            try:
                await self.hass.async_add_executor_job(self._client.reboot)
            except HalnyError as err:
                raise HomeAssistantError(str(err)) from err
