# HA Control Switch Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an **HA Control** switch that hands control of the unit back to its own display (8000 = 0) and makes every control/configuration entity unavailable until it is switched on again.

**Architecture:** The coordinator owns a `ha_control` flag (initialised from `entry.options`, default `True`), guards every Modbus write with it and persists changes to `entry.options` without reloading the entry. A shared `BrinkFlairControlEntity` base ties the availability of select/number/button/switch entities to the flag. A new switch entity toggles it.

**Tech Stack:** Home Assistant custom integration (≥ 2025.9.0), pymodbus ≥ 3.10, pytest-homeassistant-custom-component.

**Spec:** `docs/superpowers/specs/2026-12-11-ha-control-switch-design.md`

## Global Constraints

- Never write to the unit during setup (HACS rule; `tests/test_init.py::test_setup_does_not_write_to_unit` must keep passing, also with the option off).
- Default of the option is `True` — entries without `options["ha_control"]` behave exactly as today.
- Changing the option must **not** reload the config entry (no `add_update_listener`).
- Entity ID of the new switch: `switch.brink_flair_400_ha_control` (name `"HA Control"`, set via `name=` like the existing switches).
- Every new translation key goes into `strings.json`, `translations/en.json` (mirror) and `translations/{cs,nl,de,fr}.json`.
- Commits: Conventional Commits, signed off (`git commit -s`), ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Run tests with `pytest` from the repo root (venv per README "Development").

## Review Focus

1. Turning the switch off while the unit is unreachable → the user sees an error, the flag and the option stay `True` (test in Task 1 + Task 2).
2. Turning off when the unit is already in `device_lcd` → no write, but the switch still turns off (Task 1).
3. HA restart with the option off → control entities unavailable from the first state, nothing written during setup (Task 2).
4. Unload with the flag off while something else put the unit into `modbus_switch` → no 8000 = 0 write (Task 1).
5. Switching off does not reload the entry: the same coordinator instance stays in `hass.data` (Task 2).

---

### Task 1: Coordinator flag, write guard and `async_set_ha_control`

**Files:**
- Modify: `custom_components/brink_flair/const.py` (add `CONF_HA_CONTROL = "ha_control"`, `DEFAULT_HA_CONTROL = True`)
- Modify: `custom_components/brink_flair/coordinator.py` (`__init__`, `_write_raw`, `async_release_modbus_control`, new `async_set_ha_control`)
- Modify: `custom_components/brink_flair/strings.json`, `translations/{en,cs,nl,de,fr}.json` (`exceptions.ha_control_off`)
- Test: `tests/test_coordinator.py`

**Interfaces:**
- Produces:
  - `BrinkFlairCoordinator.__init__(hass, serial_port, baud_rate, slave_id, ha_control: bool = DEFAULT_HA_CONTROL)` — existing positional calls stay valid.
  - `BrinkFlairCoordinator.ha_control: bool` (read-only property over `_ha_control`).
  - `async BrinkFlairCoordinator.async_set_ha_control(enabled: bool) -> None`.
  - Any write while `ha_control` is `False` raises `HomeAssistantError(translation_domain=DOMAIN, translation_key="ha_control_off")`.

- [ ] **Step 1: Write the failing tests** (in `tests/test_coordinator.py`, reuse `make_fake_client()` and the `coord` setup of `test_write_helpers`)

```python
@pytest.mark.parametrize(("method", "args"), [
    ("async_set_ventilation_step", (3,)), ("async_set_bypass_mode", (2,)),
    ("async_filter_reset", ()), ("async_set_co2_threshold", (1, 450, 1100)),
])
async def test_writes_refused_when_ha_control_off(hass, method, args):
    # coord with ha_control=False, data {"modbus_control_mode": "device_lcd"}
    with pytest.raises(HomeAssistantError) as exc:
        await getattr(coord, method)(*args)
    assert exc.value.translation_key == "ha_control_off"
    client.write_register.assert_not_awaited()

@pytest.mark.parametrize(("mode", "expected"),
    [("modbus_switch", [(8000, 0)]), ("device_lcd", []), ("modbus_flow", [])])
async def test_set_ha_control_off_releases(hass, mode, expected):
    # coord.data = {"modbus_control_mode": mode}; coord.async_update_listeners = MagicMock()
    await coord.async_set_ha_control(False)
    assert writes == expected
    assert coord.ha_control is False
    coord.async_update_listeners.assert_called_once()

async def test_set_ha_control_on_writes_nothing(hass):
    # coord ha_control=False, data mode "device_lcd"
    await coord.async_set_ha_control(True)
    assert coord.ha_control is True
    client.write_register.assert_not_awaited()

async def test_set_ha_control_off_failure_keeps_flag(hass):
    # data mode "modbus_switch", client.write_register.side_effect = ModbusException("x")
    with pytest.raises(HomeAssistantError):
        await coord.async_set_ha_control(False)
    assert coord.ha_control is True

async def test_release_skipped_when_ha_control_off(hass):
    # ha_control=False, data mode "modbus_switch"
    await coord.async_release_modbus_control()
    client.write_register.assert_not_awaited()

def test_ha_control_defaults_on(hass):
    assert BrinkFlairCoordinator(hass, "/dev/ttyUSB0", 19200, 20).ha_control is True
```

Also extend the translation coverage: add `tests/test_sensor.py::test_exceptions_translated` (parametrized over the same `TRANSLATION_FILES` list) asserting every key of `strings.json["exceptions"]` is present in each file's `"exceptions"`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_coordinator.py tests/test_sensor.py -q`
Expected: new tests FAIL (`unexpected keyword argument 'ha_control'` / `no attribute 'async_set_ha_control'` / missing `ha_control_off` key).

- [ ] **Step 3: Implement**

- `_write_raw`: first line raises the `HomeAssistantError` above when `not self._ha_control`. Because `_async_ensure_modbus_control` and `_write_register` both go through `_write_raw`, no 8000 = 1 is written before the refusal. Flow-preset validation (`ServiceValidationError`) may still fire first — that's fine.
- `async_release_modbus_control`: return early when `not self._ha_control` (add before the mode check).
- `async_set_ha_control(enabled)`:
  - `False`: if `data["modbus_control_mode"] == "modbus_switch"`, write 8000 = `MODBUS_CONTROL_DEVICE` via `_write_raw` while the flag is still `True`; on any exception raise `HomeAssistantError(translation_domain=DOMAIN, translation_key="ha_control_release_failed")` from it and leave the flag unchanged.
  - Then set `_ha_control = enabled`; if `self.config_entry is not None`, `self.hass.config_entries.async_update_entry(self.config_entry, options={**self.config_entry.options, CONF_HA_CONTROL: enabled})`; `self.async_update_listeners()`; when turning off after a write, `await self.async_request_refresh()` so the "Modbus control mode" sensor shows `device_lcd`.
- Exception strings (`strings.json` → `exceptions`; en mirrors):
  - `ha_control_off`: "Home Assistant control is off. Turn on the HA Control switch to change the unit's settings."
  - `ha_control_release_failed`: "Could not hand control back to the unit: {error}" (pass `translation_placeholders={"error": str(err)}`).
  - cs: "Řízení z Home Assistantu je vypnuté. Pro změnu nastavení jednotky zapněte přepínač HA Control." / "Nepodařilo se vrátit řízení jednotce: {error}"
  - nl, de, fr: equivalent wording (nl in the Dutch Brink manual's terms).

- [ ] **Step 4: Run the tests to verify they pass**

Run: `pytest -q`
Expected: all PASS (old tests unchanged).

- [ ] **Step 5: Commit**

```bash
git add custom_components/brink_flair tests
git commit -s -m "feat: coordinator flag that blocks writes when HA control is off"
```

---

### Task 2: HA Control switch, entity availability, setup wiring, diagnostics and docs

**Files:**
- Create: `custom_components/brink_flair/entity.py` (`BrinkFlairControlEntity`)
- Modify: `custom_components/brink_flair/select.py`, `number.py`, `button.py`, `switch.py` (base class), `switch.py` (new `BrinkFlairHaControlSwitch`)
- Modify: `custom_components/brink_flair/__init__.py` (pass `ha_control=entry.options.get(CONF_HA_CONTROL, DEFAULT_HA_CONTROL)`)
- Modify: `custom_components/brink_flair/diagnostics.py` (add `"ha_control": coordinator.ha_control` at top level)
- Modify: `README.md` (Switch section + Known limitations/Modbus control text), `CHANGELOG.md` (`[Unreleased]` → `### Added`), `CLAUDE.md` (Modbus control paragraph, `switch.py` lines in Architecture and File layout)
- Test: `tests/test_switch.py`, `tests/test_init.py`, `tests/test_diagnostics.py`

**Interfaces:**
- Consumes: `coordinator.ha_control`, `coordinator.async_set_ha_control(enabled)` and `CONF_HA_CONTROL`, `DEFAULT_HA_CONTROL` from Task 1.
- Produces: `entity.BrinkFlairControlEntity(CoordinatorEntity[BrinkFlairCoordinator])` with `available = super().available and self.coordinator.ha_control`.

- [ ] **Step 1: Write the failing tests**

`tests/test_switch.py` (use `_setup_integration`; add an `options` parameter to it):

```python
async def test_ha_control_switch_defaults_on(hass):
    await _setup_integration(hass)
    assert hass.states.get("switch.brink_flair_400_ha_control").state == STATE_ON

async def test_ha_control_off_makes_control_entities_unavailable(hass, mock_modbus_client):
    mock_modbus_client.holding_registers[8000] = 1
    entry = await _setup_integration(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    await hass.services.async_call("switch", "turn_off",
        {"entity_id": "switch.brink_flair_400_ha_control"}, blocking=True)
    assert mock_modbus_client.holding_registers[8000] == 0
    assert entry.options["ha_control"] is False
    assert hass.data[DOMAIN][entry.entry_id] is coordinator          # no reload
    for eid in ("switch.brink_flair_400_standby", "select.brink_flair_400_ventilation_mode",
                "button.brink_flair_400_filter_reset", "number.<one flow preset entity id>"):
        assert hass.states.get(eid).state == STATE_UNAVAILABLE
    assert hass.states.get("sensor.brink_flair_400_modbus_control_mode").state != STATE_UNAVAILABLE
    assert hass.states.get("switch.brink_flair_400_ha_control").state == STATE_OFF

async def test_ha_control_on_restores_entities(hass):
    # setup with options={"ha_control": False}; turn_on → standby switch not unavailable,
    # entry.options["ha_control"] is True, no write_register awaited

async def test_ha_control_off_failure_surfaces_error(hass, mock_modbus_client):
    # 8000 = 1, write_register.side_effect = ModbusException("x")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(... "turn_off" ..., blocking=True)
    # switch still on, options unchanged
```

`tests/test_init.py`:

```python
async def test_setup_with_ha_control_off_writes_nothing(hass, mock_modbus_client, config_entry):
    # MockConfigEntry(..., options={"ha_control": False}), 8000 = 1
    # after setup: write_register not awaited, standby switch STATE_UNAVAILABLE
    # after unload: 8000 still 1 (release skipped)
```

`tests/test_diagnostics.py`: assert `result["ha_control"] is True`.

Look up the exact entity IDs of the number/select/sensor entities from the existing tests or the README "Entity IDs" section before filling them in.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `pytest tests/test_switch.py tests/test_init.py tests/test_diagnostics.py -q`
Expected: FAIL (`switch.brink_flair_400_ha_control` is `None`, no `ha_control` in diagnostics).

- [ ] **Step 3: Implement**

- `entity.py`: `BrinkFlairControlEntity` as in Interfaces; select/number/button entity classes and `BrinkFlairSwitchEntity` inherit from it instead of `CoordinatorEntity[BrinkFlairCoordinator]`. Sensor and binary sensor stay on `CoordinatorEntity`.
- `switch.py`: `BrinkFlairHaControlSwitch(CoordinatorEntity[BrinkFlairCoordinator], SwitchEntity)` — `_attr_has_entity_name = True`, `_attr_name = "HA Control"`, `_attr_icon = "mdi:home-automation"`, unique id `f"{serial_port}_{slave_id}_ha_control"`, `device_info` like the others, `is_on → coordinator.ha_control`, turn on/off → `coordinator.async_set_ha_control(True/False)`. No `entity_category`. Add it in `async_setup_entry` next to the described switches.
- `__init__.py`: pass the option to the coordinator; update the setup comment.
- Docs:
  - README Switch section: row for **HA Control** — "Off hands control back to the unit (display, wall switch, CO2 control) and makes all controls and settings unavailable; sensors keep working. On by default; survives restarts and power loss."
  - CHANGELOG `[Unreleased]` `### Added`: "**HA Control** switch: hand control back to the unit and lock all controls and settings in Home Assistant (monitoring only); switch it on again to take control back. On by default, so nothing changes after updating."
  - CLAUDE.md: Modbus control paragraph gets one sentence on the flag (`entry.options["ha_control"]`, writes refused in `_write_raw`, release skipped, no reload); `switch.py` lines list HA Control; File layout adds `entity.py`.

- [ ] **Step 4: Run the full suite**

Run: `pytest --cov -q`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add custom_components/brink_flair tests README.md CHANGELOG.md CLAUDE.md docs/superpowers
git commit -s -m "feat: HA Control switch to hand control back to the unit"
```

---

### Task 3: Pin habluetooth in the test requirements

CI fails since 2026-12-21: habluetooth 10.0.1 removed `habluetooth.util.recover_adapter`, which the `mock_bluetooth_adapters` fixture of pytest-homeassistant-custom-component still patches (`AttributeError` at setup of every test). The last green run used habluetooth 9.0.0.

**Files:**
- Modify: `requirements_test.txt` — add `habluetooth<10` with a comment naming the reason, to be removed once pytest-homeassistant-custom-component stops patching `recover_adapter`.

- [ ] **Step 1:** Add the pin.
- [ ] **Step 2:** Run: `pip install -r requirements_test.txt "pymodbus>=3.10.0,<4" && pytest -q` — Expected: all PASS.
- [ ] **Step 3: Commit**

```bash
git add requirements_test.txt
git commit -s -m "test: pin habluetooth below 10 until the HA test plugin catches up"
```
