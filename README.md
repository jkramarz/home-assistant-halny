# HALNy GPON for Home Assistant

This custom integration reads **Status → WAN** on the HL-4GQVS once a minute through the ONT’s local web interface. Each poll signs in, reads the page, and signs out. It requires Home Assistant Core 2026.12.2 or later.

## Install

### HACS

[![Open HALNy GPON in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=jkramarz&repository=home-assistant-halny&category=integration)

Use the button to open the repository in HACS, then select **Download** and restart Home Assistant. You can also add it manually in HACS.

1. In HACS, open **⋮ → Custom repositories**.
2. Enter `https://github.com/jkramarz/home-assistant-halny`, select **Integration**, and choose **Add**.
3. Open **HALNy GPON**, choose **Download**, and restart Home Assistant.

If you previously copied the integration manually, download it through HACS to start tracking updates. Keep your existing HALNy integration entry in Home Assistant. For future updates, open the available HALNy GPON update in Home Assistant, select **Install**, and restart when prompted.

### Manual installation

Copy the entire `custom_components/halny_gpon` folder to the Home Assistant configuration directory so that `/config/custom_components/halny_gpon/manifest.json` exists. Restart Home Assistant.

### Configure

For a new installation, open **Settings → Devices & services → Add integration → HALNy GPON**. Enter the ONT’s IP address or hostname and web login credentials. The defaults are `192.168.33.1` and `useradmin`. Home Assistant needs a route to the ONT’s web interface on TCP port 80.

## Entities

| WAN section | Entity | State or unit |
| --- | --- | --- |
| GPON Link Information | GPON link status | Online, Connecting, Offline |
| Laser Module Information | Laser transmit power | dBm |
| Laser Module Information | Laser receive power | dBm |
| Laser Module Information | Laser module voltage | mV |
| Laser Module Information | Laser bias current | mA |
| Laser Module Information | Laser module temperature | °C |

When communication with the ONT fails, the entities become unavailable. A missing optical power reading appears as unknown. If the ONT reports that another web session is active, sign out of that session and the next poll can resume monitoring.

## Reboot

The **Reboot** button on the HALNy device page runs **Manage → Device Management → Reboot**. It restarts the entire ONT and briefly interrupts the connection. Press it when the operation is needed. The button can still be pressed if GPON polling fails, provided Home Assistant can reach and sign in to the ONT’s web interface. The device’s active VoIP call check also applies.

## Automatic reboot

To reproduce the automation, paste this YAML into the Home Assistant automation editor. Update the entity IDs if you renamed the sensor or button. A qualifying outage during the one-hour cooldown is skipped until the next transition to Offline.

```yaml
alias: Reboot HALNy when GPON is offline
triggers:
  - trigger: state
    entity_id: sensor.halny_hl_4gqvs_gpon_link_status
    to: "offline"
    for:
      minutes: 5
conditions:
  - condition: template
    value_template: >-
      {% set last = this.attributes.get('last_triggered') %}
      {{ last is none or (now() - last).total_seconds() >= 3600 }}
actions:
  - action: button.press
    target:
      entity_id: button.halny_hl_4gqvs_reboot
mode: single
```
