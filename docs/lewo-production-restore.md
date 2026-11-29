# Восстановление прод-базы Lewo из бэкапа

Документ описывает восстановление базы `lewo` на `lewo.app` из ежедневного зашифрованного бэкапа в B2 (`lewo-prod-backups`). Как бэкапы создаются и проверяются, описано в [lewo-backup-restore.md](lewo-backup-restore.md). Restore drill только проверяет восстановимость и не является разрешением на восстановление прода; восстановление выполняется по решению владельца.

Всё, что записано в базу после выбранного бэкапа, будет потеряно. Бэкап снимается раз в сутки около 02:17 UTC и перед каждым релизом. Перед заменой база сохраняется в отдельный файл, поэтому до удаления рабочего каталога шаг можно отменить.

Процедура отрепетирована 2026-11-29 на копии кластера с ролями прода: восстановленная база совпала с продом по владельцам, правам, функциям и количеству строк. Бэкап `20261129T150026Z.dump.gpg` снят до перехода на дампы с владельцами. Не используйте его: объекты `account_policy` получат владельца `lewo_migrate` вместо `lewo_account_policy_migration`.

## Сценарий А: сервер работает, данные повреждены или удалены

Все команды выполняются на сервере в одной сессии root (`ssh ansible-admin_cherryserver`, затем `sudo -i`). Запускайте блоки по очереди и проверяйте вывод каждого.

### 1. Подготовить переменные

Не включайте `set -e` в интерактивной сессии: первая же ошибка закроет её вместе с переменными. Проверки ниже печатают результат, читайте его перед следующим блоком.

```bash
umask 077
lewo_root=/srv/apps/lewo
set -a; . "$lewo_root/secrets/runtime.env"; set +a
lewo_compose=(docker compose --env-file "$lewo_root/secrets/runtime.env" --file "$lewo_root/compose.yml")
lewo_pg=("${lewo_compose[@]}" exec -T postgres)
lewo_site=/etc/nginx/sites-available/lewo.app.conf
lewo_work="$(mktemp -d /root/lewo-restore.XXXXXX)"
echo "$lewo_work"

lewo_mc() {
  docker run --rm --network host -v "$lewo_work:/restore" "$LEWO_MINIO_CLIENT_IMAGE" sh -eu -c '
    case "$1" in http://*|https://*) url="$1" ;; *) url="https://$1" ;; esac
    mc alias set lewo "$url" "$2" "$3" >/dev/null
    shift 3; eval "$1"' \
    sh "$LEWO_S3_ENDPOINT" "$LEWO_BACKUP_S3_ACCESS_KEY" "$LEWO_BACKUP_S3_SECRET_KEY" "$1"
}
```

Запишите путь рабочего каталога: в нём будут сохранённый nginx-сайт и база до восстановления.

### 2. Выбрать, скачать и проверить бэкап

```bash
lewo_mc "mc find lewo/$LEWO_S3_BACKUP_BUCKET --name '*.dump.gpg' --json | jq -r .key | sed 's|^lewo/$LEWO_S3_BACKUP_BUCKET/||' | sort"
```

Имя файла — время снятия в UTC. Выберите нужный бэкап, обычно последний до момента повреждения:

```bash
lewo_backup='20261129T164646Z.dump.gpg'
lewo_mc "mc cp lewo/$LEWO_S3_BACKUP_BUCKET/$lewo_backup /restore/backup.gpg >/dev/null && mc cp lewo/$LEWO_S3_BACKUP_BUCKET/$lewo_backup.sha256 /restore/backup.gpg.sha256 >/dev/null"
if test "$(cut -d' ' -f1 "$lewo_work/backup.gpg.sha256")" = "$(sha256sum "$lewo_work/backup.gpg" | cut -d' ' -f1)"; then
  echo 'checksum ok'
  gpg --batch --quiet --decrypt --passphrase-file "$LEWO_BACKUP_ENCRYPTION_KEY_FILE" \
    --output "$lewo_work/restore.dump" "$lewo_work/backup.gpg" && echo 'decrypted'
else
  echo 'CHECKSUM MISMATCH: stop'
fi
docker run --rm -i "$LEWO_POSTGRES_IMAGE" pg_restore --list < "$lewo_work/restore.dump" | grep -m1 'dbname: lewo'
```

Контрольная сумма проверяется до расшифровки. Должны появиться `checksum ok`, `decrypted` и строка `dbname: lewo` из заголовка дампа. Если чего-то нет, остановитесь: прод ещё не тронут.

### 3. Закрыть запись

```bash
cp -p "$lewo_site" "$lewo_work/lewo.app.conf.live"
cp "$lewo_site.maintenance" "$lewo_site"
nginx -t && systemctl reload nginx
systemctl stop lewo-backup.timer lewo-restore-drill.timer
"${lewo_compose[@]}" stop app
curl -s -o /dev/null -w '%{http_code}\n' https://lewo.app/
```

`lewo.app` отвечает страницей обслуживания, приложение остановлено, таймеры бэкапа и drill не запустятся посреди восстановления. Если сейчас идёт `lewo-backup.service`, дождитесь его завершения (`systemctl is-active lewo-backup.service`).

### 4. Сохранить текущую базу и заменить её бэкапом

```bash
"${lewo_pg[@]}" pg_dump --format=custom -U lewo_migrate lewo </dev/null > "$lewo_work/before-restore.dump"
ls -l "$lewo_work/before-restore.dump"
```

Файл должен быть непустым. Затем замените базу:

```bash
"${lewo_pg[@]}" psql -X -v ON_ERROR_STOP=1 -U lewo_migrate -d postgres \
  -c 'DROP DATABASE lewo WITH (FORCE)' -c 'CREATE DATABASE lewo OWNER lewo_migrate' </dev/null
"${lewo_pg[@]}" pg_restore --exit-on-error -U lewo_migrate -d lewo < "$lewo_work/restore.dump"
```

`before-restore.dump` — состояние базы до замены. Если `pg_dump` на повреждённой базе падает, решите, можно ли продолжать без этой копии. Роли кластера и их пароли не меняются: в бэкапе только база `lewo` с владельцами объектов и правами.

### 5. Запустить приложение штатной последовательностью

```bash
systemctl restart lewo.service
for lewo_job in migrate login-roles catalogue-import release-state; do
  printf '%s %s\n' "$lewo_job" "$(docker inspect -f '{{.State.ExitCode}}' "lewo-production-$lewo_job-1")"
done
for _ in $(seq 1 30); do curl -sf -o /dev/null http://127.0.0.1:18081/ready && break; sleep 2; done
curl -s http://127.0.0.1:18081/live; echo
curl -s http://127.0.0.1:18081/ready; echo
```

`lewo.service` поднимает PostgreSQL, применяет миграции текущего образа, заново выдаёт LOGIN-роли и право `CONNECT`, импортирует каталог, проверяет состояние релиза и только потом запускает приложение. У всех четырёх заданий должен быть код `0`, `/live` и `/ready` — `{"status":"live"}` и `{"status":"ready"}`. Если бэкап снят более старым релизом, `migrate` доведёт схему до текущего образа. Если бэкап снят более новым релизом, чем запущенный образ, сначала верните тот образ через `lewo-rollback.yml` или релиз.

Проверьте данные, ради которых выполнялось восстановление, например количество пользователей:

```bash
"${lewo_pg[@]}" psql -X -At -U lewo_migrate -d lewo -c 'select count(*) from identity_access.product_users' </dev/null
```

### 6. Открыть запись и вернуть бэкапы

```bash
cp -p "$lewo_work/lewo.app.conf.live" "$lewo_site"
nginx -t && systemctl reload nginx
curl -s -o /dev/null -w '%{http_code}\n' https://lewo.app/ready
systemctl start lewo-backup.timer lewo-restore-drill.timer
systemctl start lewo-backup.service
cat /var/lib/node_exporter/textfile_collector/lewo_backup.prom
```

Новый бэкап фиксирует восстановленное состояние. Рабочий каталог содержит расшифрованные дампы с данными пользователей. Удалите его, когда восстановление принято: `rm -rf "$lewo_work"`.

### Отмена до открытия записи

Если после шага 4 результат не устраивает, верните сохранённое состояние тем же способом:

```bash
"${lewo_pg[@]}" psql -X -v ON_ERROR_STOP=1 -U lewo_migrate -d postgres \
  -c 'DROP DATABASE lewo WITH (FORCE)' -c 'CREATE DATABASE lewo OWNER lewo_migrate' </dev/null
"${lewo_pg[@]}" pg_restore --exit-on-error -U lewo_migrate -d lewo < "$lewo_work/before-restore.dump"
```

Затем выполните шаги 5 и 6.

## Сценарий Б: сервер потерян

Нужны доступ к этому репозиторию, пароль Ansible Vault (`~/.config/ansible/config-cherryserver.vault_pass`) и доступ к B2. Без пароля Vault ключ шифрования бэкапов не восстановить.

1. Подготовьте новый сервер по [manual-apply.md](manual-apply.md): платформа, nginx, мониторинг и сертификаты через `site.yml`. Перенаправьте DNS `lewo.app`, `www.lewo.app` и `test.lewo.app` на новый адрес до выпуска сертификатов.
2. Создайте пустой том базы: `docker volume create lewo-production-postgres-data-pg19`.
3. Выпустите закреплённый в инвентаре релиз: `lewo-release.yml --check`, затем apply с `--limit cherryserver_01 -e lewo_release_approved=true`. Он создаст пустую базу с миграциями, роли, секреты из Vault, таймеры бэкапа и nginx-сайт.
4. Выполните сценарий А с шага 1. Пустую базу на шаге 4 можно не сохранять.

Тестовый стенд `test.lewo.app` не бэкапится; на новом сервере он разворачивается заново с пустой базой.
