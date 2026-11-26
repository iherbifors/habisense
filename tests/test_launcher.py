from pathlib import Path
import json
import os
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from flask import Flask

from app import launcher
from app.camera_test import serve_local


class LauncherTests(TestCase):
    def test_stop_ignores_reused_pid(self):
        with TemporaryDirectory() as directory:
            run_dir = Path(directory)
            state = run_dir / "server.json"
            boot, started = launcher.process_identity(os.getpid())
            state.write_text(json.dumps({"pid": os.getpid(), "identity": [boot, str(int(started) + 1)]}))
            with patch.multiple(launcher, RUN_DIR=run_dir, STATE=state), \
                 patch("app.launcher.print"), patch("signal.pidfd_send_signal") as send_signal:
                launcher.stop()
            send_signal.assert_not_called()
            self.assertFalse(state.exists())

    def test_lan_binds_chosen_address_and_accepts_only_trusted_hosts(self):
        host = "192.168.1.20"
        app = Flask(__name__)
        app.config["TRUSTED_HOSTS"] = ["127.0.0.1", "localhost"]
        app.add_url_rule("/", view_func=lambda: "HabiSense")
        service, ready = Mock(), Mock()
        with patch("werkzeug.serving.make_server") as factory:
            server = factory.return_value.__enter__.return_value
            server.serve_forever.side_effect = KeyboardInterrupt
            serve_local(app, service, host=host, ready=ready)
            factory.assert_called_once_with(host, 5000, app, threaded=True)
            ready.assert_called_once()
            server.serve_forever.assert_called_once()
        service.close.assert_called_once()
        with app.test_client() as client:
            self.assertEqual(client.get("/", headers={"Host": f"{host}:5000"}).status_code, 200)
            self.assertEqual(client.get("/", headers={"Host": "localhost:5000"}).status_code, 200)
            self.assertEqual(client.get("/", headers={"Host": "untrusted.invalid"}).status_code, 400)
