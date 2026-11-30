# Verification — HostVector 1.0.0-beta.1

Passed in the development container:
- 15 Python unit/integration tests (including staged core/DB/HTTP, config validation, dry-run guard and legacy API behavior).
- JavaScript syntax, Python compilation and Bash syntax checks.
- Avalonia XML well-formedness and all 56 original MainWindow named controls retained. This is not a .NET/XAML compilation test.
- Chromium/Playwright offline fixture checks: five viewport widths (320–1440 px), filters, selection, stale data, charts, pause/resume and error recovery. Browser checks use synthetic data, not live VPS metrics.
- Actual central `--test` staged the application, created a disposable SQLite WAL database, collected local metrics, and exercised HTTP info/status/history/assets. It returned nonzero because this container lacks OpenSSH client/keygen and running systemd. The disposable-key step was mocked in the dry-run unit test, not verified here with a real OpenSSH key generator.

Not verified: native Windows/.NET build, Inno Setup compilation, real systemd deployment/account creation, live SSH enrollment and remote agent update, production legacy migration and long-duration memory/CPU stability. No user's VPS was modified during this development turn. Fresh-install memory limits are configuration only, not measured usage. Run `update-monitor.sh --legacy --test` on the existing central server before considering any production update.

## Desktop beta.2 / R3 packaging

Server sources and standalone scripts synchronized with the R3 payload. User-provided VPS logs confirm legacy update, staging and live API startup on Ubuntu 26.04, and earlier R2 enrollment on Estonia. Fresh installations and dependency bootstrap across distributions remain unverified. Desktop settings regression tests are included, but the development container has no .NET SDK or Inno Setup; Windows compilation, UI and installer behavior require CI or local testing.

Current packaging checks: 15/15 Python tests passed, Bash and JavaScript syntax passed, XML parsed, all four R3 embedded payloads match source and original R3 scripts. New C# settings tests not executed locally (no SDK).
