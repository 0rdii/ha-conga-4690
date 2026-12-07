"""SSH helpers that point the robot at the local cloud.

Everything here is blocking (paramiko): call it from an executor.

The robot keeps a copy of its original /etc/hosts in /mnt/UDISK, and the
redirect lives between two marker lines, so switching back to the Cecotec cloud
only removes that block.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

_LOGGER = logging.getLogger(__name__)

# Known factory default root passwords of the 3irobotix robots (see README).
DEFAULT_PASSWORDS = ("@3I#sc$RD%xm^2S&", "3irobotics")

HOSTS_FILE = "/etc/hosts"
HOSTS_BACKUP = "/mnt/UDISK/conga_hosts.original"
DEVICE_CONFIG = "/mnt/UDISK/config/device_config.ini"
MARK_BEGIN = "# >>> cecotec_conga local cloud >>>"
MARK_END = "# <<< cecotec_conga local cloud <<<"

# Every Cecotec/3irobotix name the 4690 family is known to use. The ones the
# local cloud does not serve (logs, statistics) are redirected too, so nothing
# reaches the Cecotec servers.
CLOUD_HOSTNAMES = (
    "tcp-cecotec.3irobotix.net",
    "web-cecotec.3irobotix.net",
    "web-eu.3irobotix.net",
    "cecotec-ota.3irobotix.net",
    "eu-ota.3irobotix.net",
    "cecotec.ota.3irobotix.net",
    "cecotec.das.3irobotix.net",
    "cecotec-das.3irobotix.net",
    "cecotec.log.3irobotix.net",
    "cecotec-log.3irobotix.net",
    "cecotec.fas.3irobotix.net",
    "cecotec-upgrade.3irobotix.net",
    "cecotec.download.3irobotix.net",
    "cecotec-download.3irobotix.net",
    "eu.das.3irobotics.net",
    "eu.log.3irobotics.net",
    "eu.ota.3irobotics.net",
)


class RobotSSHError(RuntimeError):
    """Raised when the robot cannot be reached or changed over SSH."""


def _paramiko():
    try:
        import paramiko  # type: ignore
    except ImportError as exc:  # pragma: no cover - installed by the manifest
        raise RobotSSHError("paramiko is not installed") from exc
    return paramiko


class RobotSSH:
    def __init__(self, host: str, password: str | None = None, user: str = "root") -> None:
        self._host = host
        self._password = password or None
        self._user = user

    def _connect(self):
        paramiko = _paramiko()
        candidates = [self._password] if self._password else list(DEFAULT_PASSWORDS)
        last_error: Exception | None = None
        for candidate in candidates:
            client = paramiko.SSHClient()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            try:
                client.connect(
                    self._host,
                    username=self._user,
                    password=candidate,
                    timeout=10,
                    banner_timeout=15,
                    auth_timeout=15,
                    look_for_keys=False,
                    allow_agent=False,
                )
                return client
            except paramiko.AuthenticationException as exc:
                last_error = exc
                client.close()
            except Exception as exc:  # noqa: BLE001 - network errors
                client.close()
                raise RobotSSHError(f"Cannot reach the robot at {self._host}: {exc}") from exc
        raise RobotSSHError(f"SSH login to {self._host} failed: {last_error}")

    @staticmethod
    def _run(client, command: str, timeout: int = 30) -> str:
        _, stdout, stderr = client.exec_command(command, timeout=timeout)
        out = stdout.read().decode("utf-8", "replace")
        err = stderr.read().decode("utf-8", "replace")
        return out + err

    @staticmethod
    def _write(client, path: str, content: str) -> None:
        channel = client.get_transport().open_session()
        quoted = path.replace("'", "'\"'\"'")
        channel.exec_command(f"cat > '{quoted}.tmp' && mv '{quoted}.tmp' '{quoted}'")
        channel.sendall(content.encode("utf-8"))
        channel.shutdown_write()
        status = channel.recv_exit_status()
        if status != 0:
            raise RobotSSHError(f"Could not write {path} on the robot (exit {status})")

    # --------------------------------------------------------------- API
    def read_identity(self) -> dict[str, Any]:
        """Robot identifiers from its device_config.ini."""
        client = self._connect()
        try:
            text = self._run(client, f"cat {DEVICE_CONFIG} 2>/dev/null")
            mac = self._run(client, "cat /sys/class/net/wlan0/address 2>/dev/null").strip()
        finally:
            client.close()
        return parse_device_config(text, mac)

    def local_cloud_target(self) -> str | None:
        """IP the robot is currently redirected to, or None if it uses the cloud."""
        client = self._connect()
        try:
            hosts = self._run(client, f"cat {HOSTS_FILE}")
        finally:
            client.close()
        block = _extract_block(hosts)
        if not block:
            return None
        match = re.search(r"^\s*(\d+\.\d+\.\d+\.\d+)\s", block, re.M)
        return match.group(1) if match else None

    def enable_local_cloud(self, server_ip: str, restart: bool = True) -> None:
        """Redirect the Cecotec names to `server_ip` and restart RobotApp."""
        if not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", server_ip or ""):
            raise RobotSSHError(f"Invalid server IP: {server_ip!r}")
        client = self._connect()
        try:
            hosts = self._run(client, f"cat {HOSTS_FILE}")
            # Keep the robot's own original file once, before the first change.
            self._run(client, f"[ -f {HOSTS_BACKUP} ] || cp {HOSTS_FILE} {HOSTS_BACKUP}")
            lines = [MARK_BEGIN] + [f"{server_ip} {name}" for name in CLOUD_HOSTNAMES] + [MARK_END]
            new_hosts = _strip_block(hosts).rstrip("\n") + "\n" + "\n".join(lines) + "\n"
            if new_hosts != hosts:
                self._write(client, HOSTS_FILE, new_hosts)
                self._run(client, "sync")
            if restart:
                self._restart_robotapp(client)
        finally:
            client.close()

    def disable_local_cloud(self, restart: bool = True) -> None:
        """Remove the redirect so the robot uses the Cecotec cloud again."""
        client = self._connect()
        try:
            hosts = self._run(client, f"cat {HOSTS_FILE}")
            stripped = _strip_block(hosts)
            if stripped != hosts:
                self._write(client, HOSTS_FILE, stripped)
                self._run(client, "sync")
            if restart:
                self._restart_robotapp(client)
        finally:
            client.close()

    def apply_voice(self, mode: str, bridge: str, init: str) -> None:
        """Install or update the voice bridge and select its voice.

        The bridge only adds a script and a boot service; RobotApp and its
        configuration are left untouched.
        """
        client = self._connect()
        try:
            changed = False
            for path, content in (
                ("/mnt/UDISK/bin/conga_voice_bridge.sh", bridge),
                ("/etc/init.d/conga_voice", init),
            ):
                if self._run(client, f"cat '{path}' 2>/dev/null") != content:
                    self._run(client, "mkdir -p /mnt/UDISK/bin")
                    self._write(client, path, content)
                    self._run(client, f"chmod +x '{path}'")
                    changed = True
            self._run(client, "mkdir -p /mnt/UDISK/audio/custom /mnt/UDISK/config")
            self._write(client, "/mnt/UDISK/config/conga_voice_mode", f"{mode}\n")
            running = "conga_voice_bridge.sh" in self._run(
                client, "cat /proc/[0-9]*/cmdline 2>/dev/null | tr '\\0' ' '"
            )
            if changed or not running:
                self._run(client, "/etc/init.d/conga_voice enable; /etc/init.d/conga_voice stop; sleep 1; /etc/init.d/conga_voice start")
        finally:
            client.close()

    def restart_robotapp(self) -> None:
        client = self._connect()
        try:
            self._restart_robotapp(client)
        finally:
            client.close()

    def _restart_robotapp(self, client) -> None:
        """Kill RobotApp so it reconnects with the new hosts file.

        The firmware respawns it (the cloud watchdog relies on the same
        behaviour). If it does not come back within a minute, reboot.
        """
        self._run(client, "pid=$(pidof RobotApp); [ -n \"$pid\" ] && kill -9 $pid; true")
        for _ in range(12):
            time.sleep(5)
            if self._run(client, "pidof RobotApp").strip():
                _LOGGER.info("RobotApp restarted on the robot")
                return
        _LOGGER.warning("RobotApp did not restart; rebooting the robot")
        try:
            self._run(client, "sync; reboot", timeout=5)
        except Exception:  # noqa: BLE001 - the connection drops on reboot
            pass


def parse_device_config(text: str, mac: str = "") -> dict[str, Any]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line or line.strip().startswith(("#", ";", "[")):
            continue
        key, value = line.split("=", 1)
        values[key.strip().lower()] = value.strip().strip('"')

    def first(*keys: str) -> str:
        for key in keys:
            if values.get(key):
                return values[key]
        return ""

    ident: dict[str, Any] = {}
    did = first("device_id", "deviceid", "did", "id")
    if did:
        try:
            ident["did"] = int(float(did))
        except ValueError:
            pass
    sn = first("sn", "device_sn", "serial", "username")
    if sn:
        ident["sn"] = sn
    factory = first("factory_id", "factoryid")
    if factory:
        try:
            ident["factory_id"] = str(int(float(factory)))
        except ValueError:
            ident["factory_id"] = factory
    project = first("project_type", "projecttype")
    if project:
        ident["project_type"] = project
    ident_mac = first("mac", "device_mac") or mac
    if ident_mac:
        ident["mac"] = ident_mac.upper()
    if ident.get("did"):
        ident["userid"] = ident["did"]
    return ident


def _extract_block(hosts: str) -> str:
    match = re.search(re.escape(MARK_BEGIN) + r"\n(.*?)" + re.escape(MARK_END), hosts, re.S)
    return match.group(1) if match else ""


def _strip_block(hosts: str) -> str:
    return re.sub(r"\n?" + re.escape(MARK_BEGIN) + r".*?" + re.escape(MARK_END) + r"\n?", "\n", hosts, flags=re.S)
