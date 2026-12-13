import socket

import aiohttp
import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from yarl import URL

from custom_components.redireccion_web import DOMAIN, ISSUE_ID, target_url
from custom_components.redireccion_web.repairs import CheckNowFlow


@pytest.fixture(autouse=True)
def auto(enable_custom_integrations, socket_enabled):
    yield


def free_port():
    s = socket.socket(); s.bind(("", 0)); p = s.getsockname()[1]; s.close(); return p


def hold(port):
    s = socket.socket(); s.bind(("", port)); s.listen(); return s


async def setup(hass, listen_port, http_port=8123, language="en"):
    hass.config.language = language
    assert await async_setup_component(hass, "http", {"http": {"server_port": http_port}})
    assert await async_setup_component(hass, "repairs", {})
    entry = MockConfigEntry(domain=DOMAIN, title="x", data={"listen_port": listen_port})
    entry.add_to_hass(hass)
    await hass.async_start()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def issue(hass):
    return ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_ID)


def test_target_url_keeps_host_and_path():
    assert str(target_url(URL("http://homeassistant.local/lovelace/0?x=1"), 8123, False)) == "http://homeassistant.local:8123/lovelace/0?x=1"
    assert str(target_url(URL("http://192.0.2.10/"), 8123, True)) == "https://192.0.2.10:8123/"


async def test_config_flow_single_entry(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_active_redirect(hass):
    port = free_port()
    entry = await setup(hass, port)
    host = socket.gethostname().split(".")[0]
    assert entry.title == f"Active: {host}.local:{port} → {host}.local:8123"
    assert issue(hass) is None
    state = hass.states.get("sensor.redirect_status")
    assert state.state == "active"
    assert state.attributes["to"] == f"http://{host}.local:8123"
    async with aiohttp.ClientSession() as s:
        async with s.get(f"http://127.0.0.1:{port}/config/dashboard", allow_redirects=False) as r:
            assert r.status == 302
            assert r.headers["Location"] == "http://127.0.0.1:8123/config/dashboard"
    await hass.config_entries.async_unload(entry.entry_id)
    hold(port).close()  # port released on unload


async def test_spanish_title(hass):
    port = free_port()
    entry = await setup(hass, port, language="es")
    assert entry.title.startswith(f"Activada: ") and entry.title.endswith(".local:8123")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_busy_port_then_check_now(hass):
    port = free_port()
    blocker = hold(port)
    entry = await setup(hass, port)
    assert entry.title == f"Inactive: port {port} is used by another program"
    assert hass.states.get("sensor.redirect_status").state == "inactive"
    found = issue(hass)
    assert found is not None and found.is_fixable
    assert found.translation_placeholders["holder"] == "another program"

    flow = CheckNowFlow(); flow.hass = hass
    menu = await flow.async_step_init()
    assert menu["type"] is FlowResultType.MENU and menu["menu_options"] == ["check_now"]
    still = await flow.async_step_check_now()
    assert still["type"] is FlowResultType.ABORT and still["reason"] == "still_busy"

    blocker.close()
    done = await flow.async_step_check_now()
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert issue(hass) is None
    assert entry.title.startswith("Active:")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_app_event_triggers_check(hass):
    port = free_port()
    blocker = hold(port)
    entry = await setup(hass, port)
    assert entry.title.startswith("Inactive:")
    blocker.close()
    async_dispatcher_send(hass, "supervisor_event", {"event": "addon", "slug": "nginx", "state": "stopped"})
    await hass.async_block_till_done()
    assert entry.title.startswith("Inactive:")  # waits a moment first
    async_fire_time_changed(hass, dt_util.utcnow() + __import__("datetime").timedelta(seconds=5))
    await hass.async_block_till_done()
    assert entry.title.startswith("Active:")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_other_supervisor_events_ignored(hass):
    port = free_port()
    blocker = hold(port)
    entry = await setup(hass, port)
    blocker.close()
    async_dispatcher_send(hass, "supervisor_event", {"event": "job", "name": "x"})
    async_fire_time_changed(hass, dt_util.utcnow() + __import__("datetime").timedelta(seconds=5))
    await hass.async_block_till_done()
    assert entry.title.startswith("Inactive:")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_ha_already_on_port(hass):
    entry = await setup(hass, 8123, http_port=8123)
    assert entry.title == "Inactive: port 8123 is used by the Home Assistant interface"
    assert issue(hass) is None
    await hass.config_entries.async_unload(entry.entry_id)
