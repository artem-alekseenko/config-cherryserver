# Grafana: дашборды и алерты

Состояние на 25 декабря 2026 года.

Grafana доступна на `https://grafana.last.international`. Сначала Nginx спрашивает
общий пароль (Basic Auth), затем нужен вход в саму Grafana. Регистрация и анонимный
доступ выключены.

Grafana, Prometheus и экспортёры настраивает роль `ansible/roles/monitoring`.
Loki, Tempo, Alloy и OpenTelemetry Collector входят в стек Lewo, их настраивает
роль `lewo_app`. Версии образов указаны в `group_vars/web/monitoring.yml` и
`group_vars/web/lewo.yml`.

## Что уже работает, а что нет

| Часть | В репозитории | На сервере |
|---|---|---|
| Семь дашбордов | Есть в `grafana-cherryserver` | Работают |
| Алерты сайта, сервера, Lewo и почты | Есть | Работают |
| Метки `probe` и проба `test.lewo.app` | Есть | Работают |
| Git Sync | Настроен в роли `monitoring` | Работает |
| Дашборд, метрики и алерт Fail2ban | Есть | Нужны слияние и apply |

## Источники данных

| Название | UID | Что хранит |
|---|---|---|
| Prometheus | `prometheus` | Метрики за 15 дней, не больше 5 ГБ |
| Lewo Loki | `lewo-loki` | Логи приложения Lewo за 60 дней, в Backblaze B2 |
| Lewo Tempo | `lewo-tempo` | Трассировки Lewo за 14 дней, в Backblaze B2 |

Чтение старых логов скачивает файлы из B2, поэтому в Loki выбирайте короткий период.

## Дашборды

Все восемь дашбордов лежат в публичном репозитории
[grafana-cherryserver](https://github.com/artem-alekseenko/grafana-cherryserver)
в формате Git Sync. Токены и адреса сайтов туда не добавляйте.

| UID | Что показывает |
|---|---|
| `server-overview` | Процессор, память, диск, сеть |
| `containers-overview` | Ресурсы и перезапуски контейнеров |
| `external-uptime` | Доступность `last.international` и срок сертификата |
| `lewo-service` | Пробы Lewo, запросы, словарь, воркеры, предупреждения в логах |
| `server-capacity` | Изменение свободного места, минимум памяти, ожидание ресурсов |
| `telemetry-b2` | Loki, Tempo, запросы и ошибки B2 |
| `backups-mail` | Возраст бэкапов, порты почты, сроки сертификатов |
| `fail2ban` | Блокировки и неудачные входы по SSH |

Чтобы изменить дашборд, исправьте JSON и отправьте его в `main`. Grafana заберёт
изменения в течение 5 минут, apply не нужен. В интерфейсе дашборды лежат в папке
`grafana-cherryserver` и доступны только для чтения.

## Алерты

Правила хранятся только в роли `monitoring`. Уведомления приходят в Telegram
и повторяются каждые 4 часа, пока проблема не устранена. В интерфейсе Grafana
правила не меняют.

| Файл в `templates` | Правила |
|---|---|
| `grafana-alert-rules.j2` | `HomepageDown`, `HealthzDown`, `TargetDown`, сертификаты сайтов (21 и 7 дней), корневой диск (80% и 90%) |
| `grafana-alert-rules-host.yml.j2` | `HostDiskDropFast`, `HostMemoryLow`, `HostMemoryCritical`, `HostOomKill`, `HostRebooted`, `ContainerRestartLoop`, `Fail2banDown` |
| `grafana-alert-rules-lewo.yml.j2` | Доступность Lewo, ошибки приложения, воркеры, словарь, логи, хранилище B2, бэкапы, `TestStandDown` |
| `grafana-alert-rules-mail.yml.j2` | Бэкап, порты, сертификат и память почты |

Пороги заданы в `roles/monitoring/defaults/main.yml` переменными `monitoring_alert_*`.
Выражения для ошибок Lewo и B2 находятся в `group_vars/web/monitoring.yml`.

Чтобы изменить алерт, исправьте шаблон, откройте PR и после слияния примените
мониторинг, как описано в [manual-apply.md](manual-apply.md). Grafana перезапустится.

## Fail2ban

Роль `ssh_hardening` раз в минуту запускает таймер `fail2ban-metrics`. Он записывает
счётчики всех jail в файл, который читает `node_exporter`. Сейчас есть только jail `sshd`.

- IP-адресов в метриках нет. Список на сервере: `sudo fail2ban-client status sshd`.
- После перезапуска Fail2ban счётчики начинаются заново, а действующие блокировки
  восстанавливаются. На графике новых блокировок это выглядит как всплеск.

## Ограничения

- Мониторинг работает на том же сервере. Если сервер недоступен целиком, алерт не придёт.
- В Loki попадают логи только production-приложения Lewo. Логов Nginx, почты и тестового стенда там нет.
- Метрик PostgreSQL нет: `postgres_exporter` не установлен.
- Время ответа Lewo достоверно с 25 декабря 2026 года, 16:00 UTC: тогда вышла версия
  с границами гистограмм в секундах ([lewo#29](https://github.com/artem-alekseenko/lewo/pull/29)).
  Более ранние p95 не используйте.
- Алертов на время ответа и долю ошибок 5xx пока нет.
- Холостые опросы воркеров Lewo в логи больше не пишутся. Без запросов пользователей
  остаётся около 8 строк в минуту от проверок доступности.

## Git Sync

Git Sync забирает только дашборды. Правила алертов он не переносит.

Подключение создаёт роль `monitoring` через API Grafana (`tasks/git-sync.yml`),
настройки лежат в `monitoring_grafana_git_sync_spec`. Репозиторий публичный,
поэтому токен GitHub не нужен. Webhook не используется: он не пройдёт через Basic Auth.

Для API нужен действующий пароль администратора Grafana. Значение
`vault_monitoring_grafana_admin_password` Grafana читает только при первом запуске.
Если пароль меняли в интерфейсе, обновите его и в Vault. Роль проверяет вход до
любых изменений, в том числе с `--check`.

При первом apply роль удаляет три старых дашборда, перезапускает Grafana и ждёт
синхронизации. В это время дашбордов в Grafana нет.

Если дашборды не обновляются, откройте в Grafana **Administration → Provisioning**:
там видны состояние и ошибки последней синхронизации.
