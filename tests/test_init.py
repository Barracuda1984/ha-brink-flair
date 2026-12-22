"""Tests for config entry setup and unload."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.brink_flair.const import DOMAIN
from tests.conftest import ENTRY_DATA


async def test_setup_does_not_write_to_unit(
    hass: HomeAssistant, mock_modbus_client, config_entry
):
    """Setting up the entry only reads — register 8000 stays as the unit left it."""
    mock_modbus_client.holding_registers[8000] = 0
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.LOADED
    mock_modbus_client.write_register.assert_not_awaited()
    assert mock_modbus_client.holding_registers[8000] == 0


async def test_unload_hands_control_back(
    hass: HomeAssistant, mock_modbus_client, config_entry
):
    """Unloading writes 8000 = 0 when the unit is under Modbus switch control."""
    mock_modbus_client.holding_registers[8000] = 1
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.NOT_LOADED
    assert mock_modbus_client.holding_registers[8000] == 0
    mock_modbus_client.close.assert_called()


async def test_setup_with_ha_control_off(hass: HomeAssistant, mock_modbus_client):
    """With HA control off: nothing written on setup or unload, controls locked."""
    mock_modbus_client.holding_registers[8000] = 1
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=ENTRY_DATA,
        options={"ha_control": False},
        unique_id=f"{ENTRY_DATA['serial_port']}_{ENTRY_DATA['slave_id']}",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get("switch.brink_flair_400_standby").state == STATE_UNAVAILABLE

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    mock_modbus_client.write_register.assert_not_awaited()
    assert mock_modbus_client.holding_registers[8000] == 1
