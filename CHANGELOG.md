# Changelog

## Desktop 1.0.0-beta.2 (server unchanged)

- Remember connection enabled by default; optional automatic connection.
- Import previously saved MivviMonitor profile; explicit opt-out prevents reimport.
- Preserve user settings during reinstall/uninstall; storage errors shown.
- Bundle exact R3 standalone Linux scripts.
- Add isolated settings-store regression tests and Windows CI step.

## HostVector 1.0.0-beta.1

- Independent HostVector identity, redesigned desktop and browser dashboards, fleet summary and separate resource cards.
- Fresh central and agent install, fingerprint-verified enrollment, legacy-compatible core update with protected backup.
- Non-mutating `--test` with temporary application, configuration, local API, database and optional temporary SSH key; missing dependencies are reported as blockers.
- SQLite writes serialized, timestamp index, cleanup throttled, HTTP/history concurrency bounded.
- Optional display-only address, compatible with existing agents and API clients.
- Windows self-contained build and Inno Setup installer source; actual installer build not verified.
