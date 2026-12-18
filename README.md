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

On studio builds with loop support, **↻ Loop** repeats the selected subtune
from the beginning. Toggle it before or during playback. The engine uses
the HVSC song length or configured default, falling back to three minutes.
Hover over Loop to see the duration. Loop off keeps the original unlimited
playback. In MIDI Follow the next pass waits for a new downbeat.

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
