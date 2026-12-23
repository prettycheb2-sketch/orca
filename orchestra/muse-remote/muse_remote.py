"""Muse 리모컨: a small web app that turns Strata's Muse on and off and sets its limits.

Listens on 127.0.0.1 only. Other devices reach it through `tailscale serve`, which adds
the Tailscale-User-Login header; requests from any other login are refused.
Standard library only.
"""
import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LAUNCH_KEYS = ("model", "context", "vram_mib", "idle_min", "temperature", "thinking")
THINKING = {"short": 1024, "medium": 4096, "long": None}
IDLE_CHOICES = (0, 10, 30, 60, 120)
SCREEN_CHOICES = (1, 3, 5, 10, 30)
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/icon.png": ("icon.png", "image/png"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
}


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return default


def allow_shutdown():
    """Turn on this process's SeShutdownPrivilege, which Windows asks for before sleep. Accounts have it, switched off."""
    from ctypes import wintypes as w

    class Privileges(ctypes.Structure):  # TOKEN_PRIVILEGES with one entry
        _fields_ = [("count", w.DWORD), ("luid_low", w.DWORD), ("luid_high", w.LONG), ("attributes", w.DWORD)]

    kernel, advapi = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("advapi32", use_last_error=True)
    kernel.GetCurrentProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    advapi.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
    advapi.LookupPrivilegeValueW.argtypes = [w.LPCWSTR, w.LPCWSTR, ctypes.c_void_p]
    advapi.AdjustTokenPrivileges.argtypes = [w.HANDLE, w.BOOL, ctypes.c_void_p, w.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    token = w.HANDLE()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 0x28, ctypes.byref(token)):  # ADJUST_PRIVILEGES | QUERY
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        new = Privileges(1, 0, 0, 2)  # SE_PRIVILEGE_ENABLED
        if not advapi.LookupPrivilegeValueW(None, "SeShutdownPrivilege", ctypes.byref(new, 4)):
            raise ctypes.WinError(ctypes.get_last_error())
        # Succeeds even when nothing was granted, so the error code has to be 0 as well.
        if not advapi.AdjustTokenPrivileges(token, False, ctypes.byref(new), 0, None, None) or ctypes.get_last_error():
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(token)


class Server(ThreadingHTTPServer):
    # On Windows address reuse lets a second copy (boot task and sign-in shortcut) share the port. It has to fail there.
    allow_reuse_address = sys.platform != "win32"


class PC:
    """Sleep, shutdown and keep-awake for the Windows PC this app runs on."""
    KEEP_AWAKE = 30 * 60

    def __init__(self, muse):
        self.muse = muse
        self.awake_until = time.time() + self.KEEP_AWAKE

    def touch(self):
        self.awake_until = time.time() + self.KEEP_AWAKE

    def keep_awake(self):
        """Windows sleeps again about two minutes after a wake nobody touched, and may sleep under a working Muse."""
        last = time.time()
        while True:
            now = time.time()
            if now - last > 90:  # the clock jumped: the PC just woke up
                self.touch()
            last = now
            if now < self.awake_until or self.muse.phase or self.muse.probe() != "off":
                ctypes.windll.kernel32.SetThreadExecutionState(0x00000001)  # ES_SYSTEM_REQUIRED, resets the idle timer
            time.sleep(30)

    def sleep(self):
        allow_shutdown()
        suspend = ctypes.WinDLL("powrprof").SetSuspendState
        suspend.argtypes, suspend.restype = [ctypes.c_ubyte] * 3, ctypes.c_ubyte
        # hibernate=False, force=False, disable wake events=False
        if not suspend(False, False, False):
            raise RuntimeError("PC를 절전으로 바꾸지 못했어요.")

    def shutdown(self):
        # /t 0 on purpose: any longer delay implies /f, which throws away unsaved work.
        subprocess.run(["shutdown", "/s", "/t", "0"], check=True, timeout=20, creationflags=NO_WINDOW)


class Screen:
    """Turns the PC's monitors off while Muse is on and nobody uses the PC. The PC and Muse keep running.

    Only a process in the signed-in user's session can do this, so it works as a client of the app: a thread
    when the app itself runs there, or a second copy of the program when the app was started at boot.
    """
    def __init__(self, port):
        self.url = f"http://127.0.0.1:{port}/api/screen"
        self.user32, self.kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
        self.handled = None  # the last input we already turned the screen off for

    def in_user_session(self):
        session = ctypes.c_ulong()
        self.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session))
        return session.value != 0

    def ask(self):
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"{self.url}?busy={int(self.in_use())}", timeout=10) as r:
            return json.loads(r.read())

    def last_input(self):
        info = (ctypes.c_uint * 2)(8, 0)  # LASTINPUTINFO
        self.user32.GetLastInputInfo(ctypes.byref(info))
        return info[1]

    def in_use(self):
        """True while a video, call or game asks Windows to keep the display on."""
        flags = ctypes.c_ulong()
        ctypes.WinDLL("powrprof").CallNtPowerInformation(16, None, 0, ctypes.byref(flags), 4)  # SystemExecutionState
        return bool(flags.value & 2)  # ES_DISPLAY_REQUIRED

    def off(self):
        self.handled = self.last_input()
        # WM_SYSCOMMAND, SC_MONITORPOWER, 2 = off. To every window, without waiting for a stuck one.
        self.user32.SendMessageTimeoutW(ctypes.c_void_p(0xFFFF), 0x0112, ctypes.c_size_t(0xF170), ctypes.c_ssize_t(2),
                                        0x0002, 1000, None)

    def on(self):
        for step in (1, -1):  # a tiny mouse move wakes the monitors
            self.user32.mouse_event(0x0001, step, 0, 0, 0)

    def step(self, last_request):
        want = self.ask()
        request = want["request"]
        if last_request is not None and request["id"] != last_request:
            (self.off if request["action"] == "off" else self.on)()
        elif want["auto"] and want["muse_on"]:
            used = self.last_input()
            idle = ((self.kernel32.GetTickCount() - used) & 0xFFFFFFFF) / 1000
            if used != self.handled and idle >= want["minutes"] * 60 and (want["force"] or not self.in_use()):
                self.off()
        return request["id"]

    def loop(self):
        last, answered, clock = None, time.monotonic(), time.time()
        while time.monotonic() - answered < 60:
            if time.time() - clock > 90:  # the PC just woke up and may have lit the monitors without any input
                self.handled, answered = None, time.monotonic()
            clock = time.time()
            try:
                last = self.step(last)
                answered = time.monotonic()
            except (OSError, ValueError, KeyError):
                last = None  # the app restarted: its request numbers start again
            time.sleep(3)


class Muse:
    def __init__(self, config, data_dir, start_timeout=900):
        self.config = config
        self.data = Path(data_dir)
        self.data.mkdir(parents=True, exist_ok=True)
        self.start_timeout = start_timeout
        self.models = {m["id"]: m for m in config["models"]}
        self.job = threading.Lock()
        self.phase = None  # "starting" / "stopping" while a job runs
        self.error = None
        self.gpu_cache = (0.0, None)
        self.gpu_lock = threading.Lock()
        first = config["models"][0]
        self.settings = {
            "model": first["id"], "context": first["default_context"], "vram_mib": 0,
            "power_w": 0, "idle_min": 0, "temperature": None, "thinking": "long",
            "autostart": False, "screen_auto": True, "screen_min": 5, "screen_force": False,
        }
        self.screen_request = {"id": 0, "action": None}
        self.screen_seen = -60.0  # when the screen helper last asked
        self.screen_busy = False  # some program asks Windows to keep the display on
        saved = read_json(self.data / "settings.json", {})
        try:
            self.settings = self.validate(saved)
        except ValueError as err:
            self.error = f"저장된 설정을 읽지 못해 기본값으로 시작했어요: {err}"
        self.applied = read_json(self.data / "applied.json", None)

    # ---- settings
    def validate(self, changes):
        if not isinstance(changes, dict):
            raise ValueError("설정 형식이 잘못됐어요.")
        unknown = set(changes) - set(self.settings)
        if unknown:
            raise ValueError(f"모르는 설정이에요: {', '.join(sorted(unknown))}")
        s = {**self.settings, **changes}
        if s["model"] not in self.models:
            raise ValueError("없는 모델이에요.")
        if s["context"] not in self.models[s["model"]]["contexts"]:
            raise ValueError("이 모델에서 고를 수 없는 기억 길이예요.")
        for key in ("vram_mib", "power_w"):
            if type(s[key]) is not int or s[key] < 0:
                raise ValueError("한도 값이 잘못됐어요.")
        if s["idle_min"] not in IDLE_CHOICES:
            raise ValueError("자동 끄기 시간이 잘못됐어요.")
        if s["thinking"] not in THINKING:
            raise ValueError("생각 길이가 잘못됐어요.")
        t = s["temperature"]
        if t is not None and (type(t) not in (int, float) or not 0 <= t <= 1.5):
            raise ValueError("창의성 값이 잘못됐어요.")
        if any(type(s[key]) is not bool for key in ("autostart", "screen_auto", "screen_force")):
            raise ValueError("켜기/끄기 값이 잘못됐어요.")
        if s["screen_min"] not in SCREEN_CHOICES:
            raise ValueError("화면 끄기 시간이 잘못됐어요.")
        gpu = self.gpu()
        if gpu and s["vram_mib"] and not 4096 <= s["vram_mib"] <= gpu["mem_total"]:
            raise ValueError("그래픽 메모리 한도가 범위를 벗어났어요.")
        if gpu and s["power_w"] and not gpu["power_min"] <= s["power_w"] <= gpu["power_max"]:
            raise ValueError("전력 한도가 범위를 벗어났어요.")
        return s

    def save(self, changes):
        self.settings = self.validate(changes)
        write_json(self.data / "settings.json", self.settings)

    def set_applied(self, value):
        self.applied = value
        write_json(self.data / "applied.json", value)

    # ---- status
    def probe(self):
        """'on' = answers and asks for a key, 'open' = answers without a key, 'off' = no answer."""
        try:
            with urllib.request.urlopen(self.config["muse_url"] + "/v1/models", timeout=3):
                return "open"
        except urllib.error.HTTPError as err:
            return "on" if err.code in (401, 403) else "off"
        except OSError:
            return "off"

    def gpu(self):
        with self.gpu_lock:
            at, value = self.gpu_cache
            if time.monotonic() - at < 1.5:
                return value
            fields = ("name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,"
                      "power.limit,power.min_limit,power.max_limit,power.default_limit")
            try:
                out = subprocess.run(
                    [self.config["nvidia_smi"], f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
                    capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW, check=True).stdout
                name, *nums = [p.strip() for p in out.splitlines()[0].split(",")]
                nums = [round(float(n)) for n in nums]
                keys = ("load", "mem_used", "mem_total", "temp", "power", "power_limit",
                        "power_min", "power_max", "power_default")
                value = {"name": name, **dict(zip(keys, nums))}
            except (OSError, subprocess.SubprocessError, ValueError, IndexError):
                value = None
            self.gpu_cache = (time.monotonic(), value)
            return value

    def power_ready(self):
        return Path(os.path.expandvars(self.config["power_request_file"])).parent.is_dir()

    def state(self):
        phase = self.phase or self.probe()
        # Muse was stopped outside the app: the remembered launch settings no longer hold.
        if phase == "off" and self.applied is not None:
            self.set_applied(None)
        return {
            "page": hashlib.sha256((HERE / "index.html").read_bytes()).hexdigest()[:12], "phase": phase, "error": self.error, "settings": self.settings, "applied": self.applied,
            "screen_ready": self.screen_ready(), "screen_busy": self.screen_busy, "gpu": self.gpu(), "power_ready": self.power_ready(),
            "sampling": bool(self.config.get("sampling_supported")),
            "models": [{k: m.get(k) for k in ("id", "label", "detail", "contexts", "default_context", "slow_from")}
                       for m in self.config["models"]],
        }

    def screen_ready(self):
        return time.monotonic() - self.screen_seen < 30

    def screen_state(self, busy):
        self.screen_busy = busy
        ready, self.screen_seen = self.screen_ready(), time.monotonic()
        return {"muse_on": self.probe() != "off", "auto": self.settings["screen_auto"],
                "minutes": self.settings["screen_min"], "force": self.settings["screen_force"], "request": self.screen_request, "helper": ready}

    def screen(self, action):
        if not self.screen_ready():
            raise ValueError("PC에 로그인되어 있어야 화면을 켜고 끌 수 있어요.")
        self.screen_request = {"id": self.screen_request["id"] + 1, "action": action}
        return True

    # ---- actions
    def strata(self, args, timeout):
        # A file, not a pipe: the server Strata leaves running would hold a pipe open.
        log = self.data / "strata.log"
        with open(log, "wb") as out:
            code = subprocess.run([*self.config["strata"], *args], stdin=subprocess.DEVNULL, stdout=out,
                                  stderr=subprocess.STDOUT, timeout=timeout, creationflags=NO_WINDOW).returncode
        text = log.read_text(encoding="utf-8", errors="replace")
        lines = [re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", ln).strip() for ln in text.splitlines()]
        return code, " ".join([ln for ln in lines if ln][-3:])[:400]

    def launch_name(self, model_id):
        return self.models[model_id].get("preset") or self.config["preset"]

    def launch_args(self, s):
        model = self.models[s["model"]]
        args = ["launch", "--preset", self.config["preset"], *model["args"], "--context", f"{s['context']}k"]
        # Strata refuses to start another model under a launch name that is taken, so each model has its own.
        # The key still comes from the base preset.
        if self.launch_name(s["model"]) != self.config["preset"]:
            args += ["--save-preset", self.launch_name(s["model"])]
        if s["vram_mib"]:
            # The Muse engine ignores --vram-reserve-mib; this is its own budget setting. Without the second one
            # it fills whatever memory is still free with faster copies of the weights and goes over the budget.
            args += ["--set", f"GLIMMER_VRAM_GIB={s['vram_mib'] / 1024:g}", "--set", "GLIMMER_DISABLE_IQ_REPACK=1"]
        # Always sent: Strata keeps the last value for this launch name, so 0 has to be said too.
        args += ["--set", f"idle-unload={s['idle_min'] * 60}"]
        return [*args, "--restart", "--yes", "--no-tui"]

    def write_run_defaults(self, s):
        if not self.config.get("sampling_supported"):
            return
        path = Path(os.path.expandvars(self.config["run_defaults"]))
        data = read_json(path, {})
        budget = THINKING[s["thinking"]]
        if budget is None:
            data.pop("reasoning_budget_tokens", None)
        else:
            data["reasoning_budget_tokens"] = budget
        write_json(path, data)
        self.write_temperature(s)

    def write_temperature(self, s):
        """The launch's own run config wins over run-defaults.json, so the temperature goes there."""
        slug = re.sub(r"[^a-z0-9]+", "-", self.launch_name(s["model"]).lower())
        path = Path(os.path.expandvars(self.config["launch_dir"])) / f"{slug}.json"
        data = read_json(path, None)
        if data is None:
            if s["temperature"] is None:
                return
            data = {}
        sampling = data.setdefault("sampling", {})
        if sampling.get("temperature") == s["temperature"]:
            return
        if s["temperature"] is None:
            sampling.pop("temperature", None)
        else:
            sampling["temperature"] = s["temperature"]
        # Written in place: the file holds the access key and keeps its permissions this way.
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    def set_power(self, watts):
        """Ask the elevated scheduled task to set the limit. 0 = the card's default."""
        gpu = self.gpu()
        if not gpu or not self.power_ready():
            return
        target = watts or gpu["power_default"]
        if gpu["power_limit"] == target:
            return
        Path(os.path.expandvars(self.config["power_request_file"])).write_text(str(target), encoding="ascii")
        subprocess.run(["schtasks", "/run", "/tn", self.config["power_task"]], capture_output=True,
                       timeout=20, creationflags=NO_WINDOW, check=True)
        for _ in range(20):
            time.sleep(0.5)
            self.gpu_cache = (0.0, None)
            now = self.gpu()
            if now and now["power_limit"] == target:
                return
        raise RuntimeError("전력 한도가 적용되지 않았어요. PC에서 전력 조절 설정을 다시 해 주세요.")

    def wait_for(self, wanted, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.probe() in wanted:
                return True
            time.sleep(1)
        return False

    def stop_strata(self):
        current = (self.applied or self.settings)["model"]
        name = self.launch_name(current if current in self.models else self.settings["model"])
        for args in (["launch", "--stop", "--preset", name], ["launch", "--stop"]):
            _, tail = self.strata(args, 200)
            if self.wait_for(("off",), 3 if "Nothing" in tail else 20):
                self.set_applied(None)
                return
        raise RuntimeError(f"Muse가 꺼지지 않았어요. {tail}")

    def _start(self):
        s = dict(self.settings)
        args = self.launch_args(s)
        if self.probe() != "off":
            # Strata does not restart for a changed temperature or thinking budget, so stop it first.
            self.stop_strata()
        self.write_run_defaults(s)
        code, tail = self.strata(args, self.start_timeout)
        if code:
            raise RuntimeError(f"Muse를 켜지 못했어요. {tail}")
        if not self.wait_for(("on", "open"), self.start_timeout):
            raise RuntimeError(f"Muse가 제시간에 켜지지 않았어요. {tail}")
        if self.probe() == "open":
            self.stop_strata()
            raise RuntimeError("접속 키 없이 열려서 안전하게 다시 껐어요. PC의 프리셋에 키가 있는지 확인해 주세요.")
        self.set_applied({k: s[k] for k in LAUNCH_KEYS})
        self.set_power(s["power_w"])

    def _stop(self):
        self.stop_strata()
        self.set_power(0)

    def run(self, phase, action):
        """Start one background job. False when another one is still running."""
        if not self.job.acquire(blocking=False):
            return False
        self.phase, self.error = phase, None

        def work():
            try:
                action()
            except subprocess.TimeoutExpired:
                self.error = "Strata가 너무 오래 응답하지 않았어요."
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as err:
                self.error = str(err)
            finally:
                self.phase = None
                self.job.release()

        threading.Thread(target=work, daemon=True).start()
        return True

    def leave(self, action):
        """Stop Muse first: a model on the graphics card does not survive sleep."""
        def work():
            if self.probe() != "off":
                self._stop()
            action()
        return self.run("leaving", work)

    def start(self):
        return self.run("starting", self._start)

    def stop(self):
        return self.run("stopping", self._stop)

    def update(self, changes, restart):
        if self.phase:
            return False
        self.save(changes)
        if self.probe() == "off":
            return True
        if restart:
            return self.start()
        return self.run("saving", lambda: self.set_power(self.settings["power_w"]))


class Handler(BaseHTTPRequestHandler):
    """Checks who is asking and serves the page. Subclasses set `config` and answer the API."""
    server_version = "MuseRemote"
    config = None

    def log_message(self, *args):
        pass

    def allowed(self):
        port = self.config["port"]
        host = (self.headers.get("Host") or "").lower()
        login = self.headers.get("Tailscale-User-Login")
        if host in (f"127.0.0.1:{port}", f"localhost:{port}") and login is None and "X-Forwarded-For" not in self.headers:
            return True
        return (host.rsplit(":", 1)[0] in [h.lower() for h in self.config["allowed_hosts"]]
                and (login or "").lower() in [x.lower() for x in self.config["allowed_logins"]])

    def send(self, code, body, kind="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.allowed():
            return self.send(403, {"error": "이 기기나 계정은 쓸 수 없어요."})
        if self.path == "/api/state":
            return self.send(200, self.get_state())
        if self.path in STATIC:
            name, kind = STATIC[self.path]
            return self.send(200, (HERE / name).read_bytes(), kind)
        self.send(404, {"error": "없는 주소예요."})

    def do_POST(self):
        # The custom header makes browsers block the call from any other site.
        if not self.allowed() or self.headers.get("X-Muse-Remote") != "1":
            return self.send(403, {"error": "이 기기나 계정은 쓸 수 없어요."})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if size > 10_000:
                raise ValueError("요청이 너무 커요.")
            code, answer = self.post(json.loads(self.rfile.read(size) or b"{}"))
        except (ValueError, KeyError, TypeError) as err:
            code, answer = 400, {"error": str(err) or "잘못된 요청이에요."}
        self.send(code, answer)


def make_handler(muse, pc):
    class MuseHandler(Handler):
        config = muse.config

        def get_state(self):
            return muse.state()

        def do_GET(self):
            if self.path.split("?")[0] == "/api/screen" and self.allowed():
                return self.send(200, muse.screen_state(self.path.endswith("?busy=1")))
            super().do_GET()

        def post(self, body):
            pc.touch()
            if self.path == "/api/on":
                ok = muse.start()
            elif self.path == "/api/off":
                ok = muse.stop()
            elif self.path == "/api/settings":
                ok = muse.update(body["settings"], body.get("restart") is True)
            elif self.path in ("/api/screen/off", "/api/screen/on"):
                ok = muse.screen(self.path.rsplit("/", 1)[1])
            elif self.path == "/api/pc/sleep":
                ok = muse.leave(pc.sleep)
            elif self.path == "/api/pc/shutdown":
                ok = muse.leave(pc.shutdown)
            else:
                return 404, {"error": "없는 주소예요."}
            if not ok:
                return 409, {"error": "앞의 작업이 끝난 뒤에 다시 눌러 주세요."}
            return 202, muse.state()

    return MuseHandler


def main():
    config = read_json(HERE / "config.json", None)
    if config is None:
        sys.exit("config.json이 없어요. config.example.json을 복사해서 채워 주세요.")
    muse = Muse(config, HERE / "data")
    pc = PC(muse)
    screen = Screen(config["port"]) if sys.platform == "win32" else None
    try:
        server = Server(("127.0.0.1", config["port"]), make_handler(muse, pc))
    except OSError:
        # Already running, perhaps from boot and outside this session: stay only to handle the screen for it.
        if screen and screen.in_user_session() and not screen.ask()["helper"]:
            return screen.loop()
        raise
    if screen:
        if screen.in_user_session():
            threading.Thread(target=screen.loop, daemon=True).start()
        threading.Thread(target=pc.keep_awake, daemon=True).start()
    if muse.settings["autostart"] and muse.probe() == "off":
        muse.start()
    server.serve_forever()


if __name__ == "__main__":
    main()
