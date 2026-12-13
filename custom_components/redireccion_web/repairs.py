"""Repairs issue with a "Check now" button."""

from __future__ import annotations

from typing import Any

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult

from . import DOMAIN, Redirector, placeholders


class CheckNowFlow(RepairsFlow):
    def _redirector(self) -> Redirector | None:
        entries = self.hass.config_entries.async_loaded_entries(DOMAIN)
        return entries[0].runtime_data if entries else None

    def _placeholders(self) -> dict[str, str]:
        redirector = self._redirector()
        if redirector is None or redirector.status is None:
            return {}
        return placeholders(redirector.status, self.hass.config.language)

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        return self.async_show_menu(
            step_id="init",
            menu_options=["check_now"],
            description_placeholders=self._placeholders(),
        )

    async def async_step_check_now(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        redirector = self._redirector()
        if redirector is None:
            return self.async_abort(reason="not_loaded")
        status = await redirector.async_check("Check now")
        if status.active:
            return self.async_create_entry(data={})
        return self.async_abort(reason="still_busy", description_placeholders=self._placeholders())


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    return CheckNowFlow()
