# HA control switch ("read-only mode") — design

Date: 2026-12-11 · Target: v1.2.0 (branch `dev/v1.2.0`)

## Intent

Let the user hand control of the Brink Flair back to the unit (its display,
wall switch, CO2 control) from Home Assistant, and take it back later. While
control is handed back, HA only monitors: all control/configuration entities
are unavailable. It can be switched on and off at any time, from a dashboard or
an automation.

## Goals / non-goals

- Goal: one on/off switch, **HA control** (`switch.brink_flair_400_ha_control`).
  - **Off** → write 8000 = 0 (only when the last poll shows `modbus_switch`),
    then every select, number, button and the other switches become
    unavailable. Sensors and the binary sensor keep working.
  - **On** → control entities become available again. Behaviour is exactly
    today's: 8000 = 1 is written lazily, right before a ventilation step or
    standby command, when the unit reports `device_lcd`.
- Goal: the setting survives HA restarts and integration reloads, and a power
  loss of the unit does **not** change it (option B from the discussion).
- Goal: default **on**, for new installs and for existing users after update —
  no behaviour change unless the user flips it.
- Non-goal: reflecting register 8000 in the switch state (that was option A).
  The real register is shown as the switch's `modbus_control_mode` attribute
  (there is no separate sensor for it).
- Anti-goal: any write to the unit during setup (HACS rule). Flipping the
  switch is a user action, so the 8000 = 0 write there is allowed.

## Approaches considered

1. **Switch entity, state stored in `entry.options`** — chosen. Usable from
   dashboards and automations; the state lives with the integration, not with
   an entity, so deleting/disabling the entity cannot lose it.
2. Options-flow toggle only — not reachable from a dashboard or automation.
3. Switch with `RestoreEntity` — state lives in the entity; the coordinator
   would depend on an entity, fragile if the entity is disabled or removed.

## Design

- `const.py`: `CONF_HA_CONTROL = "ha_control"`, default `True`.
- Coordinator gets `ha_control: bool` (from `entry.options.get(CONF_HA_CONTROL, True)`)
  and `async_set_ha_control(enabled)`:
  - off: release control (reuse the 8000 = 0 logic of
    `async_release_modbus_control`, but here a write failure is raised to the
    user and the option is not changed), then store the option;
  - on: store the option, no write;
  - stores via `hass.config_entries.async_update_entry(entry, options=…)`
    without an update listener, so the entry is **not** reloaded; then
    `async_update_listeners()` so entities re-evaluate availability at once.
- Guard: every write helper raises `HomeAssistantError` (translated) when
  `ha_control` is off — protection for direct service calls.
- Entities: select, number, button and the three existing switches add
  `available = super().available and coordinator.ha_control`. The new
  switch itself stays available whenever the coordinator is.
- New switch: `EntityCategory.CONFIG`? **No** — primary control, keep it on the
  device card's Controls section. Icon `mdi:home-automation`.
- Unload: unchanged (still releases control when `modbus_switch`).
- Translations: the error messages in `strings.json` and
  `translations/{en,cs,nl,de,fr}.json`. The entity name is set with `name=`
  like the existing switches (entity names are not translated yet).
- Diagnostics: include `ha_control`.
- Tests: switch on/off (writes / no writes, option stored, no reload),
  availability of control entities, write-helper guard, default for an entry
  without the option, failure on 8000 = 0 leaves the option on.
- Docs: README section, CHANGELOG `[Unreleased]`, CLAUDE.md (Modbus control
  paragraph, switch.py line).

## Left to the builder

Exact translated wording; whether the availability override lives in a small
shared mixin or in each platform's entity class.
