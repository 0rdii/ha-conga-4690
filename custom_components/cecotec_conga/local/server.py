"""Local replacement for the Cecotec/3irobotix cloud.

The robot is redirected (through /etc/hosts on the robot, see robot_ssh.py) to
this server instead of the Cecotec cloud. It then:

1. asks the OTA service (port 8001) where the cloud services are. We answer
   "no update" plus a directory that points back to this server;
2. opens a TLS WebSocket to the control service (port 9090), logs in and sends
   its status (report_data) and map frames; we send commands the same way the
   cloud forwards them from the app (tag sweeper-transmit/to_bind);
3. uploads cleaning reports (ports 8002 HTTPS / 8006 HTTP); we accept them so it
   does not retry.

The protocol details follow Clean Assistant (MIT, https://github.com/miguelsg29/clean-assistant),
which confirmed them on the Conga 4690 family.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import socket
import ssl
import threading
import time
from typing import Any, Callable

from . import ws
from .mapdecode import decode_map

_LOGGER = logging.getLogger(__name__)

WS_MAGIC = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
CONTROL_HOST = "tcp-cecotec.3irobotix.net"
CONTROL_PORT = 9090
OTA_PORT = 8001
REPORT_TLS_PORT = 8002
REPORT_HTTP_PORT = 8006
AUX_PORTS = (OTA_PORT, REPORT_TLS_PORT, REPORT_HTTP_PORT)

# Startup queries are retried while the robot has not sent a map yet.
MAP_QUERY_ATTEMPTS = 8


def _now_ms() -> str:
    return str(int(time.time() * 1000))


def make_synthetic_jwt(did: int, factory_id: str) -> str:
    """JWT with a valid shape and a fake signature: the robot does not check it."""

    def b64url(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).decode().rstrip("=")

    header = {"typ": "JWT", "alg": "HS256"}
    payload = {
        "value": json.dumps(
            {
                "data": {"FACTORY_ID": str(factory_id)},
                "clientType": "ROBOT",
                "id": str(did),
                "resetCode": 0,
            }
        ),
        "version": None,
        "scope": None,
        "timestamp": None,
    }
    return (
        f"{b64url(json.dumps(header, separators=(',', ':')).encode())}."
        f"{b64url(json.dumps(payload, separators=(',', ':')).encode())}."
        "SYNTHETIC0SIGNATURE0NO0VALIDATION0NEEDED"
    )


def parse_identity(request: bytes) -> dict[str, Any]:
    """Identity the robot reveals in its own HTTP requests (OTA and reports)."""
    ident: dict[str, Any] = {}
    head, _, body = request.partition(b"\r\n\r\n")
    for line in head.split(b"\r\n"):
        low = line.lower()
        if low.startswith(b"id:"):
            try:
                ident["did"] = int(line.split(b":", 1)[1].strip())
            except ValueError:
                pass
        elif low.startswith(b"authorization:"):
            parts = line.split(b":", 1)[1].strip().split(b".")
            if len(parts) >= 2:
                try:
                    pad = parts[1] + b"=" * (-len(parts[1]) % 4)
                    inner = json.loads(json.loads(base64.urlsafe_b64decode(pad)).get("value") or "{}")
                    if inner.get("id"):
                        ident.setdefault("did", int(inner["id"]))
                    factory = (inner.get("data") or {}).get("FACTORY_ID")
                    if factory:
                        ident["factory_id"] = str(factory)
                except Exception:  # noqa: BLE001 - best effort
                    pass
    if body[:1] == b"{":
        try:
            data = json.loads(body.split(b"\x00", 1)[0].decode("latin1"))
            if data.get("username"):
                ident["sn"] = str(data["username"])
            if data.get("projectType"):
                ident["project_type"] = str(data["projectType"])
        except Exception:  # noqa: BLE001
            pass
    return ident


class LocalCloudServer:
    """Speaks the robot side of the 3irobotix cloud protocol."""

    def __init__(
        self,
        cert_path: str,
        key_path: str,
        identity: dict[str, Any],
        on_status: Callable[[dict[str, Any]], None] | None = None,
        on_map: Callable[[dict[str, Any]], None] | None = None,
        on_identity: Callable[[dict[str, Any]], None] | None = None,
        on_ack: Callable[[dict[str, Any]], None] | None = None,
        on_connect: Callable[[], None] | None = None,
    ) -> None:
        self._cert_path = cert_path
        self._key_path = key_path
        self.identity = dict(identity)
        self.on_status = on_status
        self.on_map = on_map
        self.on_identity = on_identity
        self.on_ack = on_ack
        self.on_connect = on_connect
        self._ctx: ssl.SSLContext | None = None
        self._listeners: list[socket.socket] = []
        self._robot: ssl.SSLSocket | None = None
        self._robot_ip: str | None = None
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._running = False
        self._got_map = False
        self._map_queries = 0
        self.connected_since: float | None = None
        self.last_message = 0.0
        self.last_map: dict[str, Any] | None = None
        self.last_map_time = 0.0

    # ------------------------------------------------------------------ API
    @property
    def robot_connected(self) -> bool:
        return self._robot is not None

    @property
    def robot_ip(self) -> str | None:
        return self._robot_ip

    def start(self) -> None:
        """Bind every port. Raises OSError if one is already in use."""
        self._running = True
        try:
            self._listeners.append(self._listen(CONTROL_PORT))
            for port in AUX_PORTS:
                self._listeners.append(self._listen(port))
        except OSError:
            self.stop()
            raise
        for sock in self._listeners:
            threading.Thread(
                target=self._accept_loop, args=(sock,), name=f"conga-local-{sock.getsockname()[1]}", daemon=True
            ).start()
        _LOGGER.info("Local Cecotec cloud listening on ports %s", [CONTROL_PORT, *AUX_PORTS])

    def stop(self) -> None:
        self._running = False
        for sock in self._listeners:
            try:
                sock.close()
            except OSError:
                pass
        self._listeners = []
        with self._lock:
            robot, self._robot = self._robot, None
        if robot is not None:
            try:
                robot.close()
            except OSError:
                pass

    def send(self, control: dict[str, Any]) -> bool:
        """Send a control object to the robot, as the cloud does for the app."""
        with self._lock:
            robot = self._robot
        if robot is None:
            return False
        message = {"tag": "sweeper-transmit/to_bind", "content": json.dumps(control, separators=(",", ":"))}
        try:
            with self._write_lock:
                ws.send(robot, json.dumps(message, separators=(",", ":")))
            _LOGGER.debug("-> robot %s", control)
            return True
        except OSError as exc:
            _LOGGER.warning("Could not send %s to the robot: %s", control.get("control"), exc)
            return False

    def request_map(self) -> None:
        userid = int(self.identity.get("userid") or self.identity.get("did") or 0)
        self.send({"control": "lock_device", "userid": userid})
        self.send({"control": "get_map", "mapid": 0, "type": 0, "mask": 1})
        map_id = int(self.identity.get("map_head_id") or 0)
        if map_id:
            self.send({"control": "getMapAll", "maplist": [{"map_id": map_id}]})

    # ------------------------------------------------------------ sockets
    def _tls(self) -> ssl.SSLContext:
        if self._ctx is None:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(self._cert_path, self._key_path)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            try:
                ctx.set_ciphers("ALL:@SECLEVEL=0")
            except ssl.SSLError:
                pass
            self._ctx = ctx
        return self._ctx

    @staticmethod
    def _listen(port: int) -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", port))
        sock.listen(10)
        return sock

    def _accept_loop(self, sock: socket.socket) -> None:
        port = sock.getsockname()[1]
        while self._running:
            try:
                conn, addr = sock.accept()
            except OSError:
                return
            target = self._handle_control if port == CONTROL_PORT else self._handle_http
            threading.Thread(target=target, args=(conn, addr[0], port), daemon=True).start()

    # ------------------------------------------------------- OTA/reports
    def _handle_http(self, conn: socket.socket, peer: str, port: int) -> None:
        try:
            # Blocking handshake straight away: the robot firmware does not
            # tolerate a peek or a timeout before the TLS handshake.
            if port != REPORT_HTTP_PORT:
                conn = self._tls().wrap_socket(conn, server_side=True)
            conn.settimeout(15)
            data = conn.recv(65536)
            if not data:
                return
            try:
                path = data.split(b"\r\n", 1)[0].split(b" ")[1].decode("latin1")
            except IndexError:
                path = ""
            ident = parse_identity(data)
            if ident:
                self._learn_identity(ident)
            if "/upgrade/try_upgrade" in path:
                body = json.dumps(
                    {
                        "code": 0,
                        "result": {
                            "targetUrls": [
                                f"wss://{CONTROL_HOST}:{CONTROL_PORT}",
                                f"https://web-cecotec.3irobotix.net:{REPORT_TLS_PORT}",
                                f"http://web-eu.3irobotix.net:{REPORT_HTTP_PORT}",
                            ]
                        },
                    }
                ).encode()
                _LOGGER.debug("OTA request from %s answered with the local directory", peer)
            else:
                if "/sweeper-report/" not in path:
                    _LOGGER.debug("Unknown request from %s on %s: %s", peer, port, path[:120])
                body = b'{"code":0,"result":true}'
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json;charset=UTF-8\r\n"
                b"Content-Length: " + str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n" + body
            )
        except (OSError, ssl.SSLError) as exc:
            _LOGGER.debug("HTTP request on %s from %s failed: %s", port, peer, exc)
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _learn_identity(self, ident: dict[str, Any]) -> None:
        changed = {k: v for k, v in ident.items() if v and self.identity.get(k) != v}
        if not changed:
            return
        self.identity.update(changed)
        self.identity.setdefault("userid", self.identity.get("did"))
        _LOGGER.debug("Learned robot identity fields: %s", sorted(changed))
        if self.on_identity:
            try:
                self.on_identity(dict(self.identity))
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Identity callback failed")

    # ------------------------------------------------------------ control
    def _handle_control(self, raw: socket.socket, peer: str, port: int) -> None:
        try:
            conn = self._tls().wrap_socket(raw, server_side=True)
        except (OSError, ssl.SSLError) as exc:
            _LOGGER.debug("TLS handshake with %s failed: %s", peer, exc)
            raw.close()
            return
        try:
            if not self._ws_handshake(conn):
                return
            with self._lock:
                old, self._robot = self._robot, conn
            if old is not None:
                try:
                    old.close()
                except OSError:
                    pass
            self._robot_ip = peer
            self.connected_since = time.time()
            self._got_map = False
            self._map_queries = 0
            _LOGGER.info("Conga connected to the local cloud from %s", peer)
            while self._running:
                opcode, payload = ws.read_frame(conn)
                if opcode is None or opcode == 0x8:
                    break
                if opcode == 0x9:
                    with self._write_lock:
                        ws.send(conn, payload or b"", opcode=0xA)
                    continue
                if payload:
                    self.last_message = time.time()
                    self._handle_message(conn, payload)
        except (OSError, ssl.SSLError, ValueError) as exc:
            _LOGGER.debug("Robot connection ended: %s", exc)
        finally:
            with self._lock:
                if self._robot is conn:
                    self._robot = None
                    self.connected_since = None
                    _LOGGER.info("Conga disconnected from the local cloud")
            try:
                conn.close()
            except OSError:
                pass

    @staticmethod
    def _ws_handshake(conn: ssl.SSLSocket) -> bool:
        request = ws.recv_http_headers(conn)
        key = None
        for line in request.split(b"\r\n"):
            if line.lower().startswith(b"sec-websocket-key:"):
                key = line.split(b":", 1)[1].strip().decode()
        if not key:
            return False
        accept = base64.b64encode(hashlib.sha1((key + WS_MAGIC).encode()).digest()).decode()
        conn.sendall(
            (
                "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                f"Connection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n"
            ).encode()
        )
        return True

    def _reply(self, conn: ssl.SSLSocket, message: dict[str, Any]) -> None:
        with self._write_lock:
            ws.send(conn, json.dumps(message, separators=(",", ":")))

    def _handle_message(self, conn: ssl.SSLSocket, payload: bytes) -> None:
        if payload.strip() == b"libuwsc":
            with self._write_lock:
                ws.send(conn, b"libuwsc")
            return
        if b"\x78\x9c" in payload and (b"syn_no_cache" in payload or b"sweeper-map" in payload):
            self._handle_map(payload)
            return
        try:
            message = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        service = str(message.get("service") or "")
        trace = str(message.get("traceId") or "")

        if service.endswith("auth/login"):
            self._reply(conn, self._login_response(trace))
            _LOGGER.debug("Robot logged in to the local cloud")
            self._startup_queries()
            if self.on_connect:
                try:
                    self.on_connect()
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Connect callback failed")
            return
        if service == "heart-beat":
            self._reply(conn, {"code": 0, "traceId": trace, "service": "heart-beat", "result": _now_ms()})
            return

        content = message.get("content")
        try:
            parsed = json.loads(content) if isinstance(content, str) and content else {}
        except json.JSONDecodeError:
            parsed = {}
        data = parsed.get("data") if isinstance(parsed, dict) else None
        if not isinstance(data, dict) and isinstance(parsed, dict) and parsed.get("control"):
            # Some replies carry the fields at the top level of the content.
            data = parsed

        # Acknowledge first, then react: the robot waits for the reply.
        if service.endswith("device/report_data"):
            self._reply(
                conn,
                {"code": 0, "traceId": trace, "service": "sweeper-robot-center/device/report_data", "result": True},
            )
            if isinstance(data, dict):
                _LOGGER.debug("report_data %s", str(data)[:500])
                self._apply_status(data)
            return
        if service.endswith("transmit/to_bind"):
            self._reply(
                conn, {"code": 0, "traceId": trace, "service": "sweeper-transmit/transmit/to_bind", "result": True}
            )
            if isinstance(data, dict) and data.get("control") not in (None, "status", "get_status"):
                _LOGGER.debug("<- robot %s", str(data)[:600])
            if isinstance(data, dict) and ("workMode" in data or data.get("control") in ("status", "get_status")):
                self._apply_status(data)
            if isinstance(data, dict) and data.get("control") and self.on_ack:
                try:
                    self.on_ack(data)
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Ack callback failed")
            return
        _LOGGER.debug("Other message %s: %s", service, payload[:400])
        self._reply(conn, {"code": 0, "traceId": trace, "service": service.split("?")[0], "result": True})

    def _login_response(self, trace: str) -> dict[str, Any]:
        ident = self.identity
        did = int(ident.get("did") or 0)
        userid = int(ident.get("userid") or did)
        factory = str(ident.get("factory_id") or "1003")
        sn = str(ident.get("sn") or "")
        return {
            "code": 0,
            "traceId": trace,
            "service": "sweeper-robot-center/auth/login",
            "result": {
                "data": {
                    "AUTH": make_synthetic_jwt(did, factory),
                    "FACTORY_ID": factory,
                    "USERNAME": sn,
                    "CONNECTION_TYPE": "sweeper",
                    "PROJECT_TYPE": str(ident.get("project_type") or "CECOTECCRL300-1001"),
                    "ROBOT_TYPE": "sweeper",
                    "SN": sn,
                    "MAC": str(ident.get("mac") or ""),
                    "BIND_LIST": json.dumps([str(userid)]),
                },
                "clientType": "ROBOT",
                "id": str(did),
                "resetCode": 0,
            },
        }

    def _startup_queries(self) -> None:
        # Put the robot clock in local time so its own schedules fire on time.
        offset = time.localtime().tm_gmtoff
        self.send({"control": "set_time", "timezone": int(offset), "time": int(time.time())})
        # The 4690 does not report its status on its own right after connecting.
        self.send(_get_status())
        self.request_map()

    def _apply_status(self, data: dict[str, Any]) -> None:
        if data.get("map_head_id"):
            self.identity["map_head_id"] = data["map_head_id"]
        if self.on_status:
            try:
                self.on_status(data)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Status callback failed")
        if not self._got_map and self._map_queries < MAP_QUERY_ATTEMPTS:
            self._map_queries += 1
            self.request_map()

    def _handle_map(self, payload: bytes) -> None:
        try:
            decoded = decode_map(payload)
        except Exception as exc:  # noqa: BLE001 - firmware variations
            _LOGGER.debug("Map frame not decoded: %s", exc)
            return
        self._got_map = True
        self.last_map = decoded
        self.last_map_time = time.time()
        if self.on_map:
            try:
                self.on_map(decoded)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Map callback failed")


def _get_status() -> dict[str, Any]:
    return {
        "control": "get_status",
        "result": -1,
        "type": -1,
        "value": -1,
        "ctrltype": -1,
        "is_open": -1,
        "begin_time": 1,
        "end_time": 1,
        "voiceMode": -1,
        "volume": -1,
        "isSave": -1,
    }
