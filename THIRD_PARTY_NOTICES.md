# Third-party notices

RaushPBX itself is under AGPL-3.0-or-later ([LICENSE](LICENSE)). It uses the parts below, each under its own license. Checked on 2026-12-30: nothing was found that does not fit.

## In the images

| Part | License | Where the text is |
|---|---|---|
| Libraries of the panel (React, React Router, TanStack Query, i18next and what they need; base styles of Tailwind CSS) | MIT | `/licenses.txt` of the panel, made at every build |
| Font Vazirmatn | OFL-1.1 | `/licenses.txt` of the panel |
| Python packages of the API | MIT, BSD, Apache-2.0, PSF-2.0; asyncssh: EPL-2.0 or GPL-2.0-or-later, used under the GPL | `*.dist-info` in the API image |
| FFmpeg (Debian package), run as a separate program | GPL-2.0-or-later | `/usr/share/doc/ffmpeg` in the API image |
| [Asterisk](https://www.asterisk.org) 24, a separate program that is controlled over ARI and AMI | GPL-2.0, with permission to link OpenSSL | `/usr/share/doc/asterisk` in the Asterisk image |
| English prompts of Asterisk, spoken by Allison Smith | Creative Commons Attribution-ShareAlike | `LICENSE-*` and `CREDITS-*` in `/var/lib/asterisk/sounds/en` |
| Music on hold from opsound.org (macroform: cold day, robot dity, the simplicity) | Creative Commons Attribution-ShareAlike 3.0 | `LICENSE-*` and `CREDITS-*` in `/var/lib/asterisk/moh` |
| System packages of Debian and Alpine | their own | `/usr/share/doc` and `/usr/share/licenses` |

"Asterisk" is a trademark of Sangoma. RaushPBX is not made, supported or endorsed by Sangoma.

## Separate images that the installation downloads

| Part | License |
|---|---|
| PostgreSQL 17 | PostgreSQL License |
| Redis 8 | RSALv2, SSPLv1 or AGPL-3.0; used under the AGPL-3.0 |

## Source code

- RaushPBX: the link **Source code** in the panel.
- Asterisk: unchanged, from [downloads.asterisk.org](https://downloads.asterisk.org/pub/telephony/asterisk/releases/); version and checksum are in `asterisk/Dockerfile`.
- FFmpeg and other Debian packages: unchanged, from [snapshot.debian.org](https://snapshot.debian.org/), by the version that `dpkg -l` shows in the image.

## Persian prompts (planned for v0.10.0, not in any image yet)

Made with a computer voice: [Piper](https://github.com/OHF-Voice/piper1-gpl) (GPL-3.0-or-later), used as a tool only and not shipped.

| | |
|---|---|
| Voice | `fa_IR-ganji-medium` |
| Source | [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices/tree/b35e8d70c72a6e090b48d2886a80bce91d8a9593/fa/fa_IR/ganji/medium), revision `b35e8d70c72a6e090b48d2886a80bce91d8a9593` |
| Model file | last changed 2025-04-28 (`3cc32fd004ef9552c85a1fb7c17732657fe237b2`), SHA-256 `6a98504bb77dc2fd3a863c977d37e67a6a525fdf661917385d569a3ff78e6cae` |
| License of the model repository | MIT |
| Checked on | 2026-12-30 |

`MODEL_CARD` of the voice, word for word:

```text
# Model card for ganji (medium)

* Language: fa_IR (Persian, Iran)
* Speakers: 1
* Quality: medium
* Samplerate: 22,050Hz

## Dataset

* URL: https://tts.datacula.com/
* License: CC0

## Training

Finetuned from fa_IR Amir voice (medium quality).
```

The voices it was trained from, by their own cards: `amir` (CC0), and before it `rdh` (CC0 1.0; its [source](https://github.com/r-dh/dutch-vl-tts) says the same).

**Not confirmed:**

- The site of the data, tts.datacula.com, does not exist any more. That the data of `ganji` is CC0 is stated only by the `MODEL_CARD`. A [copy of the site from 2025-01-19](http://web.archive.org/web/20250119224818/https://tts.datacula.com/) is in the Internet Archive; it has not been read yet.
- The data of `amir` was [published by its makers](https://huggingface.co/datasets/SadeghK/datacula-pertts-amir) under Apache-2.0, not CC0. Both licenses allow this use; Apache-2.0 asks for its text and notices to be passed on, so the package of prompts has to carry them.
