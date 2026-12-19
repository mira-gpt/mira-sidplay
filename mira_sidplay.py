#!/usr/bin/python3
"""Mira SIDPlay: a GTK front end for sidplayfp."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
from contextlib import closing
import subprocess
import sys
import tempfile
import threading

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk


def metadata(path):
    with path.open("rb") as stream:
        header = stream.read(118)
        if len(header) < 118 or header[:4] not in (b"PSID", b"RSID"):
            raise ValueError("Expected a PSID or RSID tune.")
        count = int.from_bytes(header[14:16], "big")
        first = int.from_bytes(header[16:18], "big")
        if not 1 <= first <= count <= 256:
            raise ValueError("Invalid subtune table.")
        fingerprint = None
        if count > 1:
            digest = hashlib.md5(header, usedforsecurity=False)
            for block in iter(lambda: stream.read(65536), b""):
                digest.update(block)
            fingerprint = digest.hexdigest()

    def field(offset):
        return header[offset:offset+32].split(b"\0")[0].decode("latin1").strip()
    return field(22) or path.stem, field(54), count, first, fingerprint


def longest_subtune(database, fingerprint, count, fallback):
    try:
        data = database.read_bytes()
    except OSError:
        return fallback
    entry = re.search(rb"^" + fingerprint.encode("ascii") + rb"=([^\r\n]*)",
                      data, re.MULTILINE | re.IGNORECASE)
    if not entry:
        return fallback
    best, longest = fallback, 0
    for index, value in enumerate(entry[1].split()[:count], 1):
        match = re.fullmatch(rb"(\d{1,6}):([0-5]\d)(?:\.(\d{1,3}))?", value)
        if match:
            minutes, seconds, fraction = match.groups(b"")
            ms = (int(minutes) * 60 + int(seconds)) * 1000 + int(fraction.ljust(3, b"0"))
            if ms > longest:
                best, longest = index, ms
    return best


def sid_index(folder):
    entries = []
    for parent, _, names in os.walk(folder):
        for name in names:
            if name.lower().endswith(".sid"):
                relative = os.path.relpath(os.path.join(parent, name), folder)
                entries.append((relative.casefold(), relative))
    return sorted(entries)


def pactl(*args):
    result = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=2)
    if result.returncode:
        raise OSError(result.stderr.strip() or "Audio server unavailable")
    return result.stdout.strip()


def pulse_list(kind):
    return json.loads(pactl("--format=json", "list", kind))


def move_player(process, target):
    for stream in pulse_list("sink-inputs"):
        if stream["properties"].get("application.process.id") == str(process.pid):
            if process.poll() is None:
                pactl("move-sink-input", str(stream["index"]), target)
                return
    raise OSError("No SIDPlay audio stream yet. Try again after playback starts.")


def bundled_roms():
    data = Path(__file__).resolve().parent / "open-roms"
    local = Path(GLib.get_user_data_dir()) / "sidplayfp"
    ini = Path(GLib.get_user_config_dir()) / "sidplayfp" / "sidplayfp.ini"
    try:
        # Never combine a user's partial ROM set with a different build.
        if ini.exists() and re.search(r"(?im)^[ \t]*(kernal|basic|chargen) rom[ \t]*=[ \t]*\S",
                                     ini.read_text(errors="replace")):
            return None
        for name, size in (("kernal", 8192), ("basic", 8192), ("chargen", 4096)):
            rom = data / "sidplayfp" / name
            if (local / name).exists() or not rom.is_file() or rom.stat().st_size != size:
                return None
    except OSError:
        return None
    return data


class Player(Gtk.Window):
    def __init__(self, engine):
        super().__init__(title="Mira SIDPlay")
        self.engine = engine
        help_text = subprocess.run([engine, "--help"], stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, timeout=5).stdout
        self.dj = b"--midi=off|follow" in help_text
        self.runtime = tempfile.TemporaryDirectory(prefix="mira-sid-")
        self.process = self.path = None
        self.playing = False
        self.bus_id = Gio.bus_own_name(Gio.BusType.SESSION,
            f"org.mpris.MediaPlayer2.MiraSIDPlay.instance{os.getpid()}",
            Gio.BusNameOwnerFlags.NONE, self.register_metadata, None, None)
        self.set_border_width(18)
        self.set_default_size(490, 220)
        self.set_icon_name("audio-x-generic")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.add(box)
        self.title_label = Gtk.Label(label="Open a Commodore 64 tune")
        self.artist = Gtk.Label(label="PSID  /  RSID")
        box.add(self.title_label)
        box.add(self.artist)
        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Search SID folder by filename or path…")
        self.search.connect("search-changed", self.search_changed)
        self.search.connect("activate", self.open_first)
        self.search.connect("stop-search", lambda entry: entry.set_text(""))
        box.add(self.search)
        self.search_info = Gtk.Label()
        self.search_info.set_no_show_all(True)
        box.add(self.search_info)
        self.index = None
        self.scanning = False
        self.results = Gtk.ListStore(str, str)
        view = Gtk.TreeView(model=self.results, headers_visible=False, enable_search=False)
        view.append_column(Gtk.TreeViewColumn("Played", Gtk.CellRendererText(), text=1))
        view.append_column(Gtk.TreeViewColumn("SID", Gtk.CellRendererText(), text=0))
        view.connect("row-activated", lambda _, row, col: self.open_result(row))
        self.matches = Gtk.ScrolledWindow()
        self.matches.set_size_request(-1, 200)
        self.matches.add(view)
        self.matches.show_all()
        self.matches.set_no_show_all(True)
        self.matches.hide()
        box.pack_start(self.matches, True, True, 0)
        controls = Gtk.Box(spacing=6)
        box.add(controls)
        for label, func in (("Open…", self.choose), ("Play", self.play),
                            ("Stop", self.stop), ("◀", lambda: self.step(-1)),
                            ("▶", lambda: self.step(1))):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda _, action=func: action())
            controls.add(button)
        controls.add(Gtk.Label(label="Tune #"))
        self.tune = Gtk.SpinButton.new_with_range(1, 1, 1)
        self.tune.set_sensitive(False)
        self.tune.set_numeric(True)
        self.tune.connect("activate", lambda _: self.play())
        self.choice_file = None
        self.tune.connect("value-changed", self.remember_tune)
        controls.add(self.tune)
        self.total = Gtk.Label(label="/ —")
        controls.add(self.total)
        self.loop = None
        if self.dj and b"--loop=on|off" in help_text:
            self.loop = Gtk.ToggleButton(label="↻ Loop")
            self.loop.set_tooltip_text("Repeat this subtune from the start")
            self.loop.connect("toggled", lambda _: self.control(self.loop_command()))
            controls.add(self.loop)
        row = Gtk.Box(spacing=10)
        box.add(row)
        self.follow = Gtk.CheckButton(label="MIDI Follow")
        row.add(self.follow)
        row.add(Gtk.Label(label="Original BPM"))
        self.bpm = Gtk.SpinButton.new_with_range(20, 400, 0.01)
        self.bpm.set_value(125)
        row.add(self.bpm)
        row.set_sensitive(self.dj)
        self.levels = []
        self.level_timer = None
        self.level_pending = False
        if self.dj and b"--levels=" in help_text:
            mixer = Gtk.Grid(column_spacing=12, row_spacing=3)
            box.add(mixer)
            for index, name in enumerate(("SID 1", "SID 2", "SID 3", "Master")):
                maximum = 200 if name == "Master" and b"master 0-200%" in help_text else 100
                slider = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, maximum, 1)
                if maximum > 100:
                    slider.add_mark(100, Gtk.PositionType.BOTTOM, None)
                slider.set_hexpand(True)
                slider.set_value_pos(Gtk.PositionType.RIGHT)
                slider.set_digits(0)
                slider.set_value(100)
                slider.connect("format-value", lambda _, value: f"{value:.0f}%")
                slider.connect("value-changed", self.level_changed)
                slider.get_accessible().set_name(name)
                mixer.attach(Gtk.Label(label=name, xalign=0), 0, index, 1, 1)
                mixer.attach(slider, 1, index, 1, 1)
                self.levels.append(slider)
        folders = Gtk.Box(spacing=10, homogeneous=True)
        box.add(folders)
        self.hvsc_config = Path(GLib.get_user_config_dir()) / "mira-sidplay" / "hvsc-folder"
        self.play_db = self.hvsc_config.with_name("plays.sqlite")
        self.plays = {}
        self.play_counted = False
        self.play_label = Gtk.Label()
        box.add(self.play_label)
        try:
            self.play_db.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.play_db, timeout=0.25)) as db:
                db.execute("CREATE TABLE IF NOT EXISTS plays (path TEXT PRIMARY KEY, count INTEGER NOT NULL)")
                self.plays = dict(db.execute("SELECT path, count FROM plays"))
        except (OSError, sqlite3.Error) as exc:
            print(f"Could not load play counts: {exc}", file=sys.stderr)
        self.output_config = self.hvsc_config.with_name("headphones")
        try:
            self.output = self.output_config.read_text().strip()
        except (OSError, UnicodeError):
            self.output = ""
        outputs = Gtk.Box(spacing=6)
        box.add(outputs)
        self.phones = Gtk.ToggleButton(label="Headphones")
        self.route_handler = self.phones.connect("toggled", self.route_audio)
        outputs.add(self.phones)
        self.devices = Gtk.ComboBoxText()
        self.devices.set_hexpand(True)
        self.devices.connect("changed", self.choose_output)
        outputs.add(self.devices)
        refresh = Gtk.Button(label="Refresh outputs")
        refresh.connect("clicked", self.refresh_outputs)
        outputs.add(refresh)
        try:
            self.hvsc = self.hvsc_config.read_text(encoding="utf-8").rstrip("\n")
        except (OSError, UnicodeError):
            self.hvsc = os.getenv("HVSC_BASE", "")
        self.hvsc_button = Gtk.Button(label="HVSC Folder…")
        self.hvsc_button.set_tooltip_text(self.hvsc or "Select your SID collection")
        self.hvsc_button.connect("clicked", self.choose_hvsc)
        folders.add(self.hvsc_button)
        roms = Gtk.Button(label="ROM folder…")
        self.rom_data = bundled_roms()
        if self.rom_data:
            roms.set_label("ROMs: MEGA65…")
            roms.set_tooltip_text("Using bundled Open ROMs. Click to select your own set.")
        roms.connect("clicked", self.choose_roms)
        folders.add(roms)
        self.follow.connect("toggled", lambda w: self.control(
            "sync follow" if w.get_active() else "sync off"))
        self.bpm.connect("value-changed", lambda w: self.control(f"bpm {w.get_value():.2f}"))
        self.status = Gtk.Label(label="Ready" if self.dj else "Ready · MIDI unavailable")
        box.add(self.status)
        self.connect("destroy", self.close_player)
        self.timer = GLib.timeout_add(500, self.refresh)
        self.refresh_outputs()

    def refresh_outputs(self, *_):
        self.devices.remove_all()
        try:
            for sink in pulse_list("sinks"):
                self.devices.append(sink["name"], sink["description"])
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            self.status.set_text(f"Headphones unavailable: {exc}")
        self.devices.set_active_id(self.output)
        self.phones.set_sensitive(self.phones.get_active() or bool(self.devices.get_active_id()))
        self.devices.set_tooltip_text("Select a separate headphone output")

    def choose_output(self, combo):
        name = combo.get_active_id()
        if not name or name == self.output:
            return
        self.output = name
        self.phones.set_sensitive(True)
        try:
            self.output_config.parent.mkdir(parents=True, exist_ok=True)
            GLib.file_set_contents(str(self.output_config), name.encode())
        except (OSError, GLib.Error) as exc:
            self.status.set_text(str(exc))

    def headphone_output(self):
        available = {s["name"] for s in pulse_list("sinks")}
        if self.output not in available or self.output == self.main_output():
            raise OSError("Select a connected headphone output different from main.")
        return self.output

    def route_audio(self, button):
        enabled = button.get_active()
        try:
            target = self.headphone_output() if enabled else self.main_output()
            if self.process and self.process.poll() is None:
                move_player(self.process, target)
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            with button.handler_block(self.route_handler):
                button.set_active(not enabled)
            self.status.set_text(str(exc))
            return
        self.devices.set_sensitive(not enabled)

    def main_output(self):
        return os.getenv("PULSE_SINK") or pactl("get-default-sink")

    def search_changed(self, entry):
        words = entry.get_text().casefold().split()
        self.results.clear()
        self.matches.hide()
        self.search_info.set_visible(bool(words))
        if not words:
            return
        if not os.path.isdir(self.hvsc):
            self.search_info.set_text("Choose an HVSC folder first.")
            return
        if self.index is None:
            folder = self.hvsc
            self.search_info.set_text("Scanning SID folder…")
            if self.scanning:
                return
            self.scanning = True

            def scan():
                GLib.idle_add(self.finish_scan, folder, sid_index(folder))

            threading.Thread(target=scan, daemon=True).start()
            return
        for key, name in self.index:
            if all(word in key for word in words):
                path = os.path.abspath(os.path.join(self.hvsc, name))
                self.results.append([name, f"{self.plays.get(path, 0)}×"])
                if len(self.results) == 250:
                    break
        self.matches.set_visible(bool(len(self.results)))
        self.search_info.set_text("Showing first 250 results · refine your search"
                                  if len(self.results) == 250 else f"Matches: {len(self.results)}")

    def finish_scan(self, folder, entries):
        if folder == self.hvsc:
            self.scanning = False
            self.index = entries
            self.search_changed(self.search)

    def open_first(self, entry):
        self.search_changed(entry)
        if len(self.results):
            self.open_result(0)

    def open_result(self, row):
        path = Path(self.hvsc) / self.results[row][0]
        self.search.set_text("")
        self.load(path)

    def choose_hvsc(self, button):
        dialog = Gtk.FileChooserNative.new("Choose HVSC folder", self,
                                           Gtk.FileChooserAction.SELECT_FOLDER, "Use", "Cancel")
        if os.path.isdir(self.hvsc):
            dialog.set_current_folder(self.hvsc)
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            folder = dialog.get_filename()
            try:
                if not folder or not os.path.isdir(folder) or not os.access(folder, os.R_OK | os.X_OK):
                    raise ValueError("Choose a readable local folder")
                self.hvsc_config.parent.mkdir(parents=True, exist_ok=True)
                GLib.file_set_contents(str(self.hvsc_config), folder.encode("utf-8"))
                self.hvsc = folder
                self.index = None
                self.scanning = False
                self.search.set_text("")
                self.matches.hide()
                button.set_tooltip_text(folder)
                self.status.set_text(f"HVSC folder saved: {Path(folder).name}")
            except (OSError, ValueError, GLib.Error) as exc:
                self.status.set_text(str(exc))
        dialog.destroy()

    def choose(self):
        dialog = Gtk.FileChooserNative.new("Open SID", self, Gtk.FileChooserAction.OPEN,
                                           "Open", "Cancel")
        if os.path.isdir(self.hvsc):
            dialog.set_current_folder(self.hvsc)
        filt = Gtk.FileFilter()
        filt.set_name("SID tunes")
        filt.add_pattern("*.[sS][iI][dD]")
        dialog.add_filter(filt)
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            self.load(Path(dialog.get_filename()))
        dialog.destroy()

    def choose_roms(self, button):
        dialog = Gtk.FileChooserNative.new("Choose local C64 ROM folder", self,
                                           Gtk.FileChooserAction.SELECT_FOLDER, "Use", "Cancel")
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            try:
                names = self.set_roms(Path(dialog.get_filename()))
                button.set_label("ROMs: " + ", ".join(names))
                self.status.set_text("ROM folder selected for next playback")
            except (OSError, ValueError) as exc:
                self.status.set_text(str(exc))
        dialog.destroy()

    def set_roms(self, folder):
        files = {}
        for name, size in (("kernal", 8192), ("basic", 8192), ("chargen", 4096)):
            for suffix in ("", ".rom", ".bin"):
                path = folder / (name + suffix)
                if path.is_file():
                    if path.stat().st_size != size or not os.access(path, os.R_OK):
                        raise ValueError(f"{path.name}: expected {size} readable bytes")
                    files[name] = path.absolute()
                    break
        if not files:
            raise ValueError("No kernal, basic or chargen files found")
        data = Path(tempfile.mkdtemp(dir=self.runtime.name))
        (data / "sidplayfp").mkdir()
        for name, path in files.items():
            (data / "sidplayfp" / name).symlink_to(path)
        self.rom_data = data
        return list(files)

    def remember_tune(self, button):
        if self.choice_file is None:
            return
        try:
            self.choice_file.parent.mkdir(parents=True, exist_ok=True)
            GLib.file_set_contents(str(self.choice_file), str(button.get_value_as_int()).encode())
        except (OSError, GLib.Error) as exc:
            print(f"Could not save subtune: {exc}", file=sys.stderr)

    def load(self, path):
        try:
            title, artist, count, first, fingerprint = metadata(path)
        except (ValueError, OSError) as exc:
            self.status.set_text(str(exc))
            return
        self.stop()
        self.path, self.count = path.absolute(), count
        self.play_label.set_text(f"Played: {self.plays.get(str(self.path), 0)}")
        # Range changes can emit value-changed too. Only persist user edits.
        self.choice_file = None
        self.tune.set_range(1, count)
        choice = None
        if count > 1:
            choice = self.hvsc_config.parent / "subtunes" / fingerprint
            try:
                saved = int(choice.read_bytes())
            except (OSError, ValueError):
                saved = 0
            if 1 <= saved <= count:
                first = saved
            else:
                roots = ([Path(self.hvsc)] if self.hvsc else []) + list(self.path.parents)
                for root in roots:
                    database = root / "DOCUMENTS" / "Songlengths.md5"
                    if database.is_file():
                        first = longest_subtune(database, fingerprint, count, first)
                        break
        self.tune.set_value(first)
        self.choice_file = choice
        self.tune.set_sensitive(True)
        self.total.set_text(f"/ {count}")
        self.title_label.set_markup("<big><b>" + GLib.markup_escape_text(title) + "</b></big>")
        self.artist.set_text(artist)
        self.play()

    def step(self, delta):
        if self.path:
            self.tune.set_value((self.tune.get_value_as_int() - 1 + delta) % self.count + 1)
            self.play()

    def register_metadata(self, connection, _name):
        interface = Gio.DBusNodeInfo.new_for_xml("""
            <node><interface name="org.mpris.MediaPlayer2.Player">
              <property name="PlaybackStatus" type="s" access="read"/>
              <property name="Metadata" type="a{sv}" access="read"/>
            </interface></node>""").interfaces[0]
        connection.register_object("/org/mpris/MediaPlayer2", interface, None, self.media_property, None)

    def media_property(self, _bus, _sender, _path, _interface, prop):
        if prop == "PlaybackStatus":
            return GLib.Variant("s", "Playing" if self.playing else "Stopped")
        if prop == "Metadata":
            return GLib.Variant("a{sv}", {
                "xesam:title": GLib.Variant("s", self.title_label.get_text()),
                "xesam:artist": GLib.Variant("as", [self.artist.get_text()]),
            } if self.playing else {})

    def level_string(self):
        return ",".join(str(round(slider.get_value())) for slider in self.levels)

    def level_changed(self, _):
        if self.process and self.level_timer is None:
            self.level_timer = GLib.timeout_add(35, self.send_levels)

    def send_levels(self):
        self.level_timer = None
        if self.process:
            self.level_pending = not self.control("levels " + self.level_string())
        return False

    def loop_command(self):
        return "loop on" if self.loop.get_active() else "loop off"

    def play(self):
        if not self.path:
            return self.choose()
        self.stop()
        self.tune.update()
        args = [self.engine, "-q2", f"-o{self.tune.get_value_as_int()}"]
        args.append("--loop=" + ("on" if self.loop.get_active() else "off")
                    if self.loop is not None else "-t0")
        env = os.environ.copy()
        if self.phones.get_active():
            try:
                env["PULSE_SINK"] = self.headphone_output()
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                self.status.set_text(str(exc))
                return
        if self.levels:
            args.append("--levels=" + self.level_string())
        if os.path.isdir(self.hvsc):
            env["HVSC_BASE"] = self.hvsc
        if self.rom_data:
            env["XDG_DATA_HOME"] = str(self.rom_data)
        if self.dj:
            env.pop("DJ_CONTROL_GID", None)
            env["SID_CONTROL_DIR"] = self.runtime.name
            args += ["--midi=follow" if self.follow.get_active() else "--midi=off",
                     f"--bpm={self.bpm.get_value():.2f}"]
        try:
            self.process = subprocess.Popen(args + [str(self.path)], env=env,
                                            stdin=subprocess.DEVNULL)
            self.playing = not self.dj
            self.play_counted = False
            self.status.set_text("Starting…" if self.dj else "Playing · MIDI unavailable")
        except OSError as exc:
            self.status.set_text(str(exc))

    def control(self, command):
        if not self.process or not self.dj:
            return
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as client:
                client.settimeout(0.15)
                client.connect(self.runtime.name + "/sidplayfp.sock")
                client.sendall(command.encode("ascii"))
                reply = client.recv(512).decode("ascii")
            if not reply.startswith("ok "):
                raise ValueError(reply)
            state = dict(item.split("=", 1) for item in reply.split()[1:])
            if self.loop is not None:
                seconds = round(int(state["loop_ms"]) / 1000)
                self.loop.set_tooltip_text(f"Repeat this subtune after {seconds // 60}:{seconds % 60:02}")
                if command == "status" and bool(int(state["loop"])) != self.loop.get_active():
                    return self.control(self.loop_command())
            sync = state["sync"]
            self.playing = state.get("play") == "1" and sync != "waiting"
            if sync == "waiting":
                self.status.set_text("Waiting for MIDI clock…")
            elif sync == "off":
                self.status.set_text("Playing · MIDI off")
            else:
                self.status.set_text(f"Playing · MIDI Follow · {state['midi_bpm']} BPM")
            return True
        except (OSError, ValueError, KeyError):
            self.status.set_text("Player control unavailable")

    def count_play(self):
        if self.play_counted or not self.playing:
            return
        self.play_counted = True
        path = str(self.path)
        try:
            with closing(sqlite3.connect(self.play_db, timeout=0.25)) as db, db:
                db.execute("INSERT INTO plays VALUES (?, 1) ON CONFLICT(path) DO UPDATE SET count=count+1", (path,))
                count, = db.execute("SELECT count FROM plays WHERE path=?", (path,)).fetchone()
        except sqlite3.Error as exc:
            print(f"Could not save play count: {exc}", file=sys.stderr)
            return
        self.plays[path] = count
        self.play_label.set_text(f"Played: {count}")
        for row in self.results:
            if os.path.abspath(os.path.join(self.hvsc, row[0])) == path:
                row[1] = f"{count}×"

    def refresh(self):
        if self.process:
            code = self.process.poll()
            if code is None:
                if self.level_pending and self.level_timer is None:
                    self.send_levels()
                else:
                    self.control("status")
                self.count_play()
            else:
                self.process = None
                self.playing = False
                self.status.set_text("Finished" if not code else f"Player exited ({code})")
        return True

    def stop(self):
        self.playing = False
        if self.level_timer is not None:
            GLib.source_remove(self.level_timer)
            self.level_timer = None
        self.level_pending = False
        if self.process:
            self.process.terminate()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.process = None
        self.status.set_text("Stopped")

    def close_player(self, *_):
        Gio.bus_unown_name(self.bus_id)
        GLib.source_remove(self.timer)
        self.stop()
        self.runtime.cleanup()
        Gtk.main_quit()


if __name__ == "__main__":
    engine = shutil.which(os.getenv("SIDPLAYFP", "sidplayfp"))
    if not engine:
        sys.exit("Install sidplayfp or set SIDPLAYFP to its executable path.")
    window = Player(engine)
    window.show_all()
    if len(sys.argv) > 1:
        window.load(Path(sys.argv[1]))
    Gtk.main()
