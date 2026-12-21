"""Poll GPON status from a HALNy optical network terminal."""

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import AuthenticationError, GponStatus, HalnyClient, HalnyError
from .const import DOMAIN, MODEL

_LOGGER = logging.getLogger(__name__)
_PLATFORMS = [Platform.SENSOR, Platform.BUTTON]


class HalnyCoordinator(DataUpdateCoordinator[GponStatus]):
    """Share one status read across all entities."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Set up polling for the configured ONT."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=1),
            always_update=False,
        )
        self.client = HalnyClient(
            entry.data[CONF_HOST], entry.data[CONF_USERNAME], entry.data[CONF_PASSWORD]
        )
        self.device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            manufacturer="HALNy Networks",
            model=MODEL,
            name=f"HALNy {MODEL}",
            configuration_url=self.client.base_url,
        )

    async def _async_update_data(self) -> GponStatus:
        """Read the device in the executor."""
        try:
            return await self.hass.async_add_executor_job(self.client.fetch)
        except AuthenticationError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except HalnyError as err:
            raise UpdateFailed(str(err)) from err


type HalnyConfigEntry = ConfigEntry[HalnyCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: HalnyConfigEntry) -> bool:
    """Set up the ONT from a UI config entry."""
    coordinator = HalnyCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HalnyConfigEntry) -> bool:
    """Unload the GPON entities."""
    return await hass.config_entries.async_unload_platforms(entry, _PLATFORMS)
