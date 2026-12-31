import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from gi.repository import Gio


WATCHER_PATH = (Path(__file__).resolve().parents[1] / "nwg_panel" / "modules"
                / "sni_system_tray" / "watcher.py")
WELL_KNOWN_NAME = "org.freedesktop.StatusNotifierItem-1234-1"
SENDER = ":1.25"


class StatusNotifierWatcherTest(unittest.TestCase):
    def setUp(self):
        dbus_typing = SimpleNamespace(List=list, Str=str, get_variant=Mock())
        dependencies = {
            "dasbus": SimpleNamespace(typing=dbus_typing),
            "dasbus.client.observer": SimpleNamespace(DBusObserver=Mock()),
            "dasbus.connection": SimpleNamespace(SessionMessageBus=Mock()),
            "dasbus.loop": SimpleNamespace(EventLoop=Mock()),
            "dasbus.server.interface": SimpleNamespace(accepts_additional_arguments=lambda method: method),
            "dasbus.signal": SimpleNamespace(Signal=Mock),
            "dasbus.typing": dbus_typing,
        }
        # Load the watcher directly, as the panel's launcher does, without importing GTK.
        spec = importlib.util.spec_from_file_location("test_tray_watcher", WATCHER_PATH)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, dependencies):
            spec.loader.exec_module(module)
        self.watcher = module.StatusNotifierWatcherInterface()

        name_watch = patch.object(Gio, "bus_watch_name_on_connection", return_value=1)
        self.watch_name = name_watch.start()
        self.addCleanup(name_watch.stop)
        name_unwatch = patch.object(Gio, "bus_unwatch_name")
        self.unwatch_name = name_unwatch.start()
        self.addCleanup(name_unwatch.stop)

    def test_well_known_name_is_published_and_removed_when_it_disappears(self):
        self.watcher.RegisterStatusNotifierItem(WELL_KNOWN_NAME, {"sender": SENDER})
        self.watcher.RegisterStatusNotifierItem(WELL_KNOWN_NAME, {"sender": SENDER})
        self.watch_name.assert_called_once()
        _, watched_name, _, appeared, vanished = self.watch_name.call_args.args
        self.assertEqual(watched_name, WELL_KNOWN_NAME)
        self.assertEqual(self.watcher.RegisteredStatusNotifierItems, [])

        registered_item = f"{WELL_KNOWN_NAME}/StatusNotifierItem"
        appeared(None, WELL_KNOWN_NAME, SENDER)
        self.assertEqual(self.watcher.RegisteredStatusNotifierItems, [registered_item])
        self.watcher.StatusNotifierItemRegistered.emit.assert_called_once_with(registered_item)

        vanished(None, WELL_KNOWN_NAME)
        self.assertEqual(self.watcher.RegisteredStatusNotifierItems, [])
        self.watcher.StatusNotifierItemUnregistered.emit.assert_called_once_with(registered_item)
        self.unwatch_name.assert_called_once_with(1)

    def test_well_known_name_must_belong_to_the_registering_connection(self):
        self.watcher.RegisterStatusNotifierItem(WELL_KNOWN_NAME, {"sender": SENDER})
        _, watched_name, _, appeared, _ = self.watch_name.call_args.args
        self.assertEqual(watched_name, WELL_KNOWN_NAME)
        appeared(None, watched_name, ":1.33")

        self.assertEqual(self.watcher.RegisteredStatusNotifierItems, [])
        self.watcher.StatusNotifierItemRegistered.emit.assert_not_called()
        self.unwatch_name.assert_called_once_with(1)

    def test_object_path_and_proxied_unique_name_keep_their_address(self):
        for service, bus_name, item in (
            ("/Tray/Item", SENDER, f"{SENDER}/Tray/Item"),
            (":1.42", ":1.42", ":1.42/StatusNotifierItem"),
        ):
            with self.subTest(service=service):
                self.watcher.RegisterStatusNotifierItem(service, {"sender": SENDER})
                _, watched_name, _, appeared, vanished = self.watch_name.call_args.args
                self.assertEqual(watched_name, bus_name)
                appeared(None, bus_name, bus_name)
                self.assertEqual(self.watcher.RegisteredStatusNotifierItems, [item])
                vanished(None, bus_name)
                self.assertEqual(self.watcher.RegisteredStatusNotifierItems, [])


if __name__ == "__main__":
    unittest.main()
