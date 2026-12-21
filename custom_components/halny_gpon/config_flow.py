"""Configure the HALNy ONT and validate access to the WAN page."""

import re
from typing import Any

import probatio

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.helpers import selector

from .client import (
    AuthenticationError,
    HalnyClient,
    HalnyError,
    LoginBusyError,
    UnsupportedPageError,
)
from .const import DEFAULT_HOST, DEFAULT_USERNAME, DOMAIN, MODEL

_HOST = re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?")


def _credentials_schema(username: str) -> dict:
    """Build the schema for the router username and password."""
    return {
        probatio.Required(CONF_USERNAME, default=username): selector.TextSelector(),
        probatio.Required(probatio.Secret(CONF_PASSWORD)): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
    }


class HalnyConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up an ONT with the local web account."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure the host and verify a read of the GPON page."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip().lower()
            if not _HOST.fullmatch(host):
                errors[CONF_HOST] = "invalid_host"
            else:
                await self.async_set_unique_id(host)
                self._abort_if_unique_id_configured()
                error = await self._validate(host, user_input)
                if error is None:
                    return self.async_create_entry(
                        title=f"HALNy {MODEL}", data={**user_input, CONF_HOST: host}
                    )
                errors["base"] = error

        schema = probatio.Schema(
            {
                probatio.Required(CONF_HOST, default=DEFAULT_HOST): selector.TextSelector(),
                **_credentials_schema(DEFAULT_USERNAME),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                schema,
                {key: value for key, value in (user_input or {}).items() if key != CONF_PASSWORD},
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """Ask for new credentials when the router rejects the old ones."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate the new credentials and reload the entry."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            error = await self._validate(entry.data[CONF_HOST], user_input)
            if error is None:
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=probatio.Schema(_credentials_schema(entry.data[CONF_USERNAME])),
            errors=errors,
        )

    async def _validate(self, host: str, user_input: dict[str, Any]) -> str | None:
        """Map router errors to the corresponding UI messages."""
        username = user_input[CONF_USERNAME]
        password = user_input[CONF_PASSWORD]
        if not username or not password:
            return "invalid_auth"
        client = HalnyClient(host, username, password)
        try:
            await self.hass.async_add_executor_job(client.fetch)
        except AuthenticationError:
            return "invalid_auth"
        except LoginBusyError:
            return "login_busy"
        except UnsupportedPageError:
            return "unsupported_page"
        except HalnyError:
            return "cannot_connect"
        return None
