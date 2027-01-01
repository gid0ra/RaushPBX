# Ready-made hold music

`music.json` says what there is: the `id`, the `names` by panel language (`en` is needed), the audio `file` and its SHA-256. The music is written in `make.py`.

**The audio is not in Git.** To build an image with it, put the FLAC files of `music.json` here before the build. A file with another checksum stops the build. Git ignores the files. Without them the build works too; that music is then not offered in the panel, and the free music of Asterisk plays.

The build converts each file like an uploaded track (8 kHz, the same loudness) and keeps the end fitting the beginning (`rpbx.ready_music`).

`make.py` needs numpy, mido, fluidsynth and the Debian package fluid-soundfont-gm. It writes WAV; the FLAC files hold the same audio (`flac rpbx-hold-*.wav`). With other versions of these programs the result can differ in single samples and needs new checksums in `music.json`.

New music needs an entry in `music.json` and a row in the table `music` (a migration like `0026_ready_music.py`).

Licenses: [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md#ready-made-hold-music), `licenses/`.
