# HostVector 1.0.0-beta.3

**Статус:** предварительная beta-версия; не production-certified.  
**Базовый коммит:** 0abb27efb2fd8bfbfbfcb1786847a88b58ca80c9.  
**Поставка:** overlay-пакет обновления, не полный архив исходников.

## RU — Что нового

- Обновлённый интерфейс Windows-клиента и фирменный знак HV.
- Ручная проверка обновлений через GitHub Releases, выбор beta-канала, описание релиза и прогресс загрузки.
- Проверка размера и SHA-256 скачанного установщика; установка запускается через обычный мастер Inno Setup.
- Серверный опрос с ограничением до 8 одновременных проверок.
- Журнал инцидентов SQLite.
- Добровольные Telegram-уведомления при полной потере доступности (не менее 60 секунд / минимум 3 отрицательные проверки) и при восстановлении (2 положительные проверки).
- CLI сервера с меню, просмотром инцидентов, настройкой Telegram и ручным обновлением.

## Важные ограничения

- Архив Beta 3 — overlay, а не полный исходный код.
- Полная локализация всех окон и веб-панели ещё не завершена.
- Независимый watchdog для оповещения о падении самого центрального сервера не реализован.
- Реальная сборка Windows/.NET и Inno Setup, запуск приложения, установка поверх Beta 2, проверка обновления и испытания на VPS не выполнены в среде подготовки.
- SHA-256 подтверждает целостность относительно опубликованного значения, но не является цифровой подписью издателя.
- Не устанавливайте эту beta-версию на критическую инфраструктуру без резервной копии и предварительных испытаний.

## EN — Highlights

- Redesigned Windows desktop UI and HV brand mark.
- Manual GitHub Releases update checks, optional beta channel, release notes, and download progress.
- Installer size and SHA-256 validation; installation is handed off to the regular Inno Setup wizard.
- Server polling bounded to 8 concurrent checks.
- Persistent SQLite incident history.
- Opt-in Telegram alerts for total availability loss (at least 60 seconds / at least 3 failed checks) and recovery (2 successful checks).
- Server CLI for status, incident history, Telegram setup, and manual updates.

## Known limitations

- The Beta 3 archive is an overlay update kit, not the complete source tree.
- Full localization of every window and the web dashboard is not complete.
- An independent watchdog for outages of the central monitor is not implemented.
- Native Windows/.NET and Inno Setup builds, application launch, upgrade over Beta 2, updater flow, and VPS testing were not performed in the preparation environment.
- SHA-256 verifies integrity against the published value; it is not a publisher digital signature.
- Do not deploy this beta to critical infrastructure without backups and prior testing.
