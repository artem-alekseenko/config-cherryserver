# Тестовый стенд Lewo

Стенд: https://test.lewo.app. Он использует отдельные контейнеры, сеть,
том PostgreSQL и секреты в `/srv/apps/lewo-isolated-test`. Закрытый образ
`ghcr.io/artem-alekseenko/lewo-isolated-test-stand` закрепляется по digest.

На `cherryserver_01` сертификат `test.lewo.app` уже выпущен. При обычной
выкладке оставьте `lewo_isolated_release_enabled: true`. Этот флаг сохраняет
конфигурацию nginx стенда при работе Certbot, а продление сертификата
использует существующий маршрут `/.well-known/acme-challenge/`.

Перед выпуском запишите digest работающего контейнера. Из корня
`config-cherryserver` задайте `LEWO_ISOLATED_IMAGE_DIGEST` для выбранного
образа (64 строчных шестнадцатеричных символа) и запустите:

```bash
export LEWO_ISOLATED_IMAGE_DIGEST
export LEWO_GHCR_USERNAME=artem-alekseenko
./.venv/bin/ansible-playbook ansible/playbooks/isolated-directories.yml --limit cherryserver_01
./.venv/bin/ansible-playbook ansible/playbooks/isolated-release.yml --limit cherryserver_01
```

Пароль для чтения GHCR хранится в Ansible Vault группы `web`. Временная конфигурация
Docker для авторизации удаляется после загрузки образа. Playbook сохраняет
существующие ключи и данные. Не использовать `docker compose down -v`.

## Первичная настройка хоста без сертификата

Если на хосте ещё нет сертификата `test.lewo.app`, запустите Certbot через
Ansible с `lewo_isolated_release_enabled: false`, чтобы подготовить HTTP-маршрут
для проверки ACME. После выпуска сертификата верните флаг в `true` и запустите
плейбуки стенда.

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
