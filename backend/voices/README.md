# Voices of the system prompts

One folder for each voice: `voice.json` says what it is, `rules/<language>.conf` how numbers, dates and times are put together (Asterisk `say.conf` syntax). A new voice needs no change of the code.

**The audio is not in Git.** To build an image with it, put the archive `<id>.zip` here, beside the folders, before the build. Its SHA-256 has to be the `archive_sha256` in `voice.json`, otherwise the build stops. Git ignores the archives. Without an archive the build works too; that voice is then not offered in the panel. English is always there: it is part of Asterisk.

| In the archive | |
|---|---|
| `<id>/sounds/<name>.wav`, `<id>/sounds/digits/<name>.wav` | 8 kHz, 16 bit, mono; every name of `files` |
| `<id>/licenses/*` | licenses and credits; they go into the image with the audio |

In `voice.json`:

| Field | |
|---|---|
| `id` | name of the folder: small letters, digits, `-` |
| `language`, `code` | language code and a short name; together the folder that Asterisk plays from, `fa_female` |
| `names` | name in the panel, by panel language; `en` is needed |
| `gender`, `preselected` | `male`, `female` or `null`; the voice offered first for its language |
| `computer` | `true`: the panel says that a computer made the voice |
| `rules` | which file in `rules` |
| `sample` | the files of the sample in the panel, one sentence |
| `files` | all prompts of the voice. What is missing here is English |

`rules/en.conf` is used for English calls as soon as another voice is chosen, because Asterisk then takes all rules from the generated file.

Licenses of the voices: [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md#persian-prompts).
