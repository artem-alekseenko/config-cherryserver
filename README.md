# config-cherryserver

Ansible-конфигурация Cherryserver: общая платформа, last.international,
сертификаты Lewo и мониторинг. Развёртывание приложения Lewo по умолчанию закрыто.

Для ручного обновления существующего сервера из корня репозитория используется
прежняя команда:

```bash
uv run ansible-playbook ansible/playbooks/site.yml --limit cherryserver_01 --diff
```

Она **применяет изменения**. Для предварительной проверки добавьте `--check`;
эта проверка тоже подключается к серверу.

- [Подготовка, проверка и ручное применение конфигурации](docs/manual-apply.md)
- [Структура, переключатели компонентов и зависимости](docs/ansible-structure.md)
- [Отдельный релиз и rollback Lewo](docs/lewo-production-runbook.md)
- [Почта на Stalwart: план, запуск и восстановление](docs/mail-stalwart.md)
- [План Git Sync для панелей Grafana](docs/grafana-git-sync.md)
- [Прежний план выкладки панелей через Ansible](docs/grafana-content.md)

Выбор компонентов для `site.yml` находится в
`ansible/inventory/production/group_vars/web/components.yml`.
