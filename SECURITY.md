# Security policy

HostVector is a read-only monitoring tool. Report suspected security vulnerabilities privately to the repository maintainer; do not post credentials, private IP addresses, SSH keys, production logs, or configuration files in public issues. If private vulnerability reporting is enabled on GitHub, use the repository's Security tab.

## Boundaries

- The API listens on IPv4 loopback only. It has no application-level login; local processes can read its data. Access remotely through a verified SSH tunnel, never through an unauthenticated public reverse proxy.
- Central-to-agent SSH uses a separate Ed25519 key and a forced read-only command. Host-key verification is mandatory. The installer does not change global SSH settings.
- Desktop authentication uses existing OpenSSH credentials. Remembering connection metadata locally is enabled by default and can be disabled. Automatic connection is opt-in. Key bytes and passwords are not stored in app settings.
- API responses and remote agent output are size-limited; HTTP and SSH requests are time-limited. The browser uses text nodes for untrusted strings and a restrictive Content Security Policy.
- No runtime telemetry is sent to a third party. Build-time package downloads are necessary to compile the Avalonia desktop app.

## Remaining verification

This beta is not a security certification. A live SSH enrollment and real Windows runtime have not been tested. Review the current operating-system/OpenSSH and NuGet dependency advisories, test installation on an isolated VPS, and verify host identities before using it with production infrastructure.
