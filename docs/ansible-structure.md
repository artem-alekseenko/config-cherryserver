# Структура Ansible

## Переменные production

Настройки группы `web` находятся в `ansible/inventory/production/group_vars/web/`:

| Файл | Содержимое |
| --- | --- |
| `platform.yml` | Общие пакеты, пользователи, SSH, Docker |
| `firewall.yml` | Политики и полный список правил UFW |
| `nginx.yml` | Источник пакета Nginx, канал и версия |
| `last.yml` | Прокси last.international и существующие каталоги приложения |
| `certificates.yml` | Общие настройки ACME и все существующие certificate lineages |
| `monitoring.yml` | Мониторинг, образы контейнеров и проверенные выражения Lewo |
| `lewo.yml` | Приложение Lewo, образы, ограничения и резервное копирование |

Ansible автоматически загружает все эти файлы для хостов группы `web`.
Файлы разделяют настройки по назначению, но не создают отдельные области
видимости переменных. Имена и значения переменных сохранены; `main.yml`
и `versions.yml` заменены перечисленными файлами. Секреты остаются в host Vault.

Сертификаты пока управляются централизованно. Lineage `last.international`
по-прежнему содержит `last.international`, `www.last.international` и
`grafana.last.international`. Lineages `lewo.app` и `test.lewo.app` отдельные.

## Роли и точки входа

`nginx` устанавливает пакет, настраивает глобальную конфигурацию, проверяет
поддержку HTTP/3 и создаёт общий WebSocket map. Роль предоставляет обработчики
проверки и перезагрузки Nginx.

`last_site` импортирует `nginx`, затем публикует и включает конфигурацию
last.international, управляет default site, запускает Nginx и применяет
обработчики. Шаблон сайта и его defaults перенесены в `last_site`.
Имена `nginx_*` сохранены для совместимости с inventory и bootstrap overrides.

`site.yml` и `bootstrap.yml` вызывают `last_site` вместо прежней роли `nginx`.
Последовательность операций, пути файлов и конфигурация сайта сохранены.
`bootstrap_full.yml`, release/rollback Lewo и production apply/drift workflows
сохраняют прежние точки входа.

`lewo_site` объединяет выбор сертификатов `lewo.app` и `test.lewo.app`, вызов
существующей роли `certbot` для этих двух lineages и существующую роль
`lewo_app`. Сертификат last.international не входит в этот вызов Certbot.
Сами определения сертификатов и правила публикации в `certbot` сохранены.

`site.yml` и `lewo-release.yml` используют точку входа
`lewo_site/tasks/application.yml`, которая импортирует `lewo_app`. В общем
`site.yml` сертификаты уже обработаны предыдущей ролью; отдельный release
по-прежнему не переиздаёт сертификаты. Порядок операций в обоих плейбуках
сохранён. `lewo-rollback.yml` не изменён.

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
сохранены. Почтовый сервер и новые переключатели компонентов не добавлены.

Отдельный плейбук Lewo для подготовленного сервера:

```bash
uv run --locked ansible-playbook ansible/playbooks/lewo.yml
```

Он использует группу `web` и роль `lewo_site`. При committed-настройках
`lewo_deployment_enabled: false` и `lewo_release_approved: false` он обслуживает
только два certificate lineages Lewo и их standalone Nginx-сайты. Приложение,
его каталоги, секреты, контейнеры, backups и мониторинг не развёртываются.
Для `lewo.app` сохраняется ответ `503`, для `www.lewo.app` — редирект на apex,
для `test.lewo.app` — отдельный сертификат и standalone-сайт.

Если deployment включён, роль `lewo_app` требует прежнее release approval,
неизменяемые образы, проверенные метрики, секреты и остальные release inputs.
После приложения плейбук применяет мониторинг для подключения Lewo. Для этого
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

Запуск `--check` с production inventory всё равно подключается к серверу.
Для локальных проверок следует использовать `ansible/tests/inventory.yml`.
