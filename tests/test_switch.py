"""Tests for the Brink Flair switch platform (Standby, Bypass Boost)."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pymodbus.exceptions import ModbusException

from custom_components.brink_flair.const import DOMAIN
from tests.conftest import COORDINATOR_DATA, ENTRY_DATA


@pytest.fixture(autouse=True)
def _patch_modbus(mock_modbus_client):
    """Activate the shared mock Modbus client for all tests in this module."""
    with patch(
        "custom_components.brink_flair.coordinator.AsyncModbusSerialClient",
        return_value=mock_modbus_client,
    ):
        yield


async def _setup_integration(
    hass: HomeAssistant, options: dict | None = None
) -> MockConfigEntry:
    """Load the integration into hass and return the config entry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=ENTRY_DATA,
        options=options or {},
        unique_id=f"{ENTRY_DATA['serial_port']}_{ENTRY_DATA['slave_id']}",
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


# ---------------------------------------------------------------------------
# is_on reflects coordinator data
# ---------------------------------------------------------------------------


async def test_standby_is_off_when_data_is_false(hass):
    """Standby switch is OFF when coordinator data['standby'] is False."""
    await _setup_integration(hass)

    state = hass.states.get("switch.brink_flair_400_standby")
    assert state is not None
    assert state.state == STATE_OFF


async def test_bypass_boost_is_off_when_data_is_false(hass):
    """Bypass boost switch is OFF when coordinator data['bypass_boost'] is False."""
    await _setup_integration(hass)

    state = hass.states.get("switch.brink_flair_400_bypass_boost")
    assert state is not None
    assert state.state == STATE_OFF


# ---------------------------------------------------------------------------
# turn_on / turn_off delegate to coordinator
# ---------------------------------------------------------------------------


async def test_standby_turn_on_calls_coordinator(hass):
    """Turning standby on calls coordinator.async_set_standby(True)."""
    entry = await _setup_integration(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.async_set_standby = AsyncMock()

    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.brink_flair_400_standby"},
        blocking=True,
    )

    coordinator.async_set_standby.assert_awaited_once_with(True)


async def test_standby_turn_off_calls_coordinator(hass):
    """Turning standby off calls coordinator.async_set_standby(False)."""
    entry = await _setup_integration(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.async_set_standby = AsyncMock()

    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": "switch.brink_flair_400_standby"},
        blocking=True,
    )

    coordinator.async_set_standby.assert_awaited_once_with(False)


async def test_bypass_boost_turn_on_calls_coordinator(hass):
    """Turning bypass boost on calls coordinator.async_set_bypass_boost(True)."""
    entry = await _setup_integration(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.async_set_bypass_boost = AsyncMock()

    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.brink_flair_400_bypass_boost"},
        blocking=True,
    )

    coordinator.async_set_bypass_boost.assert_awaited_once_with(True)


async def test_bypass_boost_turn_off_calls_coordinator(hass):
    """Turning bypass boost off calls coordinator.async_set_bypass_boost(False)."""
    entry = await _setup_integration(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.async_set_bypass_boost = AsyncMock()

    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": "switch.brink_flair_400_bypass_boost"},
        blocking=True,
    )

    coordinator.async_set_bypass_boost.assert_awaited_once_with(False)


# ---------------------------------------------------------------------------
# HA Control — hand control back to the unit, lock controls and settings
# ---------------------------------------------------------------------------

HA_CONTROL = "switch.brink_flair_400_ha_control"
CONTROL_ENTITIES = (
    "switch.brink_flair_400_standby",
    "switch.brink_flair_400_bypass_boost",
    "select.brink_flair_400_ventilation_mode",
    "number.brink_flair_400_flow_low",
    "button.brink_flair_400_filter_reset",
)


async def _ha_control(hass, service):
    await hass.services.async_call(
        "switch", service, {"entity_id": HA_CONTROL}, blocking=True
    )
    await hass.async_block_till_done()


async def test_ha_control_switch_defaults_on(hass):
    """An entry without the option has HA control on and all controls available."""
    await _setup_integration(hass)

    assert hass.states.get(HA_CONTROL).state == STATE_ON
    for entity_id in CONTROL_ENTITIES:
        assert hass.states.get(entity_id).state != STATE_UNAVAILABLE, entity_id


async def test_ha_control_off_locks_control_entities(hass, mock_modbus_client):
    """Off hands control back, stores the option, locks controls, keeps sensors."""
    mock_modbus_client.holding_registers[8000] = 1
    entry = await _setup_integration(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert hass.states.get(HA_CONTROL).attributes["modbus_control_mode"] == "modbus_switch"

    await _ha_control(hass, "turn_off")

    assert mock_modbus_client.holding_registers[8000] == 0
    assert entry.options["ha_control"] is False
    assert hass.data[DOMAIN][entry.entry_id] is coordinator  # not reloaded
    state = hass.states.get(HA_CONTROL)
    assert state.state == STATE_OFF
    assert state.attributes["modbus_control_mode"] == "device_lcd"
    for entity_id in CONTROL_ENTITIES:
        assert hass.states.get(entity_id).state == STATE_UNAVAILABLE, entity_id
    assert hass.states.get("sensor.brink_flair_400_co2_sensor_1").state != STATE_UNAVAILABLE


async def test_ha_control_on_unlocks_without_writing(hass, mock_modbus_client):
    """On unlocks the controls again; nothing is written until a command needs it."""
    entry = await _setup_integration(hass, options={"ha_control": False})
    assert hass.states.get(HA_CONTROL).state == STATE_OFF
    assert hass.states.get("switch.brink_flair_400_standby").state == STATE_UNAVAILABLE

    await _ha_control(hass, "turn_on")

    assert entry.options["ha_control"] is True
    mock_modbus_client.write_register.assert_not_awaited()
    for entity_id in CONTROL_ENTITIES:
        assert hass.states.get(entity_id).state != STATE_UNAVAILABLE, entity_id


async def test_ha_control_off_failure_surfaces_error(hass, mock_modbus_client):
    """If the unit cannot be switched back, the user sees an error and HA keeps control."""
    mock_modbus_client.holding_registers[8000] = 1
    entry = await _setup_integration(hass)
    mock_modbus_client.write_register.side_effect = ModbusException("fail")

    with pytest.raises(HomeAssistantError):
        await _ha_control(hass, "turn_off")

    assert hass.states.get(HA_CONTROL).state == STATE_ON
    assert "ha_control" not in entry.options
