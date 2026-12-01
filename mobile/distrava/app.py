"""Phone shell: runs the same Flask app inside the phone app and shows it in a web view.

Nothing here knows about training; it only finds the database, starts the
server on the phone's loopback address, and points the web view at it.
"""

import os
import threading
import time
from pathlib import Path

import toga
from toga.style import Pack
from werkzeug.serving import make_server

_STARTED = time.perf_counter()

# Spike only (#46): no keychain bridge yet, so the coach answers from a fake
# provider. That is enough to prove streaming works inside the phone's web view
# without a real key or a paid call.
SPIKE_FAKE_COACH = True


def _fake_coach_config():
    from app.coach.keystore import MemoryKeystore
    from app.coach.providers import FakeProvider

    class SlowFake(FakeProvider):
        # Words arrive with a pause, like a real model, so streaming is visible.
        def complete(self, task, system, messages, tools=None, on_text=None):
            def slow(piece):
                time.sleep(0.08)
                on_text(piece)

            return super().complete(task, system, messages, tools, slow if on_text else None)

    reply = {
        "text": (
            "This answer comes from the spike's fake coach. Each word is sent to the "
            "phone as it is written, the same way the real coach streams. Nothing "
            "here was planned or changed."
        )
    }
    keystore = MemoryKeystore()
    keystore.set("spike-fake-key-not-a-real-one")
    return {"KEYSTORE": keystore, "PROVIDER_FACTORY": lambda key: SlowFake([reply] * 8)}


def _log(message):
    print(f"[distrava] {time.perf_counter() - _STARTED:.2f}s {message}", flush=True)


class Distrava(toga.App):
    def startup(self):
        data_dir = Path(self.paths.data)
        data_dir.mkdir(parents=True, exist_ok=True)
        db_path = data_dir / "fitness.db"
        _log(f"data folder {data_dir} (database present: {db_path.exists()})")

        from app import create_app

        # Phone screens are their own templates (DS-14); desktop is untouched.
        config = {"DATABASE_URL": f"sqlite:///{db_path}", "LAYOUT": "phone"}
        if SPIKE_FAKE_COACH:
            config.update(_fake_coach_config())
        flask_app = create_app(config)
        _log("flask app created")

        # Port 0: the phone picks a free port, so nothing clashes with other apps.
        self.server = make_server("127.0.0.1", 0, flask_app, threaded=True)
        # Spike only (#46): open a chosen page so charts and the coach can be
        # checked on the simulator without tapping through the app.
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
        # Spike only (#46): run a check inside the web view (count charts, scroll,
        # send a coach message) and log what it returns.
        probe = os.environ.get("DISTRAVA_PROBE_JS")
        if probe:
            result = await self.web_view.evaluate_javascript(probe)
            _log(f"probe: {result}")


def main():
    return Distrava(formal_name="Distrava", app_id="org.distrava.distrava")

