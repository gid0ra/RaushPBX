# Test lab: a throw-away virtual machine

**English** · [فارسی](README.fa.md)

One command starts a clean Debian 13 virtual machine (QEMU/KVM) for testing installs, the firewall and
updates. Everything runs in the container `rpbx_isolab`; the host gets no new package, port or
firewall rule.

## Run

On a Linux host with Docker and KVM (`/dev/kvm`), as a user who may use Docker:

```bash
tests/vmlab/lab.sh up                    # UEFI, no internet, 20 GB disk
tests/vmlab/lab.sh up --bios --online    # BIOS, with internet
tests/vmlab/lab.sh ssh                   # shell in the VM (user lab, sudo without password)
tests/vmlab/lab.sh view my-server        # how to see the VM in your browser
tests/vmlab/lab.sh status
tests/vmlab/lab.sh down                  # shut the VM down; its disk stays
tests/vmlab/lab.sh up --keep             # start the same VM again (same firmware option)
tests/vmlab/lab.sh clean                 # remove everything the lab made
```

`up` without `--keep` always makes a new VM. The first run builds the image `rpbx/isolab:dev` (about
620 MB) and downloads the Debian image (about 430 MB, version and checksum fixed in `lab.sh`).

## See the VM in your browser

`lab.sh view my-server` prints an SSH command for your own computer (`my-server` is the name you use
with `ssh`) and the address to open. The tunnel listens on `127.0.0.1` only and ends at Unix sockets
that only your user on the server can open. The screen is logged in already, so the address contains a
password made for this VM. A second address leads to the panel, once RaushPBX with HTTPS is installed
in the VM.

## Network

The VM is `10.77.0.10` on a network that exists only inside the container.

- `--offline` (default): no internet and no DNS.
- `--online`: the internet, but not the host, its LAN or any private address range.

## Limits

- Disk: 35 GB for the lab, counting the virtual disk at its full size. `up` stops when less than 20 GB
  could stay free.
- 8 CPU threads and 10 GB memory for the container; the VM has 4 threads and 4 GB.
- Files are in `~/rpbx-isolab` (`RPBX_LAB_DIR` changes it). The container image is stored with the other
  Docker images and is not part of the 35 GB.

## Test the lab itself

`tests/vmlab/test.sh` checks all of the above in about a minute. It replaces the current VM.
