# Cecotec Conga 4690 for Home Assistant

Control a **Cecotec Conga 4690** robot vacuum from Home Assistant **without the Cecotec cloud**.

Home Assistant takes the place of the Cecotec servers: the robot talks only to your Home Assistant, over your own network. Schedules, maps, rooms, virtual walls and no-go zones are managed from Home Assistant and stored in the robot, so it keeps cleaning on schedule even when Home Assistant is down.

![Robot tab of a Home Assistant dashboard](docs/dashboard_robot.png)

> This is an independent community project. It is not affiliated with, endorsed by or supported by Cecotec.

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [How it works](#how-it-works)
- [Installation](#installation)
- [Setup](#setup)
- [Entities](#entities)
- [Services](#services)
- [Dashboard card (map, walls, zones, schedules)](#dashboard-card)
- [Voice messages](#voice-messages)
- [Emptying point](#emptying-point)
- [Uninstalling](#uninstalling)
- [Robot maintenance tools](#robot-maintenance-tools)
- [Troubleshooting](#troubleshooting)
- [Upgrading from 2.x (cloud mode)](#upgrading-from-2x-cloud-mode)
- [Credits and license](#credits-and-license)

## Features

- **No cloud, no account.** The robot connects to Home Assistant instead of the Cecotec servers. Nothing is sent to the internet.
- **Vacuum entity**: start, pause, stop, return to base, fan speed.
- **Mopping water level**, cleaning status, battery, cleaned area and time, current map and room.
- **Live map** as an image entity, drawn from the robot's own map (rooms in colour, walls and zones on top).
- **Schedules** kept in Home Assistant and copied into the robot, which runs them on its own. Schedules already saved in the robot are imported the first time.
- **Clean selected rooms now, in the order you choose**, clean twice, carpet turbo and do-not-disturb hours.
- **Virtual walls, no-go zones and no-mop zones**, stored in the robot, with a backup in Home Assistant that is restored if the robot loses them.
- **Rooms**: rename, set the floor type, merge, split, create (by splitting) and delete (the floor joins a neighbouring room).
- **Maps**: delete the map or build a new one.
- **Dust bin counter**: the 4690 has no bin sensor, so Home Assistant counts the m² cleaned since you last emptied it and tells you when it is full.
- **Emptying point**: when the bin is full, the robot finishes cleaning and waits for you at a point of your choice (for example next to the bin) instead of docking.
- **Dashboard card** with a full editor for a wall tablet: pinch to zoom the map, draw walls and zones with your finger, edit or delete them, manage rooms and schedules.
- English, Spanish and Catalan.

## Requirements

- A **Cecotec Conga 4690** (other 3irobotix-based Congas may work but are untested).
- **SSH access (root) to the robot.** Most 4690 units have it enabled with the factory default password (see [Known SSH passwords](#known-ssh-passwords)).
- The robot and Home Assistant on the **same network**, and Home Assistant with a fixed IP address (reserve it in your router).
- Ports **8001, 8002, 8006 and 9090** free on the Home Assistant host (the robot connects to them).
- For the dashboard card: [button-card](https://github.com/custom-cards/button-card) (frontend, from HACS).

> **The official Cecotec app stops working** while this integration is installed, because the robot no longer talks to the Cecotec servers. Deleting the integration gives the robot back to the cloud.

## How it works

1. When you add the integration, Home Assistant logs in to the robot over SSH and reads its identifiers (`/mnt/UDISK/config/device_config.ini`).
2. It adds a marked block to the robot's `/etc/hosts` so the Cecotec/3irobotix server names point to Home Assistant (the original file is saved as `/mnt/UDISK/conga_hosts.original`) and restarts the robot's main program.
3. From then on the robot connects to Home Assistant exactly as it did to the cloud: Home Assistant answers its update check with "no update", accepts its encrypted connection, receives its status and map, and sends it commands.

The robot keeps its schedules, walls and zones in its own memory, so cleaning on schedule does not depend on Home Assistant being up.

## Installation

### With HACS

1. In HACS, open the three-dot menu and choose **Custom repositories**.
2. Add `https://github.com/0rdii/ha-conga-4690` with the category **Integration**.
3. Install **Cecotec Conga 4690** and restart Home Assistant.

### Manual

Copy `custom_components/cecotec_conga` into the `custom_components` folder of your Home Assistant configuration and restart Home Assistant.

## Setup

1. Find the robot's IP address in your router (and reserve it, so it does not change).
2. Go to **Settings > Devices & services > Add integration > Cecotec Conga 4690**.
3. Fill in:
   - **Robot IP address**.
   - **Robot SSH password**: leave it empty to try the factory defaults.
   - **IP address of this Home Assistant**: filled in automatically; change it only if the robot must reach Home Assistant through another address.
4. Submit. The robot restarts its program and connects to Home Assistant within a minute. The map appears after the robot sends it (it does so right after connecting).

To change the robot's IP, the SSH password or Home Assistant's IP later, open the integration and choose **⋮ > Reconfigure**. Entities and their history are kept. If another robot answers at the new IP, the change is refused.

## Entities

Entity names start with the robot's name and follow your Home Assistant language (English or Spanish).

| Entity | What it shows / does |
| --- | --- |
| Vacuum | Start, pause, stop, return to base, fan speed (Off, Eco, Normal, Turbo). |
| Select *Ventilador* / *Fregado* | Fan speed and mopping water level (Off, Low, Medium, High). |
| Buttons *Start cleaning*, *Stop cleaning*, *Return to dock* | One-tap controls. |
| Button *Dust bin emptied* | Press after emptying the bin: resets the counter, and sends the robot home if it is waiting at the emptying point. Exposed to voice assistants as a scene. |
| Number *Dust bin threshold* | m² after which the bin counts as full (default 300). |
| Sensor *Dust bin* | `OK` / `Full`. |
| Sensor *Area since dust bin emptied* | m² cleaned since the bin was last emptied. |
| Sensor *Status* | Cleaning, Charging, Returning to dock, Going to the emptying point, Waiting to be emptied… |
| Sensor *Battery* | Battery %. |
| Sensors *Clean area*, *Clean time* | Current session. |
| Sensors *Total cleaned area*, *Total clean time* | Accumulated by Home Assistant. |
| Sensors *Current room*, *Current map*, *House*, *Map ID*, *Saved maps* | From the robot's map. |
| Sensor *Schedules* | Number of schedules. Its attributes hold the schedules, rooms, cleaning options, emptying point and sync state (`synced: true` when the robot has the same schedules as Home Assistant). |
| Binary sensor *Connected* | The robot is connected to Home Assistant. |
| Select *Voz* | Voice for the robot's spoken messages: *Personalizada* (your own recordings), *Inglés*, *Mandarín*, *Solo pitido* or *Silencio*. See [Voice messages](#voice-messages). |
| Image *Map* | The map. Attributes: `calibration_points`, `width`, `height`, `rooms` (with `neighbors`) and `zones`, so a dashboard can turn taps into robot coordinates. |

The entities are refreshed by the robot's own status reports (local push), with a 30 s safety refresh.

## Services

All coordinates are in metres, in the robot's map coordinates (the image entity's `calibration_points` convert them to pixels). Room ids are the ones in the image entity's `rooms` attribute.

| Service | Description |
| --- | --- |
| `cecotec_conga.set_schedules` | Replace all schedules (`plans`: name, time, days, rooms in cleaning order, fan, water, twice, enable). Stored in Home Assistant and copied to the robot. |
| `cecotec_conga.clean_rooms` | Clean the given `rooms` (ids or names) now, in that order, optionally `twice`. |
| `cecotec_conga.set_cleaning_options` | Clean twice, carpet turbo, do-not-disturb hours. |
| `cecotec_conga.set_zones` | Replace all virtual walls (2 points), no-go zones (`nogo`) and no-mop zones (`nomop`). |
| `cecotec_conga.update_room` | Rename a room and/or set its floor type. |
| `cecotec_conga.merge_rooms` | Merge two neighbouring rooms. |
| `cecotec_conga.split_room` | Split a room along a line, optionally naming the new room. |
| `cecotec_conga.delete_room` | Delete a room: its floor joins the neighbouring room `into`. |
| `cecotec_conga.delete_map` | Delete the robot's map (cannot be undone). |
| `cecotec_conga.start_mapping` | Explore the house and build a new map; it replaces the old one when the robot finishes. |
| `cecotec_conga.go_to_point` | Send the robot to a point and keep it there. |
| `cecotec_conga.set_empty_point` | Set or remove the emptying point and its options (see below). |
| `cecotec_conga.go_to_empty_point` | Send the robot to the emptying point now. |

Example — clean the kitchen and the dining room twice:

```yaml
action: cecotec_conga.clean_rooms
data:
  rooms: [10, 11]
  twice: true
```

### Notes on walls and zones

- The robot only keeps out of *areas*: a two-point wall is stored but ignored while cleaning. The integration sends each wall as a 10 cm no-go strip along the line, which the robot respects.
- The robot answers "OK" to every change but ignores one sent a few seconds after the previous. The integration spaces the commands, compares the robot's map with what was asked and sends the list again if needed.
- Home Assistant keeps a copy of the walls and zones and sends it again when the robot reconnects and every 30 minutes (only for the same map).
- A scheduled clean does **not** use the walls and zones of the map: the robot only keeps out of the ones stored inside each schedule. The integration copies the current walls and zones into every schedule, and writes the schedules again whenever you change them.

## Dashboard card

`examples/schedules_card_template.js` is a [button-card](https://github.com/custom-cards/button-card) template meant for a wall tablet. It shows the schedules and opens a full-screen editor with three tabs: schedules, clean now and options, and map.

![Map editor](docs/map_editor.png)

In the map tab you can:

- **Zoom and move the map**: pinch with two fingers, drag with two fingers (or one when zoomed), or use the + / − buttons. Taps never add a point when you meant to drag.
- **Draw** a virtual wall (two taps), a no-go zone or a no-mop zone (two opposite corners). Walls drawn almost straight are straightened.
- **Edit** a wall or zone: tap it on the map (or *Edit* in the list), drag the yellow handles to resize it or the blue one to move it.
- **Delete** a wall or zone: *Delete*, then *Sure?* within 5 seconds.
- **Rooms**: rename, floor type, merge two rooms, delete a room (choose the neighbour that takes its floor), create a room by splitting one.
- **Map**: build a new map or delete it (both ask for confirmation).
- **Emptying point**: place it, *Go now*, *Move*, *Remove*.

To add it:

1. Install button-card from HACS (Frontend).
2. Add a card to your dashboard with this configuration, pasting the whole content of `examples/schedules_card_template.js` between `[[[` and `]]]`:

   ```yaml
   type: custom:button-card
   entity: sensor.<robot>_schedules   # the robot's Schedules sensor
   show_icon: false
   show_name: false
   show_state: false
   triggers_update:
     - sensor.<robot>_schedules
     - image.<robot>_map
   tap_action:
     action: none
   custom_fields:
     x: |
       [[[ ...content of schedules_card_template.js... ]]]
   extra_styles: >
     #container ha-icon{width:auto !important;flex:none !important;display:inline-flex;margin:0 !important}
   styles:
     card: [padding: 0, background: none, border: none, box-shadow: none, height: 230px]
     grid: [grid-template-areas: '"x"', grid-template-columns: 1fr, grid-template-rows: 1fr]
     custom_fields:
       x: [pointer-events: auto, text-align: left, height: 100%]
   ```

The card finds the map entity of the same robot by itself; set `variables: {map_entity: image.xxx}` to choose another one. The labels of the card are in Spanish.

A simple map card:

```yaml
type: picture-entity
entity: image.<robot>_map
show_state: false
show_name: false
```

## Emptying point

The 4690 has no dust bin sensor, so Home Assistant counts the m² cleaned since the last time you pressed **Dust bin emptied** and marks the bin as full at the threshold (300 m² by default).

If you set an emptying point, when the bin is full and the robot finishes cleaning it goes to that point instead of docking and waits there. Press **Dust bin emptied** (on the dashboard or by voice) and it goes back to the base.

- The robot's "go to point" command is refused while it is charging, so when you send it from the base it first starts and then gets the point (you will see it turn on itself for a few seconds).
- On arrival the robot cleans a square of about 1.5 × 1.5 m and then turns home; that turn is cancelled, so it waits. The target is shifted so the square ends on your point. If it stops a bit off, adjust `square_half` (x) and `offset_y` (y) with `cecotec_conga.set_empty_point`.
- `only_when`: the automatic trip only happens while all the given entities are on, for example someone at home and your notification hours:

  ```yaml
  action: cecotec_conga.set_empty_point
  data:
    only_when:
      - binary_sensor.someone_home
      - schedule.notification_hours
  ```

- To protect the battery, while waiting the robot goes back to the base after 3 hours or when the battery drops to 20 %.

## Voice messages

The robot only ships voice files in English and Mandarin; with the language set to Spanish it falls back to a beep. The *Voz* select installs a small service on the robot (over SSH) that listens to the robot's own log and, for each spoken message, plays the chosen voice instead:

| Option | What you hear |
| --- | --- |
| *Personalizada* | Your own recordings from `/mnt/UDISK/audio/custom/`, with the robot's file names (for example `sound_auto_clean_start.mp3`). Messages without a recording stay silent. |
| *Inglés* / *Mandarín* | The robot's built-in voices. |
| *Solo pitido* | Just the beep. |
| *Silencio* | Nothing. |

- The firmware beep is muted while a voice is active, so it does not cut the recordings.
- Quiet hours set on the robot are respected.
- Messages handled so far: start, pause, stop and finish cleaning, going home, stuck (wheel lifted), cannot find the base and locating. The service writes `/mnt/UDISK/log/conga_voice_bridge.log`, where messages without a recording show as `no recording`.
- To add a recording, copy an MP3 with the robot's file name into `/mnt/UDISK/audio/custom/`.

## Uninstalling

Delete the integration from **Settings > Devices & services**. Home Assistant removes its block from the robot's `/etc/hosts` and restarts the robot's program, so the robot connects to the Cecotec cloud again and the official app works again.

If Home Assistant cannot reach the robot at that moment, restore it by hand over SSH:

```sh
cp /mnt/UDISK/conga_hosts.original /etc/hosts
killall RobotApp
```

## Robot maintenance tools

The `tools` folder has optional SSH utilities for the robot. They are not needed by the integration.

### Connection watchdog

Some robots keep running but lose their server connection (now the connection to Home Assistant). The watchdog is a small script installed on the robot that checks that connection every minute. After 3 failed checks in a row it restarts the robot's main program (`RobotApp`), and if it does not come back within 60 seconds it reboots the robot.

- It only acts when the robot is docked or idle, never while cleaning or returning.
- At most 3 recoveries per hour.
- Its log is kept in `/mnt/UDISK/log/conga_cloud_watchdog.log`.

Windows: run `tools/install_watchdog_windows.bat` and enter the robot's IP (`remove_watchdog_windows.bat` removes it).

Command line:

```bash
python tools/install_watchdog.py --host 192.168.1.75
python tools/remove_watchdog.py --host 192.168.1.75
```

### Known SSH passwords

| Models | User | Password |
| --- | --- | --- |
| Conga 3090 | `root` | `3irobotics` |
| Conga 3x90, 4090, 4690, 5490 family | `root` | `@3I#sc$RD%xm^2S&` |

Source: <https://congatudo.cloud/installation/robot-setup/>. If neither works, the robot may have a custom password or SSH disabled, or the IP may belong to another device.

## Troubleshooting

- **The robot does not connect after setup.** Check that nothing else uses ports 8001, 8002, 8006 and 9090 on the Home Assistant host, that the "IP address of this Home Assistant" is reachable from the robot, and that Home Assistant's IP has not changed (reconfigure if it did).
- **`ssh_error` during setup.** Wrong IP or password, or SSH disabled on the robot.
- **A wall or zone disappeared.** Home Assistant restores its saved copy when the robot reconnects; if you deleted it from the card, draw it again.
- **Debug logs.** Add to `configuration.yaml`:

  ```yaml
  logger:
    logs:
      custom_components.cecotec_conga: debug
  ```

  The logs contain the commands exchanged with the robot. There are no passwords or Cecotec credentials in them.

## Upgrading from 2.x (cloud mode)

Version 3.0.0 removed the Cecotec cloud mode: no Cecotec account, login or cloud polling any more.

- Entries already in local mode keep working.
- An entry that used the cloud shows a repair issue. Open the integration, choose **⋮ > Reconfigure** and enter the robot's IP to move it to local mode; entities and their history are kept.
- The `create_room_plan` service was removed; use `set_schedules` (or the dashboard card) instead.

## Credits and license

The local protocol, the map decoder and the map renderer are based on [Clean Assistant](https://github.com/miguelsg29/clean-assistant) (MIT License, see `custom_components/cecotec_conga/local/LICENSE.clean-assistant`). The research in [conga-4690-homeassistant](https://github.com/jooooov/conga-4690-homeassistant) documents the same flow on a rooted 4690.

This project is developed in personal time. If it helps you, you can [support it here](https://www.paypal.com/donate/?business=U4AJUCKZXT5PE&no_recurring=0&currency_code=EUR).

MIT License. See `LICENSE.md`.
