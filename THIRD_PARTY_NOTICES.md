# Third-party notices

RaushPBX itself is under AGPL-3.0-or-later ([LICENSE](LICENSE)). It uses the parts below, each under its own license. Checked on 2026-12-30: nothing was found that does not fit.

## In the images

| Part | License | Where the text is |
|---|---|---|
| Libraries of the panel (React, React Router, TanStack Query, i18next and what they need; base styles of Tailwind CSS) | MIT | `/licenses.txt` of the panel, made at every build |
| Fonts Vazirmatn and Inter (the name RaushPBX) | OFL-1.1 | `/licenses.txt` of the panel |
| Python packages of the API | MIT, BSD, Apache-2.0, PSF-2.0; asyncssh: EPL-2.0 or GPL-2.0-or-later, used under the GPL | `*.dist-info` in the API image |
| FFmpeg (Debian package), run as a separate program | GPL-2.0-or-later | `/usr/share/doc/ffmpeg` in the API image |
| [Asterisk](https://www.asterisk.org) 24, a separate program that is controlled over ARI and AMI | GPL-2.0, with permission to link OpenSSL | `/usr/share/doc/asterisk` in the Asterisk image |
| English prompts of Asterisk, spoken by Allison Smith | Creative Commons Attribution-ShareAlike | `LICENSE-*` and `CREDITS-*` in `/var/lib/asterisk/sounds/en`; the copy to listen to in the panel: `/usr/share/rpbx/voices/asterisk-en` in the API image |
| Music on hold from opsound.org (macroform: cold day, robot dity, the simplicity) | Creative Commons Attribution-ShareAlike 3.0 | `LICENSE-*` and `CREDITS-*` in `/var/lib/asterisk/moh` |
| Persian prompts, made with a computer voice (only in images built with the audio, see [below](#persian-prompts)) | Woman: CC BY 4.0; man: MIT | `/usr/share/rpbx/voices/*/licenses` in the API image |
| Ready-made hold music (only in images built with the audio, see [below](#ready-made-hold-music)) | Music: CC0 1.0 proposed; sounds of the instruments: MIT | `/usr/share/rpbx/music/licenses` in the API image |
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

## Persian prompts

The audio is not in Git; [backend/voices/README.md](backend/voices/README.md) says how it gets into the API image.

Made with a computer voice: [Piper](https://github.com/OHF-Voice/piper1-gpl) (GPL-3.0-or-later), used as a tool only and not shipped. There are two voices: a man (`ganji`) and a woman (`mana`).

### Man: ganji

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

### Woman: mana

> Persian VITS TTS, created by **Ali Fathi** (<https://github.com/alifthi>), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The prompts were made with this model and converted to 8 kHz for telephony.

This credit is a condition of the license: it stays wherever the prompts go.

| | |
|---|---|
| Voice | speaker 3, `mana` |
| Source | [alifthi/persian-TTS](https://huggingface.co/alifthi/persian-TTS/tree/6187d7638c4f22ec8b1ab79a07f7f369ffd94661), revision `6187d7638c4f22ec8b1ab79a07f7f369ffd94661` (2026-11-21) |
| Model file | `onnx/model.onnx`, SHA-256 `1485d0360f92045b8a682cdfefa9d072cec604399f9e4585edaa2dcf5b77130b` |
| License of the model | CC-BY-4.0 |
| Checked on | 2026-12-30 |

What it was trained on, by its model card. The license is also the one on the page of each dataset; the revision is the current one on the day of the check, because the model card names none.

| Data | Maker | License | Revision |
|---|---|---|---|
| [Mana-TTS](https://huggingface.co/datasets/MahtaFetrat/Mana-TTS) | Mahta Fetrat Qharabagh, Zahra Dehghanian, Hamid R. Rabiee | CC0-1.0 | `698f7f7bfe7a8fc665e9c4c0ca9eea7e0d49f64f` |
| [GPTInformal-Persian](https://huggingface.co/datasets/MahtaFetrat/GPTInformal-Persian) | MahtaFetrat (Hugging Face) | CC0-1.0 | `52d7933c616c7e74373c501a92803eecc89486c9` |
| [FLEURS](https://huggingface.co/datasets/google/fleurs) | Conneau et al., Google | CC-BY-4.0 | `70bb2e84b976b7e960aa89f1c648e09c59f894dd` |
| [Persian-Speech-Dataset](https://huggingface.co/datasets/SeyedAli/Persian-Speech-Dataset) | SeyedAli (Hugging Face) | MIT | `83fee315eca9d3073576760bb96a12785bf2d911` |
| [Piper `_base_model`](https://huggingface.co/datasets/rhasspy/piper-checkpoints), the starting point | rhasspy | MIT | `b18a8fea65d1e6b6519648456cabeff5d76ab8de` |
| [LibriTTS-R](https://www.openslr.org/141/), data of the starting point | Koizumi et al., after LibriTTS by Zen et al. | CC-BY-4.0 | |

**Not confirmed:** the licenses above are what the makers state. Whether the speakers agreed to a computer voice was not found out.

## Ready-made hold music

Handpan, Saxophone and Harmonica. The audio is not in Git; [backend/music/README.md](backend/music/README.md) says how it gets into the API image.

- **Music:** written for RaushPBX, with the help of AI ([make.py](backend/music/make.py)). Proposed license: CC0 1.0. **Not confirmed yet:** the project owner decides before the public release.
- **Sounds of the instruments:** FluidR3_GM by Frank Wen, from the Debian package `fluid-soundfont-gm`, MIT license. The handpan itself is made by code. The sound font is not part of RaushPBX.

```text
Copyright (c) 2000-2002, 2008 Frank Wen
Copyright (c) 2008 Toby Smithe

Permission is hereby granted, free of charge, to any person
obtaining a copy of this software and associated documentation
files (the "Software"), to deal in the Software without
restriction, including without limitation the rights to use,
copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the
Software is furnished to do so, subject to the following
conditions:

The above copyright notice and this permission notice shall be
included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES
OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT
HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR
OTHER DEALINGS IN THE SOFTWARE.
```
