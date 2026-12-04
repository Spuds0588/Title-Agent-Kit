#!/usr/bin/env python3
"""Minimal Chrome DevTools Protocol client (standard library only).

Title processors should not have to `pip install` anything, and Path B must not
download a 300 MB browser. So this module talks to the browser the user already
has, over a hand-rolled RFC 6455 client.

    from cdp import Chrome
    with Chrome(headless=True) as browser:
        browser.navigate("https://example.gov/")
        print(browser.evaluate("document.title"))
        browser.screenshot("/tmp/page.png")
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request
from typing import Any

CHROME_CANDIDATES = (
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/microsoft-edge",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)


def find_browser(preferred: str | None = None) -> str | None:
    if preferred:
        if os.path.isfile(preferred):
            return preferred
        found = shutil.which(preferred)
        if found:
            return found
    for candidate in CHROME_CANDIDATES:
        if os.path.isfile(candidate):
            return candidate
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    return None


class WebSocketError(RuntimeError):
    pass


class WebSocket:
    """Just enough RFC 6455 to speak CDP: text frames, ping/pong, close."""

    def __init__(self, host: str, port: int, path: str, timeout: float = 30.0):
        self.timeout = timeout
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self._buffer = b""
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        handshake = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(handshake.encode("ascii"))
        response = self._read_until(b"\r\n\r\n")
        if b"101" not in response.split(b"\r\n")[0]:
            raise WebSocketError(f"WebSocket handshake failed: {response[:120]!r}")

    # -- low level ---------------------------------------------------
    def _read_until(self, marker: bytes) -> bytes:
        data = self._buffer
        while marker not in data:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise WebSocketError("socket closed during handshake")
            data += chunk
        head, _, rest = data.partition(marker)
        self._buffer = rest
        return head + marker

    def _recv_exact(self, count: int) -> bytes:
        while len(self._buffer) < count:
            chunk = self.sock.recv(max(4096, count - len(self._buffer)))
            if not chunk:
                raise WebSocketError("socket closed")
            self._buffer += chunk
        data, self._buffer = self._buffer[:count], self._buffer[count:]
        return data

    @staticmethod
    def encode_frame(payload: bytes, opcode: int = 0x1, mask: bytes | None = None) -> bytes:
        mask = mask if mask is not None else os.urandom(4)
        header = bytearray([0x80 | opcode])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < (1 << 16):
            header.append(0x80 | 126)
            header += struct.pack("!H", length)
        else:
            header.append(0x80 | 127)
            header += struct.pack("!Q", length)
        header += mask
        masked = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
        return bytes(header) + masked

    def decode_frame(self, header: bytes, payload: bytes) -> tuple[int, bytes]:
        opcode = header[0] & 0x0F
        return opcode, payload

    def send(self, text: str) -> None:
        self.sock.sendall(self.encode_frame(text.encode("utf-8"), 0x1))

    def recv(self) -> str:
        fragments: list[bytes] = []
        while True:
            first = self._recv_exact(2)
            opcode = first[0] & 0x0F
            masked = bool(first[1] & 0x80)
            length = first[1] & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else None
            payload = self._recv_exact(length)
            if mask:
                payload = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))

            if opcode == 0x9:  # ping
                self.sock.sendall(self.encode_frame(payload, 0xA))
                continue
            if opcode == 0xA:  # pong
                continue
            if opcode == 0x8:  # close
                raise WebSocketError("server closed the socket")
            fragments.append(payload)
            if first[0] & 0x80:  # FIN
                return b"".join(fragments).decode("utf-8", "replace")

    def close(self) -> None:
        try:
            self.sock.sendall(self.encode_frame(b"", 0x8))
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


class CDPError(RuntimeError):
    pass


class Chrome:
    """Launches Chrome with a dedicated profile and drives one page target."""

    def __init__(
        self,
        binary: str | None = None,
        profile_dir: str | None = None,
        port: int = 9222,
        headless: bool = False,
        window_size: str = "1280,900",
    ):
        self.binary = find_browser(binary)
        if not self.binary:
            raise CDPError(
                "No Chrome/Edge found. Install Chrome, or set browser.chosen_binary "
                "in config/workspace.local.json."
            )
        self.profile_dir = profile_dir or os.path.join(tempfile.gettempdir(), "title-agent-kit-profile")
        self.port = port
        self.headless = headless
        self.window_size = window_size
        self.process: subprocess.Popen | None = None
        self.ws: WebSocket | None = None
        self._next_id = 0
        self._owns_profile = profile_dir is None

    # -- lifecycle ---------------------------------------------------
    def __enter__(self) -> "Chrome":
        self.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def start(self) -> None:
        os.makedirs(self.profile_dir, exist_ok=True)
        args = [
            self.binary,
            f"--remote-debugging-port={self.port}",
            f"--user-data-dir={self.profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate,OptimizationHints",
            f"--window-size={self.window_size}",
            "about:blank",
        ]
        if self.headless:
            args.insert(1, "--headless=new")
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            # CI containers run as root and cannot use Chrome's sandbox.
            args.append("--no-sandbox")
        if os.environ.get("TAK_CHROME_DISABLE_SHM"):
            args.append("--disable-dev-shm-usage")
        self.process = subprocess.Popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL
        )
        self.wait_for_port()

    def wait_for_port(self, timeout: float = 25.0) -> dict:
        deadline = time.time() + timeout
        last_error = ""
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/version", timeout=2) as response:
                    return json.loads(response.read().decode("utf-8"))
            except Exception as error:  # noqa: BLE001 - any failure means "not up yet"
                last_error = str(error)
                time.sleep(0.25)
        raise CDPError(f"Chrome did not expose its debugging port {self.port}: {last_error}")

    def close(self) -> None:
        if self.ws:
            self.ws.close()
            self.ws = None
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None

    # -- targets -----------------------------------------------------
    def _http_json(self, path: str, method: str = "GET"):
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method=method)
        with urllib.request.urlopen(request, timeout=10) as response:
            body = response.read().decode("utf-8", "replace")
        return json.loads(body) if body.strip().startswith(("{", "[")) else body

    def list_pages(self) -> list[dict]:
        return [t for t in self._http_json("/json/list") if t.get("type") == "page"]

    def page_ids(self) -> set:
        """Ids of every page target, so a click that opens a tab is visible."""
        try:
            return {target.get("id") for target in self.list_pages()}
        except Exception:  # noqa: BLE001 - a browser mid-restart has no targets
            return set()

    def follow_popup(self, before: set) -> str | None:
        """Attach to a page target that appeared since `before`.

        Scott's tax detail opens from a dropdown option in a new tab; staying on
        the results tab would read the grid and never see the tax page.
        """
        try:
            pages = self.list_pages()
        except Exception:  # noqa: BLE001
            return None
        fresh = [target for target in pages if target.get("id") not in before]
        if not fresh:
            return None
        target = fresh[-1]
        self.attach(target=target)
        time.sleep(1.0)
        return target.get("url")

    def attach(self, url: str | None = None, target: dict | None = None) -> dict:
        """Reuse one page target (single window, as the polite rules require)."""
        pages = self.list_pages()
        if not pages:
            try:
                self._http_json("/json/new?about:blank", method="PUT")
            except Exception:  # noqa: BLE001 - older Chrome uses GET
                self._http_json("/json/new?about:blank")
            time.sleep(0.4)
            pages = self.list_pages()
        if not pages:
            raise CDPError("Chrome exposed no page target")
        if target is None:
            target = pages[0]
        if self.ws is not None:
            try:
                self.ws.close()
            except Exception:  # noqa: BLE001 - closing a dead socket
                pass
        ws_url = target["webSocketDebuggerUrl"]
        path = ws_url.split(f"127.0.0.1:{self.port}", 1)[-1]
        self.ws = WebSocket("127.0.0.1", self.port, path)
        self.call("Page.enable")
        self.call("Runtime.enable")
        if url:
            self.navigate(url)
        return target

    # -- protocol ----------------------------------------------------
    def call(self, method: str, params: dict | None = None, timeout: float = 45.0) -> Any:
        if self.ws is None:
            self.attach()
        self._next_id += 1
        message_id = self._next_id
        self.ws.send(json.dumps({"id": message_id, "method": method, "params": params or {}}))
        started = time.time()
        while True:
            if time.time() - started > timeout:
                raise CDPError(f"timeout waiting for {method}")
            message = json.loads(self.ws.recv())
            if message.get("id") != message_id:
                continue  # event, not our reply
            if "error" in message:
                raise CDPError(f"{method}: {message['error'].get('message')}")
            return message.get("result", {})

    # -- page helpers ------------------------------------------------
    def navigate(self, url: str, settle: float = 0.6, timeout: float = 30.0) -> None:
        self.call("Page.navigate", {"url": url})
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                state = self.evaluate("document.readyState")
            except CDPError:
                state = "loading"
            if state == "complete":
                break
            time.sleep(0.2)
        if settle:
            time.sleep(settle)

    def evaluate(self, expression: str, await_promise: bool = True) -> Any:
        result = self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": await_promise,
                "userGesture": True,
            },
        )
        if result.get("exceptionDetails"):
            detail = result["exceptionDetails"]
            raise CDPError(f"JS error: {detail.get('text')} {detail.get('exception', {}).get('description', '')}")
        return result.get("result", {}).get("value")

    def wait_for_selector(self, selector: str, timeout: float = 15.0) -> bool:
        deadline = time.time() + timeout
        expression = (
            "(() => {const el = document.querySelector(%s); "
            "return !!el && !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);})()"
            % json.dumps(selector)
        )
        while time.time() < deadline:
            try:
                if self.evaluate(expression):
                    return True
            except CDPError:
                pass
            time.sleep(0.25)
        return False

    def fill(self, selector: str, value: str) -> None:
        """Set a field the way frameworks notice (React/Angular/ASP.NET)."""
        script = """
        (() => {
          const el = document.querySelector(%s);
          if (!el) { return false; }
          el.scrollIntoView({block: 'center'});
          el.focus();
          const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
          const setter = Object.getOwnPropertyDescriptor(proto, 'value');
          if (setter && setter.set) { setter.set.call(el, %s); } else { el.value = %s; }
          el.dispatchEvent(new Event('input', {bubbles: true}));
          el.dispatchEvent(new Event('change', {bubbles: true}));
          el.dispatchEvent(new KeyboardEvent('keyup', {bubbles: true}));
          return true;
        })()
        """ % (json.dumps(selector), json.dumps(value), json.dumps(value))
        if not self.evaluate(script):
            raise CDPError(f"selector not found: {selector}")

    def type_text(self, selector: str, value: str, delay: float = 0.03) -> None:
        """Type like a person, one real key event per character.

        Aumentum's masked PIN input (`tr-masked-text-input`) only commits its
        Angular model on keydown carrying a virtual key code. `fill()` leaves the
        field looking full while the form stays invalid and Search stays disabled.
        """
        focused = self.evaluate(
            "(() => {const el = document.querySelector(%s); if (!el) return false; "
            "el.scrollIntoView({block: 'center'}); el.focus(); return true;})()"
            % json.dumps(selector)
        )
        if not focused:
            raise CDPError(f"selector not found: {selector}")
        for char in value:
            code = ord(char.upper())
            base = {"key": char, "windowsVirtualKeyCode": code, "nativeVirtualKeyCode": code}
            self.call("Input.dispatchKeyEvent",
                      {"type": "keyDown", "text": char, "unmodifiedText": char, **base})
            self.call("Input.dispatchKeyEvent", {"type": "keyUp", **base})
            time.sleep(delay)

    def click(self, selector: str) -> None:
        script = """
        (() => {
          const el = document.querySelector(%s);
          if (!el) { return false; }
          el.scrollIntoView({block: 'center'});
          el.click();
          return true;
        })()
        """ % json.dumps(selector)
        if not self.evaluate(script):
            raise CDPError(f"selector not found: {selector}")

    def press(self, key: str, selector: str | None = None) -> None:
        """Keyboard input via CDP so ASP.NET postbacks and Enter-to-search work."""
        codes = {
            "Enter": (13, "Enter"),
            "Tab": (9, "Tab"),
            "Escape": (27, "Escape"),
            "ArrowDown": (40, "ArrowDown"),
        }
        if key not in codes:
            raise CDPError(f"unsupported key: {key}")
        if selector:
            self.evaluate(
                "(() => {const el = document.querySelector(%s); if (el) {el.focus();} return !!el;})()"
                % json.dumps(selector)
            )
        virtual_key, text = codes[key]
        base = {"windowsVirtualKeyCode": virtual_key, "nativeVirtualKeyCode": virtual_key, "key": text}
        self.call("Input.dispatchKeyEvent", {"type": "keyDown", **base})
        if key == "Enter":
            self.call("Input.dispatchKeyEvent", {"type": "char", "text": "\r", **base})
        self.call("Input.dispatchKeyEvent", {"type": "keyUp", **base})

    def body_text(self) -> str:
        return self.evaluate("document.body ? document.body.innerText : ''") or ""

    def screenshot(self, path: str, full_page: bool = False) -> str:
        params: dict = {"format": "png"}
        if full_page:
            metrics = self.call("Page.getLayoutMetrics")
            size = metrics.get("cssContentSize") or metrics.get("contentSize") or {}
            if size.get("width") and size.get("height"):
                params["captureBeyondViewport"] = True
                params["clip"] = {
                    "x": 0, "y": 0,
                    "width": float(size["width"]),
                    "height": float(min(size["height"], 6000)),
                    "scale": 1,
                }
        data = self.call("Page.captureScreenshot", params)["data"]
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(base64.b64decode(data))
        return path
