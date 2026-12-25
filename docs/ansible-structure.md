# Структура Ansible

Команды ручного обновления сервера, включая прежний `site.yml --limit
cherryserver_01 --diff`: [ручное применение](manual-apply.md).

## Переменные production

Настройки группы `web` находятся в `ansible/inventory/production/group_vars/web/`:

| Файл | Содержимое |
| --- | --- |
| `components.yml` | Выбор компонентов для общего `site.yml` |
| `platform.yml` | Общие пакеты, пользователи, SSH, Docker |
| `firewall.yml` | Политики и полный список правил UFW |
| `nginx.yml` | Источник пакета Nginx, канал и версия |
| `last.yml` | Прокси last.international и существующие каталоги приложения |
| `certificates.yml` | Общие настройки ACME и все существующие certificate lineages |
| `monitoring.yml` | Мониторинг, образы контейнеров и проверенные выражения Lewo |
| `mail.yml` | Почта `lewo.app`: ящики, образ Stalwart и bucket бэкапов |
| `lewo.yml` | Приложение Lewo, образы, ограничения и резервное копирование |

Ansible автоматически загружает все эти файлы для хостов группы `web`.
Файлы разделяют настройки по назначению, но не создают отдельные области
видимости переменных. Имена и значения переменных сохранены; `main.yml`
и `versions.yml` заменены перечисленными файлами. Секреты остаются в host Vault.

Сертификаты пока управляются централизованно. Lineage `last.international`
по-прежнему содержит `last.international`, `www.last.international` и
`grafana.last.international`. Lineages `lewo.app` и `test.lewo.app` отдельные.

## Выбор компонентов в site.yml

В `inventory/production/group_vars/web/components.yml` находятся переключатели:

```yaml
site_manage_platform: true
site_manage_last: true
site_manage_lewo: true
site_manage_certificates: true
site_manage_monitoring: true
site_manage_mail: true
```

Все значения по умолчанию — `true`, что сохраняет прежний состав настройки.
`site_manage_lewo: true` выбирает компонент Lewo с его сертификатами и
проверками, но не выпускает приложение: в `lewo.yml` inventory
`lewo_deployment_enabled: true` и `lewo_release_approved: false`, поэтому
работающий релиз остаётся без изменений.

| Переключатель | Что настраивает через `site.yml` |
| --- | --- |
| `site_manage_platform` | Общую инфраструктуру и unattended upgrades |
| `site_manage_last` | Существующие каталоги last.international и его vhost |
| `site_manage_lewo` | Существующую роль приложения Lewo с прежними release gates; также выбирает два сертификата Lewo |
| `site_manage_certificates` | Certbot для сертификатов выбранных владельцев |
| `site_manage_monitoring` | Мониторинг, его Grafana vhost и настройки экспортёров |
| `site_manage_mail` | Почтовый сервер, его vhost и собственный сертификат `mail.lewo.app` ([план](mail-stalwart.md)) |

`false` означает пропуск настройки в этом запуске. Он не останавливает сервисы,
не удаляет конфиги, сертификаты, контейнеры или данные и не закрывает ранее
созданные firewall rules. Выбранная платформа по-прежнему управляет полным
списком UFW rules и глобальной конфигурацией Nginx. Если last.international
не выбран, его `app_directories` пропускаются; общий Nginx при выбранной
платформе всё равно запускается и применяет обработчики.

Сертификаты выбираются отдельно от исходного реестра:

- last.international или включённый мониторинг выбирает прежний lineage
  `last.international` целиком, включая Grafana в SAN;
- Lewo выбирает прежние независимые `lewo.app` и `test.lewo.app`;
- если владельцев нет, Certbot не запускается, даже при
  `site_manage_certificates: true`: fallback на `certbot_domains` не используется.

Поля и SAN выбранных сертификатов сохраняются. Поэтому при выключенном last
и включённом мониторинге общий сертификат всё ещё включает last и www:
состав существующего lineage не сокращается. Исходный `certbot_certificates`
остаётся полным и доступен отдельным плейбукам.

Для настройки только Lewo на подготовленном сервере можно оставить:

```yaml
site_manage_platform: false
site_manage_last: false
site_manage_lewo: true
site_manage_certificates: true
site_manage_monitoring: false
```

Затем используется обычный `ansible/playbooks/site.yml`. Для отдельного хоста
эти плоские переменные можно переопределить в его `host_vars`.
Проверяются YAML boolean `true`/`false`; для CLI также допустимы строки
`true`/`false`. Опечатка останавливает play до настройки компонентов.

Отключение платформы предполагает уже подготовленные Docker, Nginx, пользователей
и firewall. При отключённом Certbot требуемые сертификаты должны уже существовать.
Для разрешённого deployment Lewo сохраняется зависимость от готовой внешней
сети мониторинга; отключённый выбор мониторинга не создаёт её автоматически.
Выбранный мониторинг продолжает наблюдать настроенные targets, включая уже
работающие сайты, даже если их настройка пропущена.

Новые переключатели применяются только к `site.yml`. Отдельные плейбуки
`platform.yml`, `last.yml`, `lewo.yml`, `monitoring.yml`, release/rollback и
bootstrap сохраняют собственные точки входа. В `bootstrap_full.yml`
переключатели действуют только на этап `site.yml`; bootstrap выполняется как
прежде. Существующие `certbot_enabled`, `monitoring_enabled` и все ограничения
релиза Lewo также продолжают действовать.

## Роли и точки входа

`nginx` устанавливает пакет, настраивает глобальную конфигурацию, проверяет
поддержку HTTP/3 и создаёт общий WebSocket map. Роль предоставляет обработчики
проверки и перезагрузки Nginx.

`last_site` импортирует `nginx`, затем публикует и включает конфигурацию
last.international, управляет default site, запускает Nginx и применяет
обработчики. Шаблон сайта и его defaults перенесены в `last_site`.
Имена `nginx_*` сохранены для совместимости с inventory и bootstrap overrides.

В общей установке `site.yml` и `bootstrap.yml` сначала подготавливают Nginx
вместе с платформой, затем используют `last_site/tasks/vhost.yml` без повторной
установки пакета. Отдельный `last.yml` по-прежнему использует полную роль
`last_site`. Последовательность операций, пути файлов и конфигурация сохранены.
`bootstrap_full.yml`, release/rollback Lewo и production apply/drift workflows
сохраняют прежние точки входа.

## Платформа и мониторинг

```bash
uv run --locked ansible-playbook ansible/playbooks/platform.yml
uv run --locked ansible-playbook ansible/playbooks/monitoring.yml
```

`platform.yml` управляет общей инфраструктурой: пользователями, пакетами,
Docker, существующими `app_directories`, firewall, SSH, глобальной
конфигурацией и службой Nginx, unattended upgrades. Он не создаёт виртуальные
хосты сайтов, не выпускает сертификаты и не устанавливает мониторинг.
Существующие каталоги `/srv/apps` и `/srv/apps/space` остаются на прежних путях
и с прежними владельцами; их параметры по-прежнему хранятся в `last.yml` inventory.

Чтобы сохранить исходный порядок полной установки, общие операции вынесены
в статически импортируемые списки задач:

| Список задач | Назначение |
| --- | --- |
| `playbooks/tasks/platform-prepare.yml` | users → common → Docker → app_dirs → UFW → SSH → Nginx |
| `playbooks/tasks/monitoring.yml` | Полная существующая роль мониторинга |
| `playbooks/tasks/platform-finalize.yml` | Unattended upgrades |

`platform.yml` применяет подготовку, запускает Nginx, применяет обработчики и
завершает настройку unattended upgrades. В полной установке `site.yml`
подключает те же списки в прежней последовательности:

```text
platform-prepare → last vhost → все сертификаты → приложение Lewo
                → monitoring → platform-finalize
```

`bootstrap.yml` сохраняет HTTP-only overrides и порядок
`platform-prepare → last HTTP vhost → все сертификаты → platform-finalize`.
`bootstrap_full.yml` по-прежнему запускает bootstrap, затем полную настройку.
Общие списки задач выполняются в том же play, поэтому сохраняются контекст
переменных и явный flush обработчиков после настройки vhost.

`monitoring.yml` запускает только мониторинг на подготовленном сервере.
Он загружает defaults и обработчики Nginx через пустую точку входа
`nginx/tasks/context.yml`; это не устанавливает пакеты и не меняет Nginx.
Так сохраняется корректная группа htpasswd (`nginx` для nginx.org,
`www-data` для Ubuntu), в том числе при отдельном запуске мониторинга.
Настройки Grafana, Prometheus, экспортёров, алертов и сетей не изменены.
Роль мониторинга по-прежнему управляет своим Grafana vhost и stub_status Nginx.

Главная страница проверяется модулем `http_homepage`: он следует редиректам
(например, `/` → `/login`) и требует конечный ответ `200`. `/healthz` использует
строгий `http_2xx` без редиректов. Проверки Lewo `/live` и `/ready` также
остаются строгими и проверяют тело ответа. Для совместимости с панелями и
алертами главная и healthcheck сохраняют `job="blackbox_http_2xx"` и прежние
`instance`; модуль главной переопределяется внутренней меткой `__param_module`.
При изменении `blackbox.yml` перезапускается blackbox exporter, при изменении
scrape-конфигурации — Prometheus. В check mode эти перезапуски пропускаются.

Для мониторинга уже должны быть готовы Docker, Nginx и общий сертификат
last.international с SAN `grafana.last.international`, выдаваемый существующим
bootstrap/site/last-путём. Сам `monitoring.yml` сертификаты не выпускает.
Для разрешённого релиза Lewo также должна заранее существовать внешняя сеть
мониторинга: на новом сервере сначала выполняется bootstrap/full-настройка
с выключенным приложением или отдельно настраивается мониторинг.
Порядок приложения и мониторинга в `site.yml` и `lewo-release.yml` сохранён.

## Сайты

`lewo_site` объединяет выбор сертификатов `lewo.app` и `test.lewo.app`, вызов
существующей роли `certbot` для этих двух lineages и существующую роль
`lewo_app`. Сертификат last.international не входит в этот вызов Certbot.
Сами определения сертификатов и правила публикации в `certbot` сохранены.

`site.yml` и `lewo-release.yml` используют точку входа
`lewo_site/tasks/application.yml`, которая импортирует `lewo_app`. В общем
`site.yml` сертификаты уже обработаны предыдущей ролью; отдельный release
по-прежнему не переиздаёт сертификаты. Порядок операций в обоих плейбуках
сохранён. `lewo-rollback.yml` не изменён.

При выбранном и включённом deployment `site.yml` проверяет approval ещё до
изменений платформы и сертификатов. Полная роль `lewo_site` делает ту же
проверку перед Certbot. Проверки digest, scan/SBOM, метрик и секретов остаются
в `lewo_app`; digest обязателен также для MinIO-клиента резервного копирования.
До записи файлов приложения проверяются Compose, существующая внешняя сеть
мониторинга и текущая конфигурация Nginx. Эти read-only проверки выполняются
также в check mode.

Новый плейбук для управления существующим last.international:

```bash
uv run --locked ansible-playbook ansible/playbooks/last.yml
```

Он использует существующую группу `web` и выполняет:

1. Проверку наличия certificate lineage сайта.
2. Настройку прежних каталогов `/srv/apps` и `/srv/apps/space`.
3. Роль `last_site`.
4. Certbot только для lineage last.international, включая Grafana в его SAN.

Плейбук также управляет общими настройками Nginx, как прежде делала роль
`nginx`, и использует прежнюю политику установки пакета. Он не запускает роли
Lewo или мониторинга и не выпускает их отдельные сертификаты.

Это точка входа для уже подготовленного сервера с пользователями, установленными
зависимостями и существующими TLS-файлами. Она не заменяет установку с нуля:
как и прежде, для неё предназначен `bootstrap_full.yml`. В этом репозитории
по-прежнему нет установки самого приложения last.international: его существующий
upstream — `127.0.0.1:4000`.

`lewo_deployment_enabled`, release/rollback approval и все ограничения Lewo
сохранены. Почта настраивается отдельной
ролью `mail`; на время восстановления её отключает `site_manage_mail: false`.

Отдельный плейбук Lewo для подготовленного сервера:

```bash
uv run --locked ansible-playbook ansible/playbooks/lewo.yml
```

Он использует группу `web` и роль `lewo_site`. При committed-настройках
`lewo_deployment_enabled: true` и `lewo_release_approved: false` он обслуживает
два certificate lineages Lewo и мониторинг, а работающее приложение, его
каталоги, секреты, контейнеры и proxy-конфиг `lewo.app` не меняет.
Для `test.lewo.app` остаются отдельный сертификат и standalone-сайт.

С `-e lewo_release_approved=true` роль `lewo_app` выпускает закреплённый релиз
и требует неизменяемые образы, проверенные метрики, секреты и остальные
release inputs.
После приложения плейбук применяет общий список задач мониторинга для подключения Lewo. Для этого
режима уже должны существовать Docker, Nginx и внешняя сеть мониторинга;
плейбук не устанавливает общую инфраструктуру с нуля. Предпочтительной точкой
входа для явного релиза остаётся `lewo-release.yml` с прежними pre_tasks.
При включённом приложении Certbot по-прежнему не заменяет его proxy-конфиг
standalone-заглушкой; `test.lewo.app` остаётся независимым standalone-сайтом.

## Локальные проверки

CI проверяет синтаксис всех плейбуков, отключённый режим Lewo, рендеринг
шаблонов и валидность Compose с тестовыми секретами. Тесты явно загружают
новые файлы переменных; проверки committed release state читают `lewo.yml`.
Тест `ansible/tests/lewo-site.yml` проверяет выбор сертификатов и отказы при
неполном наборе lineages, отсутствии approval и placeholder-образах. Он
не выпускает сертификаты и не запускает приложение.
`ansible/tests/monitoring-context.yml` проверяет defaults и рендеринг Grafana
с отключённой ролью мониторинга. `test_playbook_composition.py` использует
только локальный `--list-tasks`, чтобы проверить порядок установки и отсутствие
задач сайтов/сертификатов в платформе и переустановки Nginx в мониторинге.
`test_site_components.py` проверяет реальные условия выбора в `site.yml` с
локальными ролями-заглушками, состав сертификатов и исходный порядок при всех
включённых компонентах. Дополнительно настоящий `site.yml` проверяется на
localhost со всеми выключенными компонентами и с запрещённым релизом Lewo.

Запуск `--check` с production inventory всё равно подключается к серверу.
Для локальных проверок следует использовать `ansible/tests/inventory.yml`.
