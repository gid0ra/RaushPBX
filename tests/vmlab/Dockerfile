# QEMU/KVM test lab for RaushPBX (tests/vmlab/lab.sh). Never part of an installation.
FROM debian:trixie-slim
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      qemu-system-x86 qemu-utils ovmf seabios ipxe-qemu xorriso \
      dnsmasq-base nftables iproute2 socat openssh-client novnc websockify tini \
    && rm -rf /var/lib/apt/lists/*
COPY vm.sh /usr/local/bin/rpbx-vm
RUN chmod 0755 /usr/local/bin/rpbx-vm
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/rpbx-vm"]
