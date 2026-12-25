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
| Дашборды `server-overview`, `containers-overview`, `external-uptime` | Есть | Работают, файлы копирует Ansible |
| Дашборды `lewo-service`, `server-capacity`, `telemetry-b2`, `backups-mail` | Есть в `grafana-cherryserver` | Нет, нужен Git Sync |
| Алерты сайта, сервера, Lewo и почты | Есть | Работают в прежнем виде |
| Алерты из `grafana-alert-rules-host.yml.j2` и новые алерты Lewo | Есть | Появятся после apply мониторинга |
| Метки `probe` и проба `test.lewo.app` | Есть | Появятся после apply мониторинга |
| Git Sync | Не настроен | Не настроен |

После apply или подключения Git Sync обновите эту таблицу.

## Источники данных

| Название | UID | Что хранит |
|---|---|---|
| Prometheus | `prometheus` | Метрики за 15 дней, не больше 5 ГБ |
| Lewo Loki | `lewo-loki` | Логи приложения Lewo за 60 дней, в Backblaze B2 |
| Lewo Tempo | `lewo-tempo` | Трассировки Lewo за 14 дней, в Backblaze B2 |

Чтение старых логов скачивает файлы из B2, поэтому в Loki выбирайте короткий период.

## Дашборды

Все семь дашбордов лежат в публичном репозитории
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

Пока Git Sync не настроен, первые три дашборда хранятся в двух местах. Сервер
берёт их из `roles/monitoring/files/dashboards` и
`roles/monitoring/templates/dashboards`. Изменения вносите в оба репозитория.

## Алерты

Правила хранятся только в роли `monitoring`. Уведомления приходят в Telegram
и повторяются каждые 4 часа, пока проблема не устранена. В интерфейсе Grafana
правила не меняют.

| Файл в `templates` | Правила |
|---|---|
| `grafana-alert-rules.j2` | `HomepageDown`, `HealthzDown`, `TargetDown`, сертификаты сайтов (21 и 7 дней), корневой диск (80% и 90%) |
| `grafana-alert-rules-host.yml.j2` | `HostDiskDropFast`, `HostMemoryLow`, `HostMemoryCritical`, `HostOomKill`, `HostRebooted`, `ContainerRestartLoop` |
| `grafana-alert-rules-lewo.yml.j2` | Доступность Lewo, ошибки приложения, воркеры, словарь, логи, хранилище B2, бэкапы, `TestStandDown` |
| `grafana-alert-rules-mail.yml.j2` | Бэкап, порты, сертификат и память почты |

Пороги заданы в `roles/monitoring/defaults/main.yml` переменными `monitoring_alert_*`.
Выражения для ошибок Lewo и B2 находятся в `group_vars/web/monitoring.yml`.

Чтобы изменить алерт, исправьте шаблон, откройте PR и после слияния примените
мониторинг, как описано в [manual-apply.md](manual-apply.md). Grafana перезапустится.

## Ограничения

- Мониторинг работает на том же сервере. Если сервер недоступен целиком, алерт не придёт.
- В Loki попадают логи только production-приложения Lewo. Логов Nginx, почты и тестового стенда там нет.
- Метрик PostgreSQL нет: `postgres_exporter` не установлен.
- Время ответа Lewo в гистограммах достоверно только с версии, где границы заданы
  в секундах ([lewo#29](https://github.com/artem-alekseenko/lewo/pull/29)).
  Алертов на время ответа и долю ошибок 5xx пока нет.

## Как подключить Git Sync

Git Sync сам забирает дашборды из ветки `main`. Правила алертов он не переносит.

1. Примените мониторинг, чтобы в Prometheus появились метки `probe`. Без них часть `external-uptime` будет пустой.
2. Проверьте, что контейнер `grafana` открывает `https://api.github.com`: UFW ограничивает трафик контейнеров.
3. Проверьте, нужен ли токен для публичного репозитория. Если нужен, создайте токен GitHub только на чтение и положите его в Vault.
4. Уберите из роли копирование трёх дашбордов и их провайдер `dashboards.yml`. Один UID не может управляться из двух мест.
5. Создайте через API Grafana ресурс `Repository`: ветка `main`, путь `dashboards`, только чтение, без webhook. Webhook не пройдёт через Basic Auth.
6. Проверьте, что открываются все семь дашбордов, и обновите этот документ.

Между шагами 4 и 5 дашбордов в Grafana не будет.
