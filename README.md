# HostVector — 1.0.0-beta.2

Self-hosted, read-only Linux server monitoring. Python core and agents, C# / Avalonia desktop client, responsive web dashboard. No account, external telemetry, public HTTP listener or hardcoded production inventory. This is a beta release; the server core is 1.0.0-beta.1.

## Download

Download `HostVector-Setup-x64.exe` (Windows installer), or `HostVector-Portable-x64.zip` (portable client) from GitHub Releases. For Linux, download `HostVector-Linux.zip`, which contains four standalone shell scripts. See `INSTALL.md` for deployment instructions. The source archive does not contain compiled binaries.

## Start with `--test`

On Debian 12 / Ubuntu 22.04 or newer, extract `HostVector-Linux.zip` (or enter `server/` in the source checkout). Python 3.10+ and normal Linux utilities are required. Standalone R3 scripts install missing supported packages on real runs using apt on Debian/Ubuntu; --test never installs packages. An existing SSH server is required for agent deployment; configure it separately if absent.

```bash
bash install-monitor.sh --test
bash install-agent.sh --test
```

The central dry run copies the exact application files, validates the configuration and unit fields, collects read-only local metrics, creates an isolated SQLite WAL database, exercises HTTP status/info/history and web assets on an OS-selected loopback port, and generates a temporary SSH identity when OpenSSH is available. The agent dry run validates configuration and, when provided, the central public key and staged forced command. Test files are removed on exit; no system user, service, package, production database or real config is created/modified. Missing prerequisites and conflicts return nonzero. A test does not guarantee systemd sandbox startup, real SSH access or production stability. It does not probe configured remote nodes during central staging.

## Existing Mivvi Monitor beta installation

On the existing central server only:

```bash
sudo bash update-monitor.sh --legacy --test
```

This validates the existing inventory and agent configuration, checks the service account's read permissions, and runs an isolated API/DB smoke test. It deliberately does not open the production database or restart anything. The old service name and paths are retained for compatibility; the product itself is HostVector. When the report passes, review it and back up the host before explicitly running `sudo bash update-monitor.sh --legacy` (without `--test`). The updater stops only that service, copies application/config/state into a protected root-only backup, replaces only the five application files, starts it, and checks `/api/info`. On failure it attempts to restore prior application files and the previously active service. The database is never overwritten automatically; the backup includes keys, so keep it private. Old remote agents remain compatible. Do not execute simultaneous provisioning/update operations. Desktop beta.2 imports a previously remembered MivviMonitor profile when HostVector has no saved profile. Fresh installations have new HostVector-specific paths and a resource-limited systemd unit; the legacy updater intentionally does not rewrite the old unit or add these limits.

## Fresh deployment (after test passes)

1. On a clean central VPS, run `sudo bash install-monitor.sh`. It refuses detected existing paths/accounts, legacy central service or occupied API port. It creates a dedicated unprivileged service account and displays its **public** key. Config: `/etc/hostvector/nodes.json`; state: `/var/lib/hostvector`; service: `hostvector.service`.
2. On each additional VPS, copy the standalone `install-agent.sh` file. Run `bash install-agent.sh --test 'ssh-ed25519 YOUR_REAL_PUBLIC_KEY'`, then `sudo bash install-agent.sh 'ssh-ed25519 YOUR_REAL_PUBLIC_KEY'`. Replace the complete quoted string with the public key from step 1. A dedicated SSH account accepts a restricted, fixed read-only command. No additional inbound agent port or global SSH/firewall/VPN policy is changed. Some existing SSH policies may prevent login to the new system account; do not weaken global SSH security.
3. Independently verify the remote host's Ed25519 fingerprint via a trusted session or provider console (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`). On the central VPS:

```bash
sudo bash enroll.sh --test SERVER_HOST SHA256:VERIFIED_FINGERPRINT --id edge-1 --name 'Remote server' --probe-port 443
sudo bash enroll.sh SERVER_HOST SHA256:VERIFIED_FINGERPRINT --id edge-1 --name 'Remote server' --probe-port 443
sudo systemctl restart hostvector.service
```

Replace placeholders. An optional positional SSH port follows the fingerprint (default 22); `--probe-port` is optional and is TCP only. Enrollment verifies the pinned key and actually reads remote metrics using the existing central identity. `--test` uses temporary known_hosts and inventory, never adds a node or restarts services. Real enrollment persists the verified host key and node entry, then prints the restart command. A mismatch or duplicate ID is rejected. For the existing legacy central deployment, use `enroll.sh --legacy` and, for new HostVector agents, `--ssh-user hostvector-agent`. Existing legacy agents use `mivvi-monitor` explicitly. Never publish real SSH identities or inventory.

Example inventory (documentation-only addresses):

```json
{"nodes":[
  {"id":"local","name":"Central server","host":"127.0.0.1","display_host":"192.0.2.10","local":true,"port":null},
  {"id":"edge-1","name":"Remote server","host":"192.0.2.11","ssh_user":"hostvector-agent","ssh_port":22,"port":443}
]}
```

`display_host` is optional and affects only the displayed address, not probe targets. Up to 32 nodes. `agent.json` supports service prefixes, explicit service names and network interface. TCP reachability does not verify application traffic; TCP socket counts are not unique users.

For updates of a fresh HostVector core use `sudo bash update-monitor.sh --test` followed, after review, by `sudo bash update-monitor.sh`. No automatic removal of the agent, account or history is provided in this beta.

## Desktop client

Desktop beta.2 remembers connection settings by default, with optional automatic connection on launch. Settings are kept under `%LOCALAPPDATA%\HostVector\connection.json`, outside the installation directory. Updates and uninstall preserve this file. Uncheck Remember and connect to clear the saved connection (only a non-sensitive opt-out marker remains). Private key contents and passwords are never saved. A previously saved MivviMonitor profile is imported once if no HostVector profile exists. The server remains at 1.0.0-beta.1; no VPS update is needed for desktop beta.2.

The API is bound to `127.0.0.1:18765`. Keep it private and use a verified SSH tunnel. The desktop app uses your existing SSH identity (not the core-to-agent identity). It supports automatic OpenSSH forwarding and existing local tunnels. Windows OpenSSH Client is required for automatic mode.

Developers: install .NET 10 SDK and run `build-windows.cmd`. Launch `dist/win-x64/HostVector.Desktop.exe` with its publish-directory files. The GitHub Actions workflow builds a self-contained x64 artifact. Installer source is in `installer/HostVector.iss` (Inno Setup 6.3+); `build-installer.cmd` builds the EXE after publishing. The desktop and installer were successfully built on the maintainer’s Windows PC before packaging; this source archive does not contain compiled binaries. Run `.\build-installer.cmd` in PowerShell to build the installer. Each builder also writes its own release asset: the portable ZIP or setup EXE. In the publication kit these go to the sibling `Release-Assets` directory; in a standalone checkout they go to `dist/release`. No extra packaging command is needed.

Browser: use the same local SSH tunnel, then open `http://127.0.0.1:18765/` locally. API data is readable by local processes with access to the listener.

## Server limits and verification

- 15-second target sampling interval, up to 8 simultaneous probes, explicit stale/unavailable states.
- SQLite WAL, serialized writes, indexed timestamp cleanup every five minutes, seven-day retention.
- 8 simultaneous HTTP handlers, 2 history requests, 8 MiB history payload budget, 6,000 samples maximum, socket and SSH timeouts.
- Fresh systemd unit: MemoryHigh=128M, MemoryMax=256M, TasksMax=64. These are configured limits, not measured memory usage or guarantees.

```bash
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 -m py_compile server/*.py
node --check server/app.js
for file in server/*.sh; do bash -n "$file"; done
```

Optional browser QA: `python -m pip install playwright==1.57.0`, `python -m playwright install chromium`, then `python tests/browser_check.py`. `--offline` uses isolated synthetic test data; the production dashboard never loads fixtures. See `VERIFICATION.md` for tested and untested behavior.

No production keys, host inventory, VPN settings, database or executable included. A redistribution license has not yet been selected; public source visibility alone is not a license.
