# Cecotec Conga 4690 for Home Assistant

Custom Home Assistant integration for the Cecotec Conga 4690 robot vacuum.

This integration connects to the Cecotec/3irobotix cloud used by the official mobile app and exposes the robot in Home Assistant as a vacuum entity with useful controls and sensors.

## Disclaimer

This project is an independent community integration. It is not affiliated with, endorsed by, sponsored by or supported by Cecotec.

## Features

- Vacuum entity with start, pause, stop and return-to-base controls.
- Fan speed control from the vacuum entity.
- Water level control for mopping mode.
- Cleaning plan start buttons.
- Connection, battery, cleaning time, cleaned area, map name, house name and current room sensors.
- Spanish, English and Catalan translations.
- UI setup through Home Assistant config flow.

## Preview

![Cecotec Conga 4690 in Home Assistant](assets/home-assistant-device.png)

## Installation With HACS

1. Open HACS in Home Assistant.
2. Go to Integrations.
3. Open the three-dot menu and choose Custom repositories.
4. Add this repository URL.
5. Select Integration as the category.
6. Install Cecotec Conga 4690.
7. Restart Home Assistant.
8. Add the integration from Settings > Devices & services.

## Manual Installation

Copy the `custom_components/cecotec_conga` folder into your Home Assistant `custom_components` directory:

```text
config/custom_components/cecotec_conga
```

Restart Home Assistant, then add the integration from Settings > Devices & services.

## Configuration

The integration asks for the same account credentials used by the Cecotec mobile app.

The cloud service may allow only one active session at a time. If the mobile app is opened, Home Assistant can be logged out temporarily; the integration retries login automatically when needed.

## Local Mode (No Cecotec Cloud)

In local mode Home Assistant replaces the Cecotec cloud. The robot connects to Home Assistant instead of the Cecotec servers, so it keeps working when the cloud loses the robot or its maps, and the map is shown in Home Assistant as an image entity.

Requirements:

- SSH enabled on the robot (the same access the cloud watchdog uses).
- Ports 8001, 8002, 8006 and 9090 free on the Home Assistant host.

How it works:

1. During setup the integration logs in to the robot over SSH and reads its identifiers from `/mnt/UDISK/config/device_config.ini`.
2. It adds a marked block to the robot's `/etc/hosts` that points the Cecotec/3irobotix host names to Home Assistant (the original file is kept in `/mnt/UDISK/conga_hosts.original`) and restarts `RobotApp`.
3. Home Assistant answers the robot's OTA request with "no update" and a directory that points to itself, accepts its TLS WebSocket on port 9090, logs it in, receives its status and map, and sends commands the same way the cloud forwards them from the app.

While local mode is on, the official Cecotec app cannot reach the robot.

Setup:

- New robot: **Settings > Devices & services > Add integration > Cecotec Conga 4690 > Local**.
- Existing cloud entry: open the integration, choose **Reconfigure**, select **Local** and enter the robot IP. Entities and their history are kept. The same screen switches back to the cloud.
- Deleting a local entry removes the `/etc/hosts` block, so the robot goes back to the Cecotec cloud.

The local protocol, the map decoder and the map renderer are based on [Clean Assistant](https://github.com/miguelsg29/clean-assistant) (MIT License, see `custom_components/cecotec_conga/local/LICENSE.clean-assistant`). The research in [conga-4690-homeassistant](https://github.com/jooooov/conga-4690-homeassistant) documents the same flow on a rooted 4690.

### Schedules, rooms and options in local mode

- Schedules are kept in Home Assistant (the `Schedules` sensor shows them) and copied into the robot, which runs them on its own. They keep working when Home Assistant is down. On first use, the schedules already saved in the robot (for example from the Cecotec app) are imported.
- Services: `cecotec_conga.set_schedules` (replace all plans), `cecotec_conga.clean_rooms` (clean rooms now) and `cecotec_conga.set_cleaning_options` (clean twice, turbo on carpets, do-not-disturb hours).
- `examples/schedules_card_template.js` is a button-card template with an editor for a tablet dashboard: schedules, clean now and options, and a map tab (pinch to zoom, drag to pan).

### Map, walls, zones and rooms in local mode

- Virtual walls, no-go zones and no-mop zones are stored in the robot, so it respects them when Home Assistant is down. The robot only keeps out of areas, so a wall is sent as a 10 cm no-go strip along the line.
- The robot answers OK to every change but drops one sent a few seconds after the previous, so each list is checked against the map and sent again if needed. Home Assistant also keeps a copy and restores it when the robot reconnects without it.
- Services: `cecotec_conga.set_zones` (replace all walls and zones), `update_room` (name, floor type), `merge_rooms`, `split_room` (optionally naming the new room), `delete_room` (its floor joins a neighbouring room; the image entity lists each room's `neighbors`), `delete_map` and `start_mapping` (the new map is saved when the robot finishes and replaces the old one).
- Emptying point: mark it in the map tab (or `cecotec_conga.set_empty_point`). When the dust bin counter is full and the robot finishes cleaning, it goes there instead of the base and waits; pressing **Dust bin emptied** sends it home. `go_to_point` / `go_to_empty_point` send it there now. The firmware's `set_navigation` command (keys `mapid`, `ctrl_value`, `point_x`, `point_y`) is refused while charging, so the robot first leaves the base; on arrival it cleans a square around the target and then heads home, which is cancelled so it waits. The target is offset so the square ends on the point (`square_half` and `offset_y`, measured 0.75 m and 0.25 m on a 4690). `only_when` limits the automatic trip to times when the given entities are on (for example someone home and notice hours); while waiting, the robot goes home after 3 hours or at 20 % battery.
- The map image entity exposes `calibration_points`, `width`, `height`, `rooms` and `zones` so a dashboard can turn taps into robot coordinates.

## Robot Maintenance Tools

The `tools` folder includes optional SSH utilities for the robot. They do not contain a fixed IP address; if you leave the password empty they try the known factory default passwords listed below. They are not required for the Home Assistant integration to work.

### Cloud Watchdog

Some Conga robots keep the local Linux system running but lose the cloud connection used by the official app and this integration. The watchdog is a small script installed on the robot that checks that cloud connection every minute. After 3 failed checks in a row it restarts the robot's main program (`RobotApp`); if `RobotApp` does not come back within 60 seconds, it reboots the robot.

Safety limits:

- It only acts when the robot is docked or idle. While cleaning, returning to base, stuck or in error it leaves the robot alone.
- At most 3 recoveries per hour.
- Its log is kept in `/mnt/UDISK/log/conga_cloud_watchdog.log`, so it survives reboots.

### Windows Step By Step

1. Find your robot IP address in your router device list. It will usually look like `192.168.1.xxx`.
2. Download this repository and unzip it.
3. Open the `tools` folder.
4. Double-click `install_watchdog_windows.bat`.
5. Enter the robot IP address when asked.
6. Wait until the script says `Watchdog installed.` and `Watchdog running`.

The Windows launcher uses Python if it is already installed, installs the `paramiko` version the robot needs, and logs in as `root` with the factory default password of the 4690 family. If you changed the robot password, edit `SSH_PASSWORD` at the top of the `.bat` file.

To remove the watchdog later, double-click `remove_watchdog_windows.bat` and enter the same IP.

### Command Line

Install the watchdog:

```bash
python tools/install_watchdog.py --host 192.168.1.75
```

Remove the watchdog:

```bash
python tools/remove_watchdog.py --host 192.168.1.75
```

### Known SSH Passwords

These are known default passwords used by Conga/3irobotix robots. Your robot must already have SSH enabled.

| Models | User | Password |
| --- | --- | --- |
| Conga 3090 | `root` | `3irobotics` |
| Conga 3x90, 4090, 4690, 5490 family | `root` | `@3I#sc$RD%xm^2S&` |

Source for the documented defaults: <https://congatudo.cloud/installation/robot-setup/>

If neither password works, the robot may have a custom password, SSH may not be enabled, or the IP address may belong to a different device.

## Notes

- The cloud only reports the current cleaning session. "Total cleaned area" and "Total clean time" are accumulated and stored by Home Assistant, starting from the moment you install v1.0.4.
- Room cleaning buttons are intentionally not exposed in this release because the cloud API behavior is not reliable enough yet.
- Map rendering is only available in local mode.
- This integration has been tested with a Cecotec Conga 4690.

## Support

This project is developed and maintained in personal time. If it helps you, you can support future development here:

[Support the project](https://www.paypal.com/donate/?business=U4AJUCKZXT5PE&no_recurring=0&currency_code=EUR)

Contributions help cover development tools, testing resources and maintenance costs.

## License

MIT License. See `LICENSE.md`.
