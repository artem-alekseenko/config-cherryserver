# Ручное обновление конфигурации сервера

Команды выполняются на рабочем компьютере из корня этого репозитория.
Удалённые операции Ansible выполняет на `cherryserver_01` через inventory.
Сам репозиторий копировать на VPS не требуется.

## Подготовка

Нужны `uv`, доступ по SSH через alias `ansible-admin_cherryserver`, ключ
пользователя `ansible-admin` и проверенная запись сервера в `known_hosts`.
В `ansible.cfg` уже заданы production inventory, пути ролей/коллекций и become.
Для Vault используется существующий локальный файл пароля:
`~/.config/ansible/config-cherryserver.vault_pass`. Содержимое пароля и
приватных ключей в репозиторий не добавляется.

После получения изменений репозитория установите зависимости из lock-файла:

```bash
uv sync --locked
uv run --locked python scripts/ansible_collections.py
```

Проверьте выбор компонентов в
`ansible/inventory/production/group_vars/web/components.yml` и изменения
настроек в остальных файлах `group_vars/web/`. По умолчанию все компоненты
выбраны; приложение Lewo остаётся выключенным отдельными release-флагами.

## Обновление коллекций Ansible

Обычная установка читает архивы из `ansible/archives/` и сверяет SHA-256 до
запуска Ansible. GitHub Actions и pre-commit используют тот же скрипт. Для
установки коллекций доступ к Galaxy не нужен.

Первые три архива собраны из локальных коллекций во время сбоя Galaxy.
Содержимое сверено с `MANIFEST.json` и `FILES.json` установленных коллекций.
Чтобы заменить их официальными архивами, запустите команду ниже без изменения
версий, когда Galaxy снова доступен.

Для обновления измените версии в `requirements.yml`. Там же закреплена
зависимость `community.general`. Затем выполните:

```bash
uv run --locked python scripts/ansible_collections.py --refresh
uv run --locked ansible-lint --offline
git diff --stat
```

Скрипт скачивает коллекции вместе с зависимостями во временный каталог и
проверяет установку без сети. Только после этого он обновляет архивы и
`SHA256SUMS`, удаляет устаревшие архивы и устанавливает новый комплект.
При ошибке скачивания или проверки прежние архивы остаются на месте.
Включите в один коммит `requirements.yml` и все изменения в
`ansible/archives/`, включая удалённые файлы.

## Проверка и применение

Проверка синтаксиса не подключается к серверу, но может потребовать Vault:

```bash
uv run ansible-playbook ansible/playbooks/site.yml --limit cherryserver_01 --syntax-check
```

Для предварительного просмотра изменений на подготовленном сервере:

```bash
uv run ansible-playbook ansible/playbooks/site.yml --limit cherryserver_01 --check --diff
```

`--check` подключается к VPS, читает его состояние и выполняет read-only
проверки. Это не полностью локальный тест и не гарантия успешного apply:
например, проверка candidate Compose и некоторые операции в check mode
пропускаются. Для установки с нуля нужен существующий bootstrap-путь.

После просмотра diff применяется прежняя команда:

```bash
uv run ansible-playbook ansible/playbooks/site.yml --limit cherryserver_01 --diff
```

**`--diff` без `--check` применяет изменения.** Он не означает предварительный
просмотр. Все перечисленные команды `uv run` также допускают `--locked`
сразу после `uv run`, чтобы запретить обновление lock-файла при запуске.

В конце проверьте `PLAY RECAP`: `failed=0` и `unreachable=0`. Изучите
неожиданные изменения до повторного запуска. Обычный apply управляет
настройками выбранных компонентов; он не отменяет правила релиза приложения.
С текущей политикой платформы неприкреплённый к точной версии пакет Nginx
может обновиться из настроенного nginx.org channel.

## Настройка отдельных компонентов

Для отдельного компонента замените имя плейбука и сохраните тот же
`--limit cherryserver_01 --diff`:

| Плейбук | Назначение |
| --- | --- |
| `ansible/playbooks/platform.yml` | Общая инфраструктура и unattended upgrades |
| `ansible/playbooks/last.yml` | Существующий last.international и его certificate lineage |
| `ansible/playbooks/lewo.yml` | Сертификаты Lewo и приложение с прежними release gates |
| `ansible/playbooks/monitoring.yml` | Мониторинг на подготовленном сервере |

Например, предварительная проверка только мониторинга:

```bash
uv run ansible-playbook ansible/playbooks/monitoring.yml --limit cherryserver_01 --check --diff
```

Переключатели `site_manage_*` действуют только в `site.yml`; отдельные плейбуки
считаются явным выбором соответствующего компонента. `false` в переключателе
пропускает настройку, но не останавливает сервисы и не удаляет данные.
Если платформа или сертификаты пропущены, их необходимые ресурсы должны
уже существовать. Grafana использует общий сертификат last.international.

## Lewo и первоначальная установка

Lewo развёрнут. Для обычного обновления конфигурации сохраняйте
`lewo_deployment_enabled: true` и `lewo_release_approved: false`: `site.yml`
обслуживает сертификаты и мониторинг Lewo, не публикует standalone-сайт
`lewo.app` и не трогает работающий релиз. Не добавляйте approval-флаги к
обычной команде apply.
При включении deployment дополнительно проверяются digest всех образов,
включая клиент backup, scan/SBOM, метрики, секреты и зависимости.
Внешняя Docker-сеть мониторинга должна существовать до подготовки приложения.

Явный релиз и rollback выполняются отдельно по
[production runbook](lewo-production-runbook.md). Выбор Lewo через
`site_manage_lewo: true` не разрешает релиз. Передача обоих release-флагов
в общий или отдельный плейбук тоже включает проверки приложения;
предпочтительная точка входа релиза — `lewo-release.yml`.

`bootstrap_full.yml` предназначен для первоначальной установки с HTTP → ACME
→ TLS, а не для обычного обновления существующего сервера. Его bootstrap-этап
не фильтруется переключателями `site_manage_*`.

Подробности компонентов и порядка установки: [структура Ansible](ansible-structure.md).

## Очистка образов Docker

Роль `docker` ставит таймер `docker-image-cleanup.timer`. По воскресеньям в 05:30
он удаляет образы, которыми 30 дней никто не пользовался. Срок считается с момента,
когда скрипт впервые увидел образ без контейнера, а не с даты сборки.

Скрипт не удаляет:

- образы, у которых есть контейнер, даже остановленный;
- текущий и предыдущий релизы Lewo из `/srv/apps/lewo/release`;
- образы из `docker_image_cleanup_keep_repositories`, в том числе клиент бэкапа Lewo.

Если файлы релизов Lewo не читаются, скрипт останавливается и ничего не удаляет.
Не запускайте `docker image prune -a`: он удалит образ для отката и клиент бэкапа.

Установить только очистку, без обновления пакетов Docker:

```bash
uv run --locked ansible-playbook ansible/playbooks/platform.yml --limit cherryserver_01 --tags docker_image_cleanup --diff
```

Посмотреть последний запуск на сервере:

```bash
sudo journalctl -u docker-image-cleanup.service -n 50
```

## Алерты и дашборды

Состав, пороги и порядок изменения описаны в [grafana.md](grafana.md).
