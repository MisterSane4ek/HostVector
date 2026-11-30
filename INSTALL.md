# HostVector 1.0.0-beta.2 — installation

Download `HostVector-Setup-x64.exe` directly for Windows, or `HostVector-Portable-x64.zip` for portable use. Download and extract `HostVector-Linux.zip` for the four standalone Linux scripts. No SDK or Inno Setup is required for end users.

## Linux central server (Debian 12 / Ubuntu 22.04 or newer)
Copy only install-monitor.sh to the central VPS. Run:

```bash
bash install-monitor.sh --test
sudo bash install-monitor.sh
```
Review the test before installing. The installer prints the central SSH public key. Keep private keys private. The API listens on loopback port 18765.

## Additional Linux servers
Copy only install-agent.sh to each secondary VPS. An existing SSH server is required. Replace the placeholder with the complete central public key:

```bash
bash install-agent.sh --test 'ssh-ed25519 YOUR_REAL_PUBLIC_KEY'
sudo bash install-agent.sh 'ssh-ed25519 YOUR_REAL_PUBLIC_KEY'
```
On the secondary server, obtain its trusted SSH host fingerprint:

```bash
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```
Copy enroll.sh to the central VPS and replace the host and fingerprint below with verified values:

```bash
sudo bash enroll.sh --test SERVER_HOST SHA256:VERIFIED_FINGERPRINT --id edge-1 --name 'Remote server'
sudo bash enroll.sh SERVER_HOST SHA256:VERIFIED_FINGERPRINT --id edge-1 --name 'Remote server'
sudo systemctl restart hostvector.service
```

## Windows
Run HostVector-Setup-x64.exe. In the client, enter the central server SSH address, user, port, private key path and known_hosts path. The default remote API port is 18765. Windows OpenSSH Client is required for automatic tunneling. Verify SSH host identity. Do not expose the HTTP API publicly.

## Updates
On the central VPS copy update-monitor.sh and run:

```bash
sudo bash update-monitor.sh --test
sudo bash update-monitor.sh
```
For legacy Mivvi Monitor installations add `--legacy` to both commands. Review backup and test results first. Beta software: retain backups. See repository README for detailed limitations.
