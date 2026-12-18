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

## Optional C64 ROMs

Most tunes work without ROMs. For tunes that need them, choose **ROM folder…**
and press Play. Supply your own files named `kernal` (8192 bytes), `basic`
(8192 bytes) or `chargen` (4096 bytes), optionally ending in .rom or .bin.
The selection lasts for this session and uses temporary links, not copies.
Explicit ROM paths in sidplayfp.ini take precedence. No ROMs are included.

## Optional MIDI Follow

The standard player works without MIDI. For the experimental studio controls,
set `SIDPLAYFP` to a custom executable supporting `--midi=off|follow`,
`--bpm` and the SID_CONTROL_DIR control socket. That build is not bundled.

    SIDPLAYFP=/path/to/sidplayfp /usr/bin/python3 mira_sidplay.py

Set **Original BPM** to the tune's native tempo. Select **MIDI Follow** and
route one ALSA MIDI master to SIDPlayFP Clock In. Waiting means the player
needs a transport start or downbeat and clock pulses. Changing subtunes
restarts the engine, so reconnect the MIDI port if necessary.
The GUI uses a private socket, separate from other studio players.
