# Trunk templates

**English** · [فارسی](README.fa.md)

Starting points for connecting a telephone provider. The panel offers the same choices under **Trunks → New trunk → Start from**.

| File | For |
|---|---|
| `generic-registration.json` | Providers that give you a username and password (most VoIP providers) |
| `generic-ip.json` | Providers that recognise your server by its IP address |

Each file holds a `trunk` (the body of `POST /api/trunks`) and an `outbound_route` (the body of `POST /api/outbound-routes`). Replace the example values with the ones your provider gave you. Never commit a real password: leave `password` empty here and type it in the panel.

Provider-specific templates will be added when their settings are confirmed. The test provider used by CI is described in [`tests/trunksim/README.md`](../../tests/trunksim/README.md).
