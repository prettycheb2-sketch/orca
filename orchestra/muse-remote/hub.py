"""Muse 리모컨 hub: runs on the always-on Mac, shows the app and wakes the PC.

Everything about Muse is passed on to muse_remote.py on the PC. When the PC does not
answer, this can wake it with Wake-on-LAN packets sent from the same home network.
Same rules as on the PC: 127.0.0.1 only, other devices through `tailscale serve`.
"""
import json
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from muse_remote import HERE, Handler, read_json

FORWARDED = ("/api/on", "/api/off", "/api/settings", "/api/pc/sleep", "/api/pc/shutdown",
             "/api/screen/off", "/api/screen/on")
WAKE_LIMIT = 240


def magic_packet(mac):
    digits = re.sub(r"[^0-9A-Fa-f]", "", mac)
    if len(digits) != 12:
        raise ValueError(f"MAC 주소가 잘못됐어요: {mac}")
    return b"\xff" * 6 + bytes.fromhex(digits) * 16


class Hub:
    def __init__(self, config):
        self.config = config
        self.packets = [magic_packet(m) for m in config["macs"]]
        self.lock = threading.Lock()
        self.waking = None  # start time while a wake is running
        self.error = None
        # Straight to the PC: a system proxy would drop the tailnet identity.
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def ask_pc(self, path, body=None, timeout=6):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.config["pc_url"] + path, data,
                                         {"X-Muse-Remote": "1", "Content-Type": "application/json"})
        try:
            with self.http.open(request, timeout=timeout) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as err:
            if err.code >= 500:  # tailscale serve answers 502 when the app behind it is down
                raise OSError(f"HTTP {err.code}") from err
            return err.code, json.loads(err.read())

    def page(self):
        """The PC's own copy of the page, so updating the PC is enough. The local copy when it is away."""
        try:
            with self.http.open(self.config["pc_url"] + "/", timeout=3) as r:
                return r.read()
        except OSError:
            return (HERE / "index.html").read_bytes()

    def pings(self):
        """True when the PC itself is up on the home network, even before the app there runs."""
        wait = ["-W", "1"] if sys.platform.startswith("linux") else ["-t", "1"]
        return subprocess.run(["ping", "-c", "1", *wait, self.config["pc_ip"]], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, check=False).returncode == 0

    def state(self):
        try:
            code, state = self.ask_pc("/api/state")
            if code == 200:
                if not self.waking:
                    self.error = None
                return {**state, "hub": True, "pc": "on"}
            return {"hub": True, "pc": "refused", "error": state.get("error")}
        except (OSError, ValueError):
            pc = "waking" if self.waking else "booted" if self.pings() else "off"
            return {"hub": True, "pc": pc, "error": self.error,
                    "seconds": round(time.time() - self.waking) if self.waking else 0}

    def send_packets(self):
        for address in self.config["broadcasts"]:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                for packet in self.packets:
                    for port in (9, 7):
                        s.sendto(packet, (address, port))

    def wake(self, muse_on):
        with self.lock:
            if self.waking:
                return False
            self.waking, self.error = time.time(), None
        threading.Thread(target=self._wake, args=(muse_on,), daemon=True).start()
        return True

    def _wake(self, muse_on):
        try:
            end = time.time() + WAKE_LIMIT
            while time.time() < end:
                self.send_packets()
                try:
                    code, state = self.ask_pc("/api/state", timeout=4)
                except (OSError, ValueError):
                    time.sleep(3)
                    continue
                if code == 200:
                    if muse_on and state["phase"] == "off":
                        self.ask_pc("/api/on", {})
                    return
                raise RuntimeError(state.get("error") or "PC가 요청을 거절했어요.")
            raise RuntimeError("PC는 켜졌지만 리모컨이 답하지 않아요. PC에 로그인해 주세요." if self.pings()
                               else "PC가 깨어나지 않았어요. 전원 플러그와 랜선, 원격 부팅 설정을 확인해 주세요.")
        except (OSError, RuntimeError, ValueError) as err:
            self.error = str(err)
        finally:
            self.waking = None


def make_handler(hub):
    class HubHandler(Handler):
        config = hub.config

        def get_state(self):
            return hub.state()

        def do_GET(self):
            if self.path == "/" and self.allowed():
                return self.send(200, hub.page(), "text/html; charset=utf-8")
            super().do_GET()

        def post(self, body):
            if self.path == "/api/pc/wake":
                if not hub.wake(body.get("muse_on") is True):
                    return 409, {"error": "이미 PC를 켜는 중이에요."}
                return 202, hub.state()
            if self.path not in FORWARDED:
                return 404, {"error": "없는 주소예요."}
            try:
                code, answer = hub.ask_pc(self.path, body, timeout=20)
            except OSError:
                return 503, {"error": "PC에 연결하지 못했어요."}
            return code, {**answer, "hub": True, "pc": "on"}

    return HubHandler


def main():
    config = read_json(HERE / "hub.json", None)
    if config is None:
        sys.exit("hub.json이 없어요. hub.example.json을 복사해서 채워 주세요.")
    ThreadingHTTPServer(("127.0.0.1", config["port"]), make_handler(Hub(config))).serve_forever()


if __name__ == "__main__":
    main()
