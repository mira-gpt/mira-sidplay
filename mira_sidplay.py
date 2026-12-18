#!/usr/bin/python3
"""Mira SIDPlay: a GTK front end for sidplayfp."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk


def metadata(path):
    with path.open("rb") as stream:
        header = stream.read(118)
    if len(header) < 118 or header[:4] not in (b"PSID", b"RSID"):
        raise ValueError("Expected a PSID or RSID tune.")
    count = int.from_bytes(header[14:16], "big")
    first = int.from_bytes(header[16:18], "big")
    if not 1 <= first <= count <= 256:
        raise ValueError("Invalid subtune table.")

    def field(offset):
        return header[offset:offset+32].split(b"\0")[0].decode("latin1").strip()
    return field(22) or path.stem, field(54), count, first


class Player(Gtk.Window):
    def __init__(self, engine):
        super().__init__(title="Mira SIDPlay")
        self.engine = engine
        help_text = subprocess.run([engine, "--help"], stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, timeout=5).stdout
        self.dj = b"--midi=off|follow" in help_text
        self.runtime = tempfile.TemporaryDirectory(prefix="mira-sid-")
        self.process = self.path = None
        self.set_border_width(18)
        self.set_default_size(490, 220)
        self.set_icon_name("audio-x-generic")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.add(box)
        self.title_label = Gtk.Label(label="Open a Commodore 64 tune")
        self.artist = Gtk.Label(label="PSID  /  RSID")
        box.add(self.title_label)
        box.add(self.artist)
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
        try:
            self.hvsc = self.hvsc_config.read_text(encoding="utf-8").rstrip("\n")
        except (OSError, UnicodeError):
            self.hvsc = os.getenv("HVSC_BASE", "")
        self.hvsc_button = Gtk.Button(label="HVSC Folder…")
        self.hvsc_button.set_tooltip_text(self.hvsc or "Select your SID collection")
        self.hvsc_button.connect("clicked", self.choose_hvsc)
        folders.add(self.hvsc_button)
        roms = Gtk.Button(label="ROM folder…")
        roms.connect("clicked", self.choose_roms)
        folders.add(roms)
        self.follow.connect("toggled", lambda w: self.control(
            "sync follow" if w.get_active() else "sync off"))
        self.bpm.connect("value-changed", lambda w: self.control(f"bpm {w.get_value():.2f}"))
        self.status = Gtk.Label(label="Ready" if self.dj else "Ready · MIDI unavailable")
        box.add(self.status)
        self.connect("destroy", self.close_player)
        self.timer = GLib.timeout_add(500, self.refresh)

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

    def load(self, path):
        try:
            title, artist, count, first = metadata(path)
        except (ValueError, OSError) as exc:
            self.status.set_text(str(exc))
            return
        self.stop()
        self.path, self.count = path.absolute(), count
        self.tune.set_range(1, count)
        self.tune.set_value(first)
        self.tune.set_sensitive(True)
        self.total.set_text(f"/ {count}")
        self.title_label.set_markup("<big><b>" + GLib.markup_escape_text(title) + "</b></big>")
        self.artist.set_text(artist)
        self.play()

    def step(self, delta):
        if self.path:
            self.tune.set_value((self.tune.get_value_as_int() - 1 + delta) % self.count + 1)
            self.play()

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
        if self.levels:
            args.append("--levels=" + self.level_string())
        if os.path.isdir(self.hvsc):
            env["HVSC_BASE"] = self.hvsc
        if hasattr(self, "rom_data"):
            env["XDG_DATA_HOME"] = str(self.rom_data)
        if self.dj:
            env.pop("DJ_CONTROL_GID", None)
            env["SID_CONTROL_DIR"] = self.runtime.name
            args += ["--midi=follow" if self.follow.get_active() else "--midi=off",
                     f"--bpm={self.bpm.get_value():.2f}"]
        try:
            self.process = subprocess.Popen(args + [str(self.path)], env=env,
                                            stdin=subprocess.DEVNULL)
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
            if sync == "waiting":
                self.status.set_text("Waiting for MIDI clock…")
            elif sync == "off":
                self.status.set_text("Playing · MIDI off")
            else:
                self.status.set_text(f"Playing · MIDI Follow · {state['midi_bpm']} BPM")
            return True
        except (OSError, ValueError, KeyError):
            self.status.set_text("Player control unavailable")

    def refresh(self):
        if self.process:
            code = self.process.poll()
            if code is None:
                if self.level_pending and self.level_timer is None:
                    self.send_levels()
                else:
                    self.control("status")
            else:
                self.process = None
                self.status.set_text("Finished" if not code else f"Player exited ({code})")
        return True

    def stop(self):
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
