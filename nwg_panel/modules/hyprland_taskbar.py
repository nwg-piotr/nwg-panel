#!/usr/bin/env python3

from nwg_panel.tools import h_list_workspace_rules

from gi.repository import Gtk, Gdk

from nwg_panel.tools import hyprctl, update_image, update_image_fallback_desktop, eprint, load_pinned, pin_app, \
    unpin_app, desktop_id_for_class, voc_format


class HyprlandTaskbar(Gtk.Box):
    def __init__(self, settings, position, monitors, workspaces, clients, activewindow, display_name="", icons_path="",
                 voc=None):
        defaults = {
            "name-max-len": 24,
            "image-size": 16,
            "workspaces-spacing": 0,
            "client-padding": 0,
            "show-app-icon": True,
            "show-app-name": True,
            "show-app-name-special": False,
            "show-layout": True,
            "all-outputs": False,
            "all-workspaces": True,
            "show-ws-names": True,
            "mark-xwayland": True,
            "angle": 0.0
        }
        for key in defaults:
            if key not in settings:
                settings[key] = defaults[key]
        self.settings = settings

        self.position = position
        self.display_name = display_name
        self.icons_path = icons_path
        self.voc = voc or {}

        self.monitors = None
        self.mon_id2name = {}
        self.active_workspaces = None
        self.clients = None
        self.ws_nums = None
        self.workspaces = None
        self.activewindow = None
        self.displayed = None
        # default values, in case we find no workspaces defined in workspacerules
        self.ws_strings = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10"]

        # replace self.ws_strings with workspaces defined in workspacerules, if any
        ws_strings = []
        for item in h_list_workspace_rules():  # list of dicts, [] on IPC failure
            if "workspaceString" in item:
                ws_strings.append(item["workspaceString"])
        if ws_strings:
            self.ws_strings = ws_strings

        Gtk.Box.__init__(self, orientation=Gtk.Orientation.HORIZONTAL, spacing=settings["workspaces-spacing"])
        if self.settings["angle"] != 0.0:
            self.set_orientation(Gtk.Orientation.VERTICAL)

        # icons are looked up when building: rebuild on the next refresh once the icon theme changed
        icon_theme = Gtk.IconTheme.get_default()
        handler = icon_theme.connect("changed", self.on_icon_theme_changed)
        self.connect("destroy", lambda *args: icon_theme.disconnect(handler))

        self.refresh(monitors, workspaces, clients, activewindow)

    def on_icon_theme_changed(self, *args):
        self.displayed = None

    def parse_monitors(self, monitors):
        self.monitors = monitors
        self.active_workspaces = []
        for m in self.monitors:
            self.mon_id2name[m["id"]] = m["name"]
            self.active_workspaces.append(m["activeWorkspace"]["id"])

    def parse_workspaces(self, ws):
        self.ws_nums = []
        self.workspaces = {}
        for item in ws:
            self.ws_nums.append(item["id"])
            self.workspaces[item["id"]] = item
        self.ws_nums.sort()

    def displayed_state(self, monitors, workspaces, clients, activewindow):
        """
        What build_box() shows (and what the client menus use), without what changes all the time and
        is not shown: window geometry, focus history, workspace counters, the end of titles cut at
        name-max-len.
        """
        max_len = self.settings["name-max-len"]
        not_displayed = ("at", "size", "focusHistoryID", "title")
        return (
            tuple((m["id"], m["name"], m["activeWorkspace"]["id"]) for m in monitors),
            tuple((w["id"], w["name"], w["monitor"]) for w in workspaces),
            tuple((bool(c["title"]), c["title"][:max_len],
                   sorted((k, repr(v)) for k, v in c.items() if k not in not_displayed)) for c in clients),
            activewindow.get("address") if activewindow else None,
        )

    def refresh(self, monitors, workspaces, clients, activewindow):
        # Sort clients by their X and Y coordinates to match physical screen layout
        clients = sorted(clients, key=lambda c: (c.get("at", [0, 0])[0], c.get("at", [0, 0])[1]))
        # Hyprland sends many events that change nothing here (title counters, window moves...):
        # rebuilding every widget for them costs ~0.3 ms per window on a Pi, plus layout and drawing
        displayed = self.displayed_state(monitors, workspaces, clients, activewindow)
        if displayed == self.displayed:
            return
        self.displayed = None  # set once built: a refresh that failed half way is not skipped next time
        self.parse_monitors(monitors)
        self.parse_workspaces(workspaces)
        # Turned off due to https://github.com/hyprwm/Hyprland/issues/2413
        # self.parse_clients(clients)
        self.clients = clients
        self.activewindow = activewindow
        for item in self.get_children():
            item.destroy()
        self.build_box()
        self.displayed = displayed

    def build_box(self):
        for ws_num in self.ws_nums:
            ws_box = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 0)
            if self.settings["angle"] != 0.0:
                ws_box.set_orientation(Gtk.Orientation.VERTICAL)
            self.pack_start(ws_box, False, False, 0)
            if self.workspaces[ws_num]["monitor"] == self.display_name or self.settings["all-outputs"]:
                eb = Gtk.EventBox()

                if not self.settings["all-workspaces"] and ws_num not in self.active_workspaces:
                    continue
                if self.settings["show-ws-names"]:
                    ws_box.pack_start(eb, False, False, 6)
                    lbl = Gtk.Label()
                    if ws_num in self.active_workspaces:
                        lbl.set_markup("<u>{}</u>:".format(self.workspaces[ws_num]["name"]))
                    else:
                        lbl.set_text("{}:".format(self.workspaces[ws_num]["name"]))
                    eb.add(lbl)
                cl_box = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 0)
                ws_box.pack_start(cl_box, False, False, 0)
                for client in self.clients:
                    # if client["title"] prevents from creation of ghost client boxes
                    if client["title"] and client["workspace"]["id"] == ws_num:
                        client_box = ClientBox(self.settings, client, self.position, self.icons_path, self.ws_strings,
                                                   self.voc)
                        if self.activewindow and client["address"] == self.activewindow["address"]:
                            client_box.box.set_property("name", "task-box-focused")
                        else:
                            client_box.box.set_property("name", "task-box")
                        cl_box.pack_start(client_box, False, False, self.settings["client-padding"])

        self.show_all()

    def on_ws_click(self, widget, event, ws_num):
        res = hyprctl("dispatch workspace name:{}".format(ws_num))
        if res != "ok":
            hyprctl(f'dispatch hl.dsp.focus({{ workspace = "{ws_num}"}})')


def on_enter_notify_event(widget, event):
    widget.set_state_flags(Gtk.StateFlags.DROP_ACTIVE, clear=False)
    widget.set_state_flags(Gtk.StateFlags.SELECTED, clear=False)


def on_leave_notify_event(widget, event):
    widget.unset_state_flags(Gtk.StateFlags.DROP_ACTIVE)
    widget.unset_state_flags(Gtk.StateFlags.SELECTED)


class ClientBox(Gtk.EventBox):
    def __init__(self, settings, client, position, icons_path, ws_strings, voc=None):
        self.position = position
        self.settings = settings
        self.address = client["address"]
        self.floating = client["floating"]
        self.icons_path = icons_path
        self.ws_strings = ws_strings
        self.voc = voc or {}
        Gtk.EventBox.__init__(self)
        self.box = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, spacing=0)
        if settings["angle"] != 0.0:
            self.box.set_orientation(Gtk.Orientation.VERTICAL)
        self.add(self.box)

        self.connect('enter-notify-event', on_enter_notify_event)
        self.connect('leave-notify-event', on_leave_notify_event)
        if client["workspace"]["name"] == "special:magic":
            self.connect('button-release-event', self.on_special)
        else:
            self.connect('button-release-event', self.on_click, client, self.box)

        image = None
        if settings["show-app-icon"]:
            name = client["class"]
            image = Gtk.Image()
            image.set_property("name", "task-box-icon")
            update_image_fallback_desktop(image, name, settings["image-size"], icons_path)
            self.box.pack_start(image, False, False, 4)

        name = client["title"][:settings["name-max-len"]]
        if settings["mark-xwayland"] and client["xwayland"]:
            name = "X|" + name

        if settings["show-app-name"]:
            if "special" not in client["workspace"]["name"] or settings["show-app-name-special"]:
                lbl = Gtk.Label()
                lbl.set_angle(self.settings["angle"])

                lbl.set_text(name)
                self.box.pack_start(lbl, False, False, 6)
            else:
                if name and image:
                    image.set_tooltip_text(name)

        if settings["show-layout"]:
            if client["pinned"]:
                img = Gtk.Image()
                update_image(img, "pin", self.settings["image-size"], self.icons_path)
                self.box.pack_start(img, False, False, 0)

            elif client["floating"]:
                img = Gtk.Image()
                update_image(img, "focus-windows", self.settings["image-size"], self.icons_path)
                self.box.pack_start(img, False, False, 0)

    def on_click(self, widget, event, client, popup_at_widget):
        if event.button == 1:
            res = hyprctl(f"dispatch focuswindow address:{self.address}")
            # handle new Lua dispatcher on Hyprland >= v0.55.0
            if res != "ok":
                hyprctl(f'dispatch hl.dsp.focus({{ window = "address:{self.address}" }})')
        if event.button == 3:
            menu = self.context_menu(client)
            menu.show_all()
            if self.position == "bottom":
                menu.popup_at_widget(popup_at_widget, Gdk.Gravity.SOUTH, Gdk.Gravity.NORTH, None)
            else:
                menu.popup_at_widget(popup_at_widget, Gdk.Gravity.NORTH, Gdk.Gravity.SOUTH, None)

    def on_special(self, widget, event):
        res = hyprctl('dispatch togglespecialworkspace ')
        if res != "ok":
            hyprctl('dispatch hl.dsp.workspace.toggle_special("magic")')


    def context_menu(self, client):
        menu = Gtk.Menu()
        menu.set_reserve_toggle_size(False)

        # Move to workspace
        for _item in self.ws_strings:
            hbox = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 3)
            hbox.set_property("halign", Gtk.Align.START)
            img = Gtk.Image()
            update_image(img, "go-next", 16, self.icons_path)
            hbox.pack_start(img, True, True, 0)
            lbl = Gtk.Label.new(_item)
            hbox.pack_start(lbl, False, False, 0)
            item = Gtk.MenuItem()
            item.add(hbox)
            item.connect("activate", self.movetoworkspace, _item)
            item.set_tooltip_text(voc_format(self.voc, "move-to-workspace", "Move to workspace {}", _item))
            menu.append(item)

        # Toggle floating
        hbox = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 0)
        img = Gtk.Image()
        update_image(img, "view-paged-symbolic", 16, self.icons_path)
        hbox.pack_start(img, True, True, 0)
        img = Gtk.Image()
        update_image(img, "view-dual-symbolic", 16, self.icons_path)
        hbox.pack_start(img, True, True, 0)
        item = Gtk.MenuItem()
        item.add(hbox)
        item.connect("activate", self.toggle_floating)
        item.set_tooltip_text(self.voc.get("toggle-floating", "Toggle floating"))
        menu.append(item)

        # Fullscreen
        hbox = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 0)
        img = Gtk.Image()
        update_image(img, "view-fullscreen", 16, self.icons_path)
        hbox.pack_start(img, True, True, 0)
        item = Gtk.MenuItem()
        item.add(hbox)
        item.connect("activate", self.fullscreen)
        item.set_tooltip_text(self.voc.get("toggle-full-screen", "Toggle full screen"))
        menu.append(item)

        # Pin
        if client["floating"]:
            hbox = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 0)
            img = Gtk.Image()
            update_image(img, "pin", 16, self.icons_path)
            hbox.pack_start(img, True, True, 0)
            item = Gtk.MenuItem()
            item.add(hbox)
            item.connect("activate", self.pin)
            item.set_tooltip_text(self.voc.get("toggle-all-workspaces", "Toggle showing on all workspaces"))
            menu.append(item)

        # Pin / unpin the application to / from the Pinned module
        desktop_id = desktop_id_for_class(client["class"]) or desktop_id_for_class(client["initialClass"])
        if desktop_id:
            if desktop_id in load_pinned():
                item = Gtk.MenuItem.new_with_label(self.voc.get("unpin-from-panel", "Unpin from panel"))
                item.connect("activate", lambda *_: unpin_app(desktop_id))
            else:
                item = Gtk.MenuItem.new_with_label(self.voc.get("pin-to-panel", "Pin to panel"))
                item.connect("activate", lambda *_: pin_app(desktop_id))
            menu.append(item)

        # Close
        hbox = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 0)
        img = Gtk.Image()
        update_image(img, "window-close", 16, self.icons_path)
        hbox.pack_start(img, True, True, 0)
        item = Gtk.MenuItem()
        item.add(hbox)
        item.connect("activate", self.close, self.address)
        item.set_tooltip_text(self.voc.get("close-window", "Close window"))
        menu.append(item)

        return menu

    def close(self, *args):
        res = hyprctl(f"dispatch closewindow address:{self.address}")
        if res != "ok":
            hyprctl(f'dispatch hl.dsp.window.close({{ window = "address:{self.address}" }})')

    def toggle_floating(self, *args):
        res = hyprctl("dispatch togglefloating address:{}".format(self.address))
        if res != "ok":
            hyprctl(f'dispatch hl.dsp.window.float({{ action = "toggle", window = "address:{self.address}"}})')

    def fullscreen(self, *args):
        res = hyprctl("dispatch fullscreen address:{}".format(self.address))
        if res != "ok":
            hyprctl(f'dispatch hl.dsp.window.fullscreen({{ action = "toggle", window = "address:{self.address}"}})')

    def pin(self, *args):
        res = hyprctl("dispatch pin address:{}".format(self.address))
        if res == "ok":
            # The above doesn't trigger any event. We need a workaround:
            hyprctl("dispatch focuswindow title:''")
            hyprctl("dispatch focuswindow address:{}".format(self.address))
        else:
            hyprctl(f'dispatch hl.dsp.window.pin({{ window = "address:{self.address}" }})')

    def movetoworkspace(self, menuitem, ws_num):
        res = hyprctl("dispatch movetoworkspace {},address:{}".format(ws_num, self.address))
        if res != "ok":
            hyprctl(f'dispatch hl.dsp.window.move({{ workspace = "{ws_num}", window = "address:{self.address}"}})')
