# Security policy

**English** · [فارسی](SECURITY.fa.md)

## Supported versions

RaushPBX is young. Security fixes go into the latest release only; please update to it before reporting.

## Reporting a vulnerability

Please **do not** open a public issue, pull request or discussion for a security problem.

Report it privately through GitHub: open the repository's **Security** tab and choose **Report a vulnerability** ([direct link](https://github.com/gid0ra/RaushPBX/security/advisories/new)). Only the maintainers can see the report.

Helpful to include:

- the version (or commit) and how it is installed,
- what an attacker can do, and what access they need (LAN, internet, a panel account and its role),
- steps to reproduce, or a proof of concept,
- any idea for a fix.

We aim to answer within 7 days and will keep you informed until the problem is fixed. With your permission, you are credited in the advisory and the changelog.

## Scope

In scope: the code in this repository (API, web panel, the Asterisk configuration it generates, Docker images and deployment scripts).

Out of scope: weaknesses of Asterisk, PostgreSQL, Redis or other upstream projects themselves (please report those upstream), and setups that ignore the documented deployment, for example a panel or API port opened to the internet, or SIP opened to everyone without the provided firewall rules.

## Design notes

- The panel, API, ARI, AMI, PostgreSQL and Redis listen on `127.0.0.1` only; the panel is reached through an SSH tunnel.
- Every secret lives in `.env`, which is never committed. SIP and voicemail passwords are stored encrypted; revealing one is written to the audit log.
- Asterisk accepts SIP only from the phone networks (set in the panel) and the configured trunk providers.
