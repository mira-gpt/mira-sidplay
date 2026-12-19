# MEGA65 Open ROMs — generic C64 set

These are separate, unmodified replacement ROMs, not Commodore firmware.
Copyright Paul Gardner-Stephen (2019) and Roman Standzikowski (2019–2021).
LGPL-3.0-or-later, with additional notices for BASIC in LICENSE. See
COPYING.LESSER and COPYING for your rights, including redistribution and
modification. Provided without warranty. No Mirave restriction applies to these files.

Upstream: https://github.com/MEGA65/open-roms/tree/5192c683a098204e835b8c5529ecd24c808eba92

The sidplayfp directory contains bin/kernal_generic.rom, bin/basic_generic.rom
and bin/chargen_openroms.rom renamed to kernal, basic and chargen.
Keep BASIC and KERNAL together. LICENSE includes the upstream MIT notice
added later at ad178dbe4d48cd6a317737a8e0e7e662f7e33d32.

source.tar.gz contains the corresponding source tree and build scripts
without prebuilt ROM and cartridge images. Extract it, enter the source
directory and supply the external ACME assembler in 3rdparty/acme
(https://github.com/MEGA65/acme/tree/dbddab48a1eaaeee41333178a8964aec23e84961).
See the upstream Makefile targets build/basic_generic.rom,
build/kernal_generic.rom and build/chargen_openroms.rom.
