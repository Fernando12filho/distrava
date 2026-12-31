"""Phone shell: runs the same Flask app inside the phone app and shows it in a web view.

Nothing here knows about training; it only finds the database, starts the
server on the phone's loopback address, and points the web view at it.
"""

import os
import threading
import time
from concurrent.futures import Future
from pathlib import Path

import toga
from toga.style import Pack
from werkzeug.serving import make_server

_STARTED = time.perf_counter()

# UIApplicationStateBackground; launching onto the screen reads as inactive (1).
_STATE_BACKGROUND = 2


def _use_bundled_certificates():
    """Python on iOS has no system list of trusted certificates, so the coach's
    HTTPS call to the provider would fail; certifi ships one with the app."""
    import ssl

    import certifi

    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    return ssl.create_default_context().cert_store_stats()["x509_ca"]


def _log(message):
    print(f"[distrava] {time.perf_counter() - _STARTED:.2f}s {message}", flush=True)


class Distrava(toga.App):
    def startup(self):
        data_dir = Path(self.paths.data)
        data_dir.mkdir(parents=True, exist_ok=True)
        db_path = data_dir / "fitness.db"
        _log(f"data folder {data_dir} (database present: {db_path.exists()})")

        from app import create_app
        from distrava.config import phone_config

        _log(f"trusted certificates: {_use_bundled_certificates()}")
        config = phone_config(db_path, os.environ)
        flask_app = create_app(config)
        _log(f"flask app created (keystore: {type(config['KEYSTORE']).__name__})")

        # M5 #54: set up while the app launches, before iOS delivers the wake.
        flask_app.health_sync.watch(in_background=self._in_background)

        # Port 0: the phone picks a free port, so nothing clashes with other apps.
        self.server = make_server("127.0.0.1", 0, flask_app, threaded=True)
        # For simulator checks: open a chosen page without tapping through the app.
        start = os.environ.get("DISTRAVA_START_PATH", "").lstrip("/")
        url = f"http://127.0.0.1:{self.server.server_port}/{start}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        _log(f"server listening on {url}")

        self.first_load = True
        self.web_view = toga.WebView(url=url, style=Pack(flex=1), on_webview_load=self._loaded)
        self.main_window = toga.MainWindow(title=self.formal_name)
        self.main_window.content = self.web_view
        self.main_window.show()
        self._hide_title_bar()

    def _in_background(self):
        """Whether the app is off screen. Asked from the sync's thread; iOS only
        answers on the main one."""
        if toga.platform.current_platform != "iOS":
            return False
        answer = Future()
        self.loop.call_soon_threadsafe(
            lambda: answer.set_result(int(self._impl.native.applicationState) == _STATE_BACKGROUND)
        )
        try:
            return answer.result(timeout=5)
        except TimeoutError:
            return False

    def _hide_title_bar(self):
        """DS-15: pages draw their own large titles, so the native bar would repeat them.

        Toga's iOS main window always has a navigation bar and reserves its height;
        hide it and give the web view the full screen. The page keeps clear of the
        notch with its own safe-area padding.
        """
        if toga.platform.current_platform != "iOS":
            return
        impl = self.main_window._impl
        container = impl.container
        container.controller.setNavigationBarHidden(True, animated=False)

        def full_height(c):
            c.top_inset = 0
            impl.notify_resize(c)

        container.on_native_layout = full_height

    async def _loaded(self, widget, **kwargs):
        if not self.first_load:
            return
        self.first_load = False
        _log("first page loaded")
        # For simulator checks: run a script inside the web view and log what it returns.
        probe = os.environ.get("DISTRAVA_PROBE_JS")
        if probe:
            result = await self.web_view.evaluate_javascript(probe)
            _log(f"probe: {result}")


def main():
    return Distrava(formal_name="Distrava", app_id="com.fernandomelo.distrava")

