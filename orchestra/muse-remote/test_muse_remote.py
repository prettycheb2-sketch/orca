"""Runs the app against a fake Strata and a fake nvidia-smi. `python3 test_muse_remote.py`"""
import http.client
import json
import os
import socket
import stat
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

import hub
import muse_remote

FAKE_STRATA = '''#!{py}
import sys, os, json, subprocess, time, pathlib
home = pathlib.Path({home!r}); args = sys.argv[1:]
with open(home / "calls", "a") as f: f.write(json.dumps(args) + "\\n")
pid = home / "pid"
def kill():
    if pid.exists():
        os.kill(int(pid.read_text()), 9); pid.unlink()
if "--stop" in args: kill(); sys.exit()
if (home / "fail").exists(): print("not enough memory"); sys.exit(3)
kill()
code = 200 if (home / "nokey").exists() else 401
src = """
import http.server
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(s): s.send_response(%d); s.send_header("Content-Length","0"); s.end_headers()
    def log_message(s,*a): pass
http.server.HTTPServer.allow_reuse_address=True
http.server.HTTPServer(("127.0.0.1",{port}),H).serve_forever()""" % code
time.sleep(float(os.environ.get("FAKE_DELAY", "0.3")))
p = subprocess.Popen([sys.executable, "-c", src], start_new_session=True)
pid.write_text(str(p.pid)); print("serving")
'''
FAKE_SMI = '#!/bin/sh\necho "NVIDIA GeForce RTX 5080, 12, 15012, 16303, 51, 88.4, 360.00, 250.00, 400.00, 360.00"\n'


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def script(path, body):
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


class FakePC:
    def __init__(self, home):
        self.home = home

    def touch(self):
        pass

    def sleep(self):
        (self.home / "slept").touch()

    shutdown = sleep


def make_hub(pc_port):
    config = json.loads((Path(__file__).parent / "hub.example.json").read_text(encoding="utf-8"))
    config.update(port=free_port(), allowed_logins=["me@example.com"], allowed_hosts=["mac.ts.net"],
                  pc_url=f"http://127.0.0.1:{pc_port}", pc_ip="127.0.0.1", broadcasts=["127.0.0.1"])
    h = hub.Hub(config)
    h.pings = lambda: False
    server = ThreadingHTTPServer(("127.0.0.1", config["port"]), hub.make_handler(h))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return h, server


def make(home, port=None):
    home = Path(home)
    muse_port = free_port()
    config = json.loads((Path(__file__).parent / "config.example.json").read_text(encoding="utf-8"))
    config.update(port=port or free_port(), allowed_logins=["me@example.com"], allowed_hosts=["pc.ts.net"],
                  strata=[script(home / "strata", FAKE_STRATA.format(py=sys.executable, home=str(home), port=muse_port))],
                  nvidia_smi=script(home / "smi", FAKE_SMI), muse_url=f"http://127.0.0.1:{muse_port}",
                  run_defaults=str(home / "run-defaults.json"), launch_dir=str(home), sampling_supported=True,
                  power_request_file=str(home / "missing" / "limit.txt"))
    muse = muse_remote.Muse(config, home / "data", start_timeout=20)
    server = ThreadingHTTPServer(("127.0.0.1", config["port"]), muse_remote.make_handler(muse, FakePC(home)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return muse, server


class Remote(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.muse, self.server = make(self.home)
        self.port = self.muse.config["port"]

    def tearDown(self):
        self.wait()
        self.muse.strata(["launch", "--stop"], 10)
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def wait(self):
        end = time.time() + 30
        while self.muse.phase and time.time() < end:
            time.sleep(0.05)

    def call(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"X-Muse-Remote": "1", **{k.replace("_", "-"): v for k, v in headers.items()}}
        c.request(method, path, json.dumps(body) if body is not None else None, h)
        r = c.getresponse()
        data = r.read()
        return r.status, (json.loads(data) if "json" in r.getheader("Content-Type") else data)

    def calls(self):
        return [json.loads(x) for x in (self.home / "calls").read_text().splitlines()]

    def test_on_then_off(self):
        self.assertEqual(self.call("POST", "/api/on", {})[0], 202)
        self.assertEqual(self.call("POST", "/api/off", {})[0], 409)
        self.wait()
        state = self.call("GET", "/api/state")[1]
        self.assertEqual((state["phase"], state["error"], state["applied"]["context"]), ("on", None, 128))
        self.call("POST", "/api/off", {})
        self.wait()
        state = self.call("GET", "/api/state")[1]
        self.assertEqual((state["phase"], state["error"], state["applied"]), ("off", None, None))

    def test_settings_reach_strata(self):
        (self.home / "run-defaults.json").write_text('{"aliases": ["keep"], "sampling": {"top_p": 0.9}}')
        self.call("POST", "/api/on", {})
        self.wait()
        change = {"model": "Q4", "context": 32, "vram_mib": 12288, "idle_min": 30, "temperature": 0.4, "thinking": "short"}
        self.assertEqual(self.call("POST", "/api/settings", {"settings": change, "restart": True})[0], 202)
        self.wait()
        args = self.calls()[-1]
        self.assertIn("GLIMMER_VRAM_GIB=12", args)
        self.assertEqual(args[args.index("--save-preset") + 1], "MuseRemoteQ4")
        self.assertEqual(json.loads((self.home / "museremoteq4.json").read_text()), {"sampling": {"temperature": 0.4}})
        self.assertEqual(args[args.index("--context") + 1], "32k")
        self.assertIn("idle-unload=1800", args)
        self.assertEqual(json.loads((self.home / "run-defaults.json").read_text()),
                         {"aliases": ["keep"], "sampling": {"top_p": 0.9}, "reasoning_budget_tokens": 1024})
        self.call("POST", "/api/settings", {"settings": {"idle_min": 0, "temperature": None, "vram_mib": 0}, "restart": True})
        self.wait()
        args = self.calls()[-1]
        self.assertIn("idle-unload=0", args)
        self.assertNotIn("GLIMMER_VRAM_GIB", " ".join(args))
        self.assertEqual(json.loads((self.home / "museremoteq4.json").read_text()), {"sampling": {}})
        self.assertEqual(muse_remote.Muse(self.muse.config, self.home / "data").settings["model"], "Q4")

    def test_bad_settings_are_refused(self):
        for bad in ({"model": "x"}, {"context": 7}, {"vram_mib": 99999}, {"vram_mib": "1"}, {"power_w": 900},
                    {"power_w": True}, {"temperature": 9}, {"nope": 1}, {"model": "Q4", "context": 128}, []):
            self.assertEqual(self.call("POST", "/api/settings", {"settings": bad})[0], 400, bad)

    def test_failure_is_shown(self):
        (self.home / "fail").touch()
        self.call("POST", "/api/on", {})
        self.wait()
        self.assertIn("not enough memory", self.call("GET", "/api/state")[1]["error"])

    def test_server_without_key_is_stopped(self):
        (self.home / "nokey").touch()
        self.call("POST", "/api/on", {})
        self.wait()
        state = self.call("GET", "/api/state")[1]
        self.assertEqual(state["phase"], "off")
        self.assertIn("키 없이", state["error"])

    def test_sleep_stops_muse_first(self):
        self.call("POST", "/api/on", {})
        self.wait()
        self.assertEqual(self.call("POST", "/api/pc/sleep", {})[0], 202)
        self.wait()
        self.assertTrue((self.home / "slept").exists())
        self.assertEqual(self.call("GET", "/api/state")[1]["phase"], "off")

    def test_hub_wakes_the_pc_then_muse(self):
        config = self.muse.config
        self.server.shutdown()
        self.server.server_close()
        h, hub_server = make_hub(config["port"])
        sent = []
        h.send_packets = lambda: sent.append(1)
        pc_port, self.port = self.port, h.config["port"]
        self.assertEqual(self.call("GET", "/api/state")[1]["pc"], "off")
        self.assertIn("Muse 리모컨".encode(), self.call("GET", "/")[1])
        self.assertEqual(self.call("POST", "/api/on", {})[0], 503)
        self.assertEqual(self.call("POST", "/api/pc/wake", {"muse_on": True})[1]["pc"], "waking")
        self.assertEqual(self.call("POST", "/api/pc/wake", {})[0], 409)
        self.server = ThreadingHTTPServer(("127.0.0.1", pc_port), muse_remote.make_handler(self.muse, FakePC(self.home)))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        end = time.time() + 20
        while (h.waking or self.muse.phase) and time.time() < end:
            time.sleep(0.1)
        state = self.call("GET", "/api/state")[1]
        self.assertEqual((state["pc"], state["phase"], state["hub"]), ("on", "on", True))
        self.assertTrue(sent)
        self.assertEqual(self.call("GET", "/api/state", Host="mac.ts.net", Tailscale_User_Login="x@example.com")[0], 403)
        hub_server.shutdown()
        hub_server.server_close()

    def test_screen(self):
        self.assertEqual(self.call("POST", "/api/screen/off", {})[0], 400)  # nobody signed in
        self.assertFalse(self.call("GET", "/api/screen")[1]["helper"])
        self.assertEqual(self.call("POST", "/api/screen/off", {})[1]["screen_ready"], True)
        self.call("GET", "/api/screen?busy=1")
        self.assertTrue(self.call("GET", "/api/state")[1]["screen_busy"])
        self.call("POST", "/api/settings", {"settings": {"screen_auto": False, "screen_min": 10}})
        self.assertEqual(self.call("GET", "/api/screen")[1],
                         {"muse_on": False, "auto": False, "minutes": 10, "force": False, "request": {"id": 1, "action": "off"}, "helper": True})
        self.assertEqual(self.call("POST", "/api/settings", {"settings": {"screen_min": 7}})[0], 400)

    def test_screen_turns_off_once_per_idle_spell(self):
        s = muse_remote.Screen.__new__(muse_remote.Screen)
        want = {"muse_on": True, "auto": True, "minutes": 5, "force": False, "request": {"id": 0, "action": None}}
        used, now, busy, done = [1000], [1000 + 299_000], [False], []
        s.handled, s.ask, s.last_input, s.in_use = None, lambda: want, lambda: used[0], lambda: busy[0]
        s.kernel32 = type("K", (), {"GetTickCount": staticmethod(lambda: now[0])})
        s.on = lambda: done.append("on")

        def off():
            s.handled = used[0]
            done.append("off")
        s.off = off
        s.step(None)
        self.assertEqual(done, [])
        now[0] += 2000
        busy[0] = True
        s.step(0)
        self.assertEqual(done, [])
        want["force"] = True
        s.step(0)
        s.step(0)
        self.assertEqual(done, ["off"])
        want["request"] = {"id": 1, "action": "on"}
        self.assertEqual(s.step(0), 1)
        self.assertEqual(done, ["off", "on"])
        want["muse_on"], used[0] = False, now[0]
        now[0] += 900_000
        s.step(1)
        self.assertEqual(done, ["off", "on"])

    def test_magic_packet(self):
        packet = hub.magic_packet("aa:bb-CC:dd:ee:0F")
        self.assertEqual((len(packet), packet[:12]), (102, b"\xff" * 6 + bytes.fromhex("aabbccddee0f")))
        self.assertRaises(ValueError, hub.magic_packet, "aa:bb")

    def test_only_the_owner_gets_in(self):
        get = lambda **h: self.call("GET", "/api/state", **h)[0]
        self.assertEqual(get(), 200)
        self.assertEqual(get(Host="pc.ts.net:8090", Tailscale_User_Login="me@example.com"), 200)
        self.assertEqual(get(Host="pc.ts.net:8090", Tailscale_User_Login="other@example.com"), 403)
        self.assertEqual(get(Host="pc.ts.net:8090"), 403)
        self.assertEqual(get(Host="evil.example"), 403)
        self.assertEqual(get(X_Forwarded_For="1.2.3.4"), 403)
        self.assertEqual(self.call("POST", "/api/off", {}, X_Muse_Remote="0")[0], 403)
        self.assertEqual(self.call("GET", "/config.json")[0], 404)


if __name__ == "__main__":
    unittest.main()
