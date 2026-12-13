"""Redirect plain web requests on port 80 to Home Assistant's own port.

When Home Assistant listens on a port other than 80 (8123 by default), a
small web server answers on port 80 and sends every request on to the same
address and path on Home Assistant's port. So http://homeassistant.local
(or the device opened from Windows' Network folder) lands on the right page.

Nothing runs in a loop. The redirect is checked:
  * when Home Assistant starts (its port and HTTPS setting only change on a
    restart, so this picks them up);
  * when an app (add-on) starts or stops, since it may take or free port 80;
  * when the host name or Home Assistant's general settings change;
  * when "Check now" is pressed in Settings > Repairs.

The current status is shown as the integration entry's title, in the
status sensor and, if another program holds port 80, as a Repairs issue.
"""

from __future__ import annotations

import errno
import logging
import socket
from dataclasses import dataclass
from typing import Any

from aiohttp import web
from yarl import URL

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE, EVENT_HOMEASSISTANT_STARTED, Platform
from homeassistant.core import CoreState, Event, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.helpers.event import async_call_later

DOMAIN = "redireccion_web"
LISTEN_PORT = 80
ISSUE_ID = "port_busy"
SIGNAL_STATUS = f"{DOMAIN}_status"
PLATFORMS = [Platform.SENSOR]
SUPERVISOR_EVENT = "supervisor_event"  # homeassistant.components.hassio.const
_LOGGER = logging.getLogger(__name__)

# Who holds the port when the redirect cannot run.
HOLDER_HA = "home_assistant"
HOLDER_APP = "app"
HOLDER_UNKNOWN = "unknown"
HOLDER_ERROR = "error"


def target_url(request_url: URL, port: int, use_ssl: bool) -> URL:
    """Same host (name or IP, as the user typed it) and path, on HA's port."""
    return request_url.with_scheme("https" if use_ssl else "http").with_port(port)


@dataclass(frozen=True)
class Status:
    """Result of the last check."""

    active: bool
    host: str
    listen_port: int
    target_port: int | None
    use_ssl: bool = False
    holder: str | None = None  # one of HOLDER_*, None when active
    holder_name: str | None = None  # app name, or error text

    @property
    def source(self) -> str:
        return f"{self.host}:{self.listen_port}"

    @property
    def source_url(self) -> str:
        return f"http://{self.source}"

    @property
    def target(self) -> str:
        return f"{self.host}:{self.target_port}"

    @property
    def target_url(self) -> str:
        return f"{'https' if self.use_ssl else 'http'}://{self.target}"


_TEXT = {
    "es": {
        "on": "Activada: {source} → {target}",
        "off": "Desactivada: puerto {port} ocupado por {who}",
        "error": "Desactivada: no se pudo abrir el puerto {port} ({who})",
        HOLDER_HA: "la interfaz de Home Assistant",
        HOLDER_APP: "la aplicación {name}",
        HOLDER_UNKNOWN: "otro programa",
    },
    "en": {
        "on": "Active: {source} → {target}",
        "off": "Inactive: port {port} is used by {who}",
        "error": "Inactive: could not open port {port} ({who})",
        HOLDER_HA: "the Home Assistant interface",
        HOLDER_APP: "the app {name}",
        HOLDER_UNKNOWN: "another program",
    },
}


def texts(language: str | None) -> dict[str, str]:
    return _TEXT["es"] if (language or "").startswith("es") else _TEXT["en"]


def holder_text(status: Status, language: str | None) -> str:
    if status.holder == HOLDER_ERROR:
        return status.holder_name or ""
    return texts(language)[status.holder or HOLDER_UNKNOWN].format(name=status.holder_name)


def status_title(status: Status, language: str | None) -> str:
    """One-line status, used as the entry title."""
    t = texts(language)
    if status.active:
        return t["on"].format(source=status.source, target=status.target)
    key = "error" if status.holder == HOLDER_ERROR else "off"
    return t[key].format(port=status.listen_port, who=holder_text(status, language))


def placeholders(status: Status, language: str | None) -> dict[str, str]:
    return {
        "source": status.source,
        "source_url": status.source_url,
        "target": status.target,
        "target_url": status.target_url,
        "port": str(status.listen_port),
        "holder": holder_text(status, language),
    }


class Redirector:
    """Owns the port-80 server and decides whether it should run."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.listen_port: int = entry.data.get("listen_port", LISTEN_PORT)
        self.status: Status | None = None
        self._runner: web.AppRunner | None = None
        self._target_port: int | None = None
        self._use_ssl = False
        self._hostname: str | None = None
        self._pending = None  # cancel callback of a scheduled check

    # ---- the port-80 server ------------------------------------------------

    async def _redirect(self, request: web.Request) -> web.Response:
        raise web.HTTPFound(str(target_url(request.url, self._target_port, self._use_ssl)))

    async def _start_server(self) -> None:
        app = web.Application()
        app.router.add_route("*", "/{tail:.*}", self._redirect)
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        try:
            await web.TCPSite(runner, None, self.listen_port).start()
        except BaseException:
            await runner.cleanup()
            raise
        self._runner = runner

    async def async_stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    # ---- checking ------------------------------------------------------------

    def _read_host_name(self) -> str:
        name = None
        if "hassio" in self.hass.config.components:
            try:
                from homeassistant.components.hassio import get_host_info

                name = get_host_info(self.hass).get("hostname")
            except Exception:  # noqa: BLE001 - Supervisor data not ready yet
                name = None
        return name or socket.gethostname().split(".")[0]

    async def _find_app_on_port(self) -> str | None:
        """Name of a running app (add-on) that publishes the port, if any."""
        if "hassio" not in self.hass.config.components:
            return None
        try:
            from homeassistant.components.hassio import get_supervisor_client

            client = get_supervisor_client(self.hass)
            for addon in await client.addons.list():
                if str(addon.state) != "started":
                    continue
                info = await client.addons.addon_info(addon.slug)
                if self.listen_port in (info.network or {}).values():
                    return info.name
        except Exception as err:  # noqa: BLE001 - best effort only
            _LOGGER.debug("Could not list apps: %s", err)
        return None

    async def async_check(self, reason: str = "manual") -> Status:
        """Start, keep or stop the redirect and publish the new status."""
        api = self.hass.config.api
        self._hostname = self._read_host_name()
        host = f"{self._hostname}.local"
        if api is None:
            await self.async_stop()
            status = Status(False, host, self.listen_port, None, holder=HOLDER_ERROR,
                            holder_name="Home Assistant web server not running")
        elif api.port == self.listen_port:
            await self.async_stop()
            status = Status(False, host, self.listen_port, api.port, api.use_ssl, HOLDER_HA)
        else:
            self._target_port, self._use_ssl = api.port, api.use_ssl
            status = Status(True, host, self.listen_port, api.port, api.use_ssl)
            if self._runner is None:
                try:
                    await self._start_server()
                except OSError as err:
                    if err.errno == errno.EADDRINUSE:
                        name = await self._find_app_on_port()
                        status = Status(False, host, self.listen_port, api.port, api.use_ssl,
                                        HOLDER_APP if name else HOLDER_UNKNOWN, name)
                    else:
                        status = Status(False, host, self.listen_port, api.port, api.use_ssl,
                                        HOLDER_ERROR, err.strerror or str(err))
        if status != self.status:
            _LOGGER.info("Check (%s): %s", reason, status_title(status, "en"))
        self.status = status
        self._publish(status)
        return status

    @callback
    def _publish(self, status: Status) -> None:
        language = self.hass.config.language
        title = status_title(status, language)
        if self.entry.title != title:
            self.hass.config_entries.async_update_entry(self.entry, title=title)
        if status.active or status.holder == HOLDER_HA:
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_ID)
        else:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                ISSUE_ID,
                is_fixable=True,
                is_persistent=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_ID,
                translation_placeholders=placeholders(status, language),
            )
        async_dispatcher_send(self.hass, SIGNAL_STATUS)

    @callback
    def schedule_check(self, reason: str, delay: float = 3) -> None:
        """Check a moment later; several triggers in a row give one check."""
        if self._pending is not None:
            self._pending()

        async def run(_now: Any) -> None:
            self._pending = None
            await self.async_check(reason)

        self._pending = async_call_later(self.hass, delay, run)

    # ---- triggers ------------------------------------------------------------

    @callback
    def async_listen(self) -> None:
        entry, hass = self.entry, self.hass

        @callback
        def on_supervisor_event(data: dict[str, Any]) -> None:
            if data.get("event") == "addon":
                self.schedule_check(f"app {data.get('slug')} {data.get('state')}")

        entry.async_on_unload(async_dispatcher_connect(hass, SUPERVISOR_EVENT, on_supervisor_event))

        @callback
        def on_core_config(_event: Event) -> None:
            self.schedule_check("settings changed")

        entry.async_on_unload(hass.bus.async_listen(EVENT_CORE_CONFIG_UPDATE, on_core_config))

        # The Supervisor integration already refreshes host data on its own
        # schedule; only react when the host name has changed.
        coordinator = None
        if "hassio" in hass.config.components:
            try:
                from homeassistant.components.hassio.const import MAIN_COORDINATOR

                coordinator = hass.data.get(MAIN_COORDINATOR)
            except Exception:  # noqa: BLE001
                coordinator = None
        if coordinator is not None:

            @callback
            def on_host_data() -> None:
                if self._hostname is not None and self._read_host_name() != self._hostname:
                    self.schedule_check("host name changed", delay=0)

            entry.async_on_unload(coordinator.async_add_listener(on_host_data))

        @callback
        def cancel_pending() -> None:
            if self._pending is not None:
                self._pending()
                self._pending = None

        entry.async_on_unload(cancel_pending)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    redirector = Redirector(hass, entry)
    entry.runtime_data = redirector
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    redirector.async_listen()

    async def first_check(_: Event | None = None) -> None:
        await redirector.async_check("start-up")

    if hass.state is CoreState.running:
        await first_check()
    else:
        entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, first_check))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    await entry.runtime_data.async_stop()
    ir.async_delete_issue(hass, DOMAIN, ISSUE_ID)
    return ok
