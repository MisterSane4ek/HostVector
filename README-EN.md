# HostVector

**[RU](README-RU.md) | EN**

A self-hosted Linux server monitoring platform. HostVector combines a Python Monitor Core and Linux Agent, SSH communication with host-key verification, and a C# / Avalonia Windows desktop client.

## Beta 3 — update prepared on 15 December 2026

Beta 3 is delivered as an **overlay update kit** for a precisely pinned repository revision. It is not a complete source-code archive. The kit contains Windows desktop UI and branding changes, a manual update-check flow, bounded server polling, incident history, and a server-side CLI.

### Included in the update kit

- Redesigned Windows desktop client and the HV brand mark.
- Manual GitHub Releases update checks, optional beta channel, release notes, and download progress.
- Installer size and SHA-256 validation; installation is handed off to the normal Inno Setup wizard. No silent background installation.
- Bounded server polling (up to 8 concurrent checks).
- SQLite incident history and opt-in Telegram alerts for total availability loss and recovery.
- Server CLI with a numbered menu, incident history, and notification setup.

See BETA3_README.md inside the kit for implementation details and limitations.

## Get Beta 3

The update kit has been prepared locally, but the ZIP and Windows installer have not yet been attached to GitHub. Do not treat files in this repository as a downloadable release until the official v1.0.0-beta.3 GitHub Release is published.

> This kit is neither the complete source tree nor a Windows installer. prepare.py downloads the pinned base source revision, verifies Git blob SHA-1 values for the files it changes, and applies the overlay into a new directory.

The Windows installer is intended to be distributed as a separate GitHub Release asset after the release package has been verified and uploaded. Do not download executables from unofficial mirrors.

## Prepare and build

Requirements: Python 3.10+, .NET 10 SDK, Inno Setup 6.3+, and access to GitHub/NuGet.

1. Extract the update kit into a separate working directory.
2. Run python prepare.py.
3. Review the generated source tree and read BETA3_README.md.
4. Build the installer with python build-installer.py.

The native Windows build, installation over Beta 2, and regression check for preserving %LOCALAPPDATA%\\HostVector\\connection.json must be performed on a test Windows system before production use.

## Architecture and security

- Server components run on Linux; the Windows application is the monitoring and management client.
- SSH host-key verification is retained.
- No external telemetry is intended.
- Telegram alerts are disabled by default and opt-in.
- Never publish real server addresses, SSH keys, passwords, Telegram tokens, configurations, or databases.

## Verification status

According to the Beta 3 documentation, Python syntax checks and XML resource parsing passed. Native .NET/Avalonia compilation, Inno Setup compilation, Windows application launch, installation/upgrade regression, and VPS testing were not performed in the preparation environment. Beta 3 must therefore be treated as a preliminary beta, not a stable production release.

## License

Before redistribution, verify that a license applies to the complete repository and its dependencies. Public source visibility alone does not grant reuse rights.
