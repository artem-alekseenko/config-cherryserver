# Тестовый стенд Lewo

Стенд: https://test.lewo.app. Он использует отдельные контейнеры, сеть,
том PostgreSQL и секреты в `/srv/apps/lewo-isolated-test`. Образ закрытый:

```text
ghcr.io/artem-alekseenko/lewo-isolated-test-stand@sha256:7ca68d8cefa22288ca8bbdbe0391df6368692f00ceea8df2c069e38e09122886
```

Для повторного выпуска из корня config-cherryserver:

```bash
LEWO_ISOLATED_IMAGE_DIGEST=7ca68d8cefa22288ca8bbdbe0391df6368692f00ceea8df2c069e38e09122886 \
LEWO_GHCR_USERNAME=artem-alekseenko \
./.venv/bin/ansible-playbook ansible/playbooks/lewo-test-release.yml \
  --limit cherryserver_01 -e lewo_operator_uid=1000 -e lewo_operator_gid=1000
```

Пароль для чтения GHCR хранится в Ansible Vault. Временная конфигурация
Docker для авторизации удаляется после загрузки образа. Playbook сохраняет
существующие ключи и данные. Не использовать `docker compose down -v`.
Подготовка каталогов выполняется отдельно через `lewo-test-directories.yml`;
для первого выпуска сначала необходим сертификат `test.lewo.app`.

## Отложено

- Согласовать и внедрить общий лимит новых TCP-соединений на порт 443,
  учитывая другие сайты и HTTP/3; сейчас отдельного правила нет.
- Автоматизировать копирование Compose, конфигурации коллектора и скрипта
  ролей PostgreSQL из репозитория на новый сервер: сейчас playbook ожидает
  эти файлы в `/srv/apps/lewo-isolated-test/deploy`.
- Добавить воспроизводимое заполнение тестовых документов в новой базе;
  в текущую базу они добавлены отдельно и являются только тестовыми.
- Провести расширенные проверки, резервное копирование и восстановление;
  текущий запуск проверял только готовность и основной пользовательский путь.
- Добавить favicon: запрос `/favicon.ico` сейчас возвращает 404.
