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
        self.tune = Gtk.Label(label="Tune —")
        controls.add(self.tune)
        row = Gtk.Box(spacing=10)
        box.add(row)
        self.follow = Gtk.CheckButton(label="MIDI Follow")
        row.add(self.follow)
        row.add(Gtk.Label(label="Original BPM"))
        self.bpm = Gtk.SpinButton.new_with_range(20, 400, 0.01)
        self.bpm.set_value(125)
        row.add(self.bpm)
        row.set_sensitive(self.dj)
        self.follow.connect("toggled", lambda w: self.control(
            "sync follow" if w.get_active() else "sync off"))
        self.bpm.connect("value-changed", lambda w: self.control(f"bpm {w.get_value():.2f}"))
        self.status = Gtk.Label(label="Ready" if self.dj else "Ready · MIDI unavailable")
        box.add(self.status)
        self.connect("destroy", self.close_player)
        self.timer = GLib.timeout_add(500, self.refresh)

    def choose(self):
        dialog = Gtk.FileChooserNative.new("Open SID", self, Gtk.FileChooserAction.OPEN,
                                           "Open", "Cancel")
        filt = Gtk.FileFilter()
        filt.set_name("SID tunes")
        filt.add_pattern("*.[sS][iI][dD]")
        dialog.add_filter(filt)
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            self.load(Path(dialog.get_filename()))
        dialog.destroy()

    def load(self, path):
        try:
            title, artist, count, first = metadata(path)
        except (ValueError, OSError) as exc:
            self.status.set_text(str(exc))
            return
        self.stop()
        self.path, self.count, self.number = path.absolute(), count, first
        self.title_label.set_markup("<big><b>" + GLib.markup_escape_text(title) + "</b></big>")
        self.artist.set_text(artist)
        self.play()

    def step(self, delta):
        if self.path:
            self.number = (self.number - 1 + delta) % self.count + 1
            self.play()

    def play(self):
        if not self.path:
            return self.choose()
        self.stop()
        self.tune.set_text(f"Tune {self.number}/{self.count}")
        args = [self.engine, "-q2", "-t0", f"-o{self.number}"]
        env = os.environ.copy()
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
            sync = state["sync"]
            if sync == "waiting":
                self.status.set_text("Waiting for MIDI clock…")
            elif sync == "off":
                self.status.set_text("Playing · MIDI off")
            else:
                self.status.set_text(f"Playing · MIDI Follow · {state['midi_bpm']} BPM")
        except (OSError, ValueError, KeyError):
            self.status.set_text("Player control unavailable")

    def refresh(self):
        if self.process:
            code = self.process.poll()
            if code is None:
                self.control("status")
            else:
                self.process = None
                self.status.set_text("Finished" if not code else f"Player exited ({code})")
        return True

    def stop(self):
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
