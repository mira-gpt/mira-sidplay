# Mira SIDPlay

A Linux desktop player for Commodore 64 SID music. Open a PSID or RSID
file, see the title and composer, and step through subtunes without a terminal.
The GTK 3 interface uses a separate **sidplayfp** process for emulation.

## Run

Install Python 3, PyGObject, GTK 3 introspection data and sidplayfp. On Debian
or Ubuntu the packages are `python3-gi gir1.2-gtk-3.0 sidplayfp`.

    /usr/bin/python3 mira_sidplay.py
    /usr/bin/python3 mira_sidplay.py /path/to/tune.sid

Opening a file starts playback. Play restarts the selected subtune; Stop
ends playback. Type a **Tune #** and press Enter or Play. The arrow buttons
wrap around the subtune list.

On first open, Mira picks the longest known subtune using the HVSC
`DOCUMENTS/Songlengths.md5` database. Select **HVSC Folder…** or open a
tune inside an HVSC collection. Without timing data, the SID's own start
tune is used. Your manual selection takes priority on future opens, even
after a restart or file rename. Choices are stored by file fingerprint in
`$XDG_CONFIG_HOME/mira-sidplay/subtunes/` (normally under `~/.config`).

On studio builds with loop support, **↻ Loop** repeats the selected subtune
from the beginning. Toggle it before or during playback. The engine uses
the HVSC song length or configured default, falling back to three minutes.
Hover over Loop to see the duration. Loop off keeps the original unlimited
playback. In MIDI Follow the next pass waits for a new downbeat.

## Library and headphones

Choose **HVSC Folder…** and type in the search box. Words match anywhere
in the relative path, ignoring case. The first search scans subfolders in
the background. Enter plays the first result; double-click to pick another.
Narrow the search if there are more than 250 matches. Reselect the folder
to rescan after adding files.

Select a separate headphone output and toggle **Headphones** to move only
SIDPlay's sound without restarting the song. Toggle off to return to the
default output (or the inherited `PULSE_SINK`). The device is remembered,
but the toggle starts off. Use **Refresh outputs** after connecting devices.
Requires PulseAudio or PipeWire-Pulse and `pactl` (Debian: `pulseaudio-utils`).
Disconnecting a device during playback can cause the audio server to reroute
sound, so stop playback before unplugging headphones during a show.

## Optional C64 ROMs

The studio includes the [MEGA65 Open ROMs](open-roms/NOTICE.md) generic
set with source and license texts. SIDPlay uses it automatically unless
you already have local sidplayfp ROMs or configured ROM paths. To override
the bundled set, click **ROMs: MEGA65…** or **ROM folder…**
and press Play. Supply your own files named `kernal` (8192 bytes), `basic`
(8192 bytes) or `chargen` (4096 bytes), optionally ending in .rom or .bin.
The selection lasts for this session and uses temporary links, not copies.
Explicit ROM paths in sidplayfp.ini take precedence. No original Commodore
ROMs are included. Keep the entire open-roms folder beside mira_sidplay.py
when assembling a release payload.

## Optional MIDI Follow

The standard player works without MIDI. For the experimental studio controls,
set `SIDPLAYFP` to a custom executable supporting `--midi=off|follow`,
`--bpm` and the SID_CONTROL_DIR control socket. That build is not bundled.

    SIDPLAYFP=/path/to/sidplayfp /usr/bin/python3 mira_sidplay.py

Set **Original BPM** to the tune's native tempo. Select **MIDI Follow** and
route one ALSA MIDI master to SIDPlayFP Clock In. Waiting means the player
needs a transport start or downbeat and clock pulses. Changing subtunes
restarts the engine. With the studio auto-connect build each launch subscribes
to ALSA Midi Through port 0. Set `SID_MIDI_SOURCE=none` for manual routing
or specify a different ALSA client:port. Use only one clock source.
The GUI uses a private socket, separate from other studio players.

## Live mixer

Studio builds advertising `--levels=` show SID 1, SID 2, SID 3 and Master.
All four sliders start at 100% and stay set across songs and subtunes until
the app closes. Master goes up to 200% on supported builds, with a mark at
100%. Boosting loud tunes can cause clipping. Each voice slider acts before the chip filter, across all
chips. Master also controls samples and the output of MIDI time stretching.
The controls do not edit the tune. Stock sidplayfp lacks this mixer.
