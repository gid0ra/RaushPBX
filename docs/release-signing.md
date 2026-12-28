# Release signing

**English** · [فارسی](release-signing.fa.md)

For the maintainer. A device installs a release only when its manifest is signed by a key the device trusts. The tools are in `deploy/release/`; signatures are made with [minisign](https://jedisct1.github.io/minisign/).

## What is signed

- `manifest.json` of each release: the version and the digest of every image, PostgreSQL and Redis included, and the SHA-256 of `deploy.tar.gz` (compose file, scripts and services, exactly as in the commit). Its signature is `manifest.json.minisig`.
- `keys-<number>.json`: the public keys that devices trust, at least two: `primary` and `spare`. List 1 comes with the installation. Every later list is signed by a key of the list before it.

A device takes list *n+1* only when a key of its list *n* signed it. The new list replaces the old one, so a key that is left out is revoked. All lists ship with every release and are never changed or removed: a device several releases behind takes them one after the other.

## The two secret keys

| Key | Where | Used |
|---|---|---|
| `primary` | The maintainer's own computer | For every release |
| `spare` | Offline, for example on two USB sticks in different places | Only to replace keys |

- Each key has its own pass phrase. minisign asks for it in the terminal. No script takes it as an argument, a variable or a file. Never type it into a chat or an issue.
- Never copy a secret key to a server, to GitHub or into this repository.

## Make the keys (once)

Install minisign (Windows: `winget install jedisct1.minisign`; Debian: `apt install minisign`). In your own terminal, in a folder outside the repository:

```bash
minisign -G -E -p primary.pub -s primary.key
minisign -G -E -p spare.pub -s spare.key
```

`-E` makes Ed25519 keys. minisign 2 needs it: its default is a newer kind of key that minisign 0.12 on the devices (Debian 13) cannot check, and `maintain.py` refuses such a key. minisign 0.12 makes only Ed25519 keys and does not know `-E`; leave it out there.

Then, in the repository, write list 1 from the two **public** files and commit it:

```bash
python deploy/release/maintain.py keys --number 1 --add primary=PATH/primary.pub --add spare=PATH/spare.pub
```

Move `spare.key` to the offline places and delete it from the computer.

## Sign a release

Push the tag `vX.Y.Z` and wait for the **Images** workflow; it makes a draft release with `images.txt`. Then, on the tag's checkout:

```bash
python deploy/release/maintain.py sign X.Y.Z --sign-with PATH/primary.key --upload
```

It first checks with GitHub that the Images workflow of this repository built every image from this tag and from exactly the commit you have checked out, and stops otherwise. The checkout must have no local changes. Then it shows the manifest, minisign asks for the pass phrase, the signature is checked the way a device does, and the files are added to the draft. PostgreSQL and Redis come from the compose file in your checkout. Publish the release afterwards.

## Replace a key

Make a new key pair as above. Then write the next list with the keys that should count from now on, signed by a key that is still trusted:

```bash
python deploy/release/maintain.py keys --number 2 --add primary=PATH/new.pub --add spare=PATH/spare.pub --sign-with PATH/spare.key
```

Commit both new files (`keys-2.json` and its `.minisig`) and make a release.

**A key is lost** (nobody else has it): sign the next list with the other key, with a new key in place of the lost one. There is no hurry, but until then nothing is left if the other key is lost too.

**A key has leaked** (somebody else may have it, pass phrase included):

1. At once, write the next list without it, signed by the other key, and add a new key.
2. Make a release signed by a key of the new list, and tell every user to update now.
3. Check the assets of all GitHub releases against your own records.

Until a device has taken the new list, it still trusts the leaked key. Whoever holds it could give such a device their own next list, if they can also make the device load it. So the warning to users matters as much as the new list.

**Both keys are lost or leaked:** devices cannot follow by themselves. Make two new keys and a new list, and let every user replace the device's key list by hand from the console, after comparing the keys through a second channel.

## On the device

```bash
python3 deploy/release/trust.py init   --state FILE --keys deploy/release/keys   # first installation
python3 deploy/release/trust.py keys   --state FILE --keys FOLDER                # take newer lists
python3 deploy/release/trust.py verify --state FILE --manifest manifest.json --version X.Y.Z --installed X.Y.Z
```

`--installed` refuses a release older than the installed one. The updater will run these; nobody needs to type them.
