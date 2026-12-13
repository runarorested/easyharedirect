"""Status sensor: active / inactive, with the details as attributes."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SIGNAL_STATUS, Redirector, holder_text


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([RedirectStatusSensor(entry.runtime_data, entry.entry_id)])


class RedirectStatusSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "status"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["active", "inactive"]
    _attr_should_poll = False
    _attr_icon = "mdi:arrow-decision"

    def __init__(self, redirector: Redirector, entry_id: str) -> None:
        self._redirector = redirector
        self._attr_unique_id = f"{entry_id}_status"

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_STATUS, self._updated)
        )

    @callback
    def _updated(self) -> None:
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        return self._redirector.status is not None

    @property
    def native_value(self) -> str | None:
        status = self._redirector.status
        if status is None:
            return None
        return "active" if status.active else "inactive"

    @property
    def extra_state_attributes(self) -> dict[str, str | None] | None:
        status = self._redirector.status
        if status is None:
            return None
        return {
            "from": status.source_url,
            "to": status.target_url,
            "used_by": None if status.active else holder_text(status, self.hass.config.language),
        }
