# Отчёт о реализации приёмника Lewo v2

Архивный отчёт о первоначальном внедрении v2 и проверке переходного режима.
[Действующая инструкция выпуска](lewo-production-runbook.md)

Изменения подготовлены в ветке `lewo-prebuilt-candidate` от актуального `origin/main` (`410f252`) с двумя локальными коммитами, содержащими задание. Контракт, четыре общие фикстуры и парсер серверного результата взяты из Lewo `013-prebuilt-production-release` на ревизии `a6473a5453fe77439e2e929b9183011eed66911a`. Изменения остаются в рабочем дереве для ревью. Выкладка и переключение GitHub на v2 относятся к отдельному rollout. [Контракт Lewo](https://github.com/artem-alekseenko/lewo/tree/a6473a5453fe77439e2e929b9183011eed66911a/specs/013-prebuilt-production-release)

## Реализация

- Workflow принимает старый dispatch с двумя строками и v2 с `protocol_version="2"` и обязательным `source_attempt`. V2 проверяет GitHub run, jobs, шаг загрузки, архив, SBOM, дерево, политику и текущие build inputs. Перед изменением активного env повторяются проверки main, попытки, fingerprint и срока скана. На хосте отдельно проверяются registry manifest, config ID, платформа, OCI label SHA сборки и UID:GID.
- Маршрут выбирается под общей сериализацией с Ansible apply. База включает фактический контейнер, pin, успешные зависимости, подтверждённые метаданные, отпечаток управляемых файлов и версию серверной конфигурации. Блок записи о выпуске исключён из версии конфигурации. Допуск к app-only ограничен кумулятивным diff в проверенных web- и HTTP-путях при неизменных публичных входах.
- Короткий маршрут использует текущий Compose, один pull по digest, штатный бэкап, атомарную замену pin и `up --no-deps --pull never --force-recreate app`. Полный маршрут сохраняет preflight, цепочку миграции и роли, TLS и monitoring. Оба маршрута подтверждают HTTP и фактический образ, а затем фиксируют состояние хоста и inventory. После конфликта push приёмник повторно читает Lewo main, хост и Git inventory.
- Результат v2 публикуется отдельным файлом в артефакте `production-release-result-1` первой попытки. UTC-метки включают старт runner, preflight, pull, backup, переключение и четыре проверки HTTP/digest. Метки блокировки равны `null`, поскольку GitHub concurrency действует до старта runner. [Workflow](../.github/workflows/lewo-production-release.yml) · [Runbook](lewo-production-runbook.md)

## Проверки

| Сценарий | Ожидание | Результат |
| --- | --- | --- |
| Dispatch v1 и цикл v1 → v2 → v1 | Старые входы и формат pin остаются читаемыми | Прошли контрактные тесты и штатные тесты оркестрации `site.yml` |
| PR и exact-main, устаревший tip | Совпадает полное дерево и происхождение исходников. Устаревший tip даёт `superseded` | Прошли проверки родителей, полного дерева, точной ревизии и отдельного исхода |
| Подмена evidence | Отказ при нарушении repository, workflow, attempt, загрузки, policy, fingerprint, SBOM или времени | Прошли сценарии на общих фикстурах и API-ответах |
| Результат первой попытки | Парсер Lewo принимает корректный результат и отклоняет неверные run attempt, digest или пропущенную проверку | Прошло с закреплённым `server_timing` и независимо заданным digest |
| App-only и шифрованный бэкап | Меняется только app, а PostgreSQL, телеметрия, nginx и строка БД сохраняются | Подтверждено на локальном Docker-стеке |
| Полный маршрут с миграцией | PostgreSQL healthy → миграция → роль → каталог → release-state → app | Подтверждено на Compose-фикстуре с реальным PostgreSQL и тестовыми SQL-операциями |
| Readiness 503 | Восстанавливается прежний рабочий digest. Релиз завершается ошибкой | Подтверждено общими задачами Ansible и повторной HTTP-проверкой |
| Повтор после потери записи и конфликт push | Повтор не меняет контейнер. Запись сохраняет конкурентный коммит | Повтор HTTP и digest прошёл на стеке. Git-тест с отдельным bare origin воспроизвёл non-fast-forward и успешно записал pin |
| Два назначения и отказ до переключения | Устаревшая цель не запускает переключение, ошибочный кандидат не допускается | Проверены локальные проверки tip и входов. Сквозные параллельные GitHub dispatch и инъекция отказа в полном playbook остаются на приёмку |

Итоговый прогон дал 39 успешных тестов, из них 19 в Lewo-наборе приёмника. В закреплённом Lewo прошли ещё 33 теста из `test_candidate_manifest.py`, `test_verify_production_candidate.py` и `test_ci_production_promotion.py`. Четыре общие фикстуры и два модуля контракта совпали с закреплённой ревизией побайтово. Прошли syntax-check всех playbook, пять штатных локальных Ansible-проверок и `ansible-lint` с профилем `production`. Запуск Ansible внутри файловой песочницы упирался в запуск локального RPC Ansible. Повтор с обычным доступом прошёл.

```sh
uv run --locked python -m unittest discover -s ansible/tests -p 'test_*.py'
uv run --locked python -m unittest discover -s ansible/tests -p 'test_lewo*.py'
uv run --locked ansible-lint --offline
for playbook in ansible/playbooks/*.yml ansible/tests/*.yml; do
  [ "$playbook" = ansible/tests/inventory.yml ] && continue
  uv run --locked ansible-playbook -i ansible/tests/inventory.yml --syntax-check "$playbook"
done
for test in disabled lewo-site lewo-prerequisites monitoring-context render-templates; do
  uv run --locked ansible-playbook -i ansible/tests/inventory.yml "ansible/tests/$test.yml"
done
git diff --check
```

## Журнал изолированного выпуска

Стенд `lewo-rehearsal-9de2f8f0` работал локально с временным registry, PostgreSQL 18.4, контейнером телеметрии, nginx TLS и отдельным MinIO. Использовались три тестовых OCI-образа с разными digest и отдельный том PostgreSQL. Операции измерялись на обычной скорости CPU.

| Операция | От начала стенда | Фактический результат |
| --- | ---: | --- |
| Подготовка и проверка трёх локальных OCI-образов | до +5,7 с | Digest, config ID, linux/amd64, build label и runtime user сверены |
| Старт Compose и проверка миграционной цепочки | +6,1…13,8 с | Каждая one-shot задача завершилась успешно, контрольная строка доступна |
| Бэкап и подтверждение содержимого | +14,9…17,2 с | MinIO принял зашифрованный дамп, SHA-256 совпал, `pg_restore -l` после расшифровки показал таблицу |
| Переключение app и health | +17,3…24,7 с | Проверены прямые `/live`, `/ready`, публичный TLS и ожидаемый digest |
| Повтор проверок работающего образа | +24,7…29,7 с | ID и время запуска всех контейнеров совпали |
| Инъекция HTTP 503 и совместимый откат | +29,8…138,3 с | Восстановлен digest предыдущего app, записано событие `rollback`, Ansible завершился ошибкой |

| Контейнер | ID до → после app-only (первые 12 символов) | Время запуска до → после (UTC, 4 декабря) |
| --- | --- | --- |
| PostgreSQL | `5ff979ae4d28` → тот же | `23:39:13.077525794Z` → то же |
| Телеметрия | `b44b55f685a1` → тот же | `23:39:12.653700494Z` → то же |
| nginx | `90c761378c92` → тот же | `23:39:18.923838298Z` → то же |
| app | `8c852be205d2` → `367fc5dbeead` | `23:39:18.557803408Z` → `23:39:25.272010536Z` |

Контрольная строка `persisted-control-row` сохранилась после app-only, повтора и отката. Лог короткого запуска содержит переключение и health без общего pull, роли monitoring и перезапуска nginx.

- До переключения работал `sha256:38d9fcb95a1e52bc776ccc1f94801a3e104d7bed51fd9eff30e79b4767c06e64`.
- После переключения, повтора и восстановления работал `sha256:1534efccf6b75162384be3a6c0f8a878e0443b28539aba6b8cc0d858c385736b`.
- Зашифрованный бэкап `20261204T233920Z` проверен по SHA-256 `06cb5f89aee71f1ead3d05f9281aae38543c5133e600f1e1e1b7e8d70cde78e6`.
- При повторной проверке публичные `/` и `/live` подтверждены в `23:39:32Z`, `/ready` в `23:39:33Z`, digest в `23:39:34Z`. Откат подтверждён в `23:41:29Z`. Стенд записывал результат повторной проверки в те же файлы HTTP-меток, поэтому для первого переключения сохранился монотонный интервал, указанный в таблице.

Команда запуска на этой машине и основные операции стенда:

```sh
.venv/bin/python /tmp/lewo-prebuilt-stand.py
docker compose --env-file runtime.env --file compose.yml up --detach --pull never
docker compose --env-file runtime.env --file compose.yml exec -T postgres \
  psql -U lewo_migrate -d lewo -Atc 'SELECT note FROM continuity WHERE id=1'
bash backup.sh
ansible-playbook -i localhost, app-only.yml
ansible-playbook -i localhost, retry.yml
ansible-playbook -i localhost, rollback.yml
```

После запуска сценария команды выполнялись с файлами и переменными временного стенда. Копия штатного `backup.sh` меняла только каталог, путь runtime env и каталог метрик. Локальные логи Ansible, сертификат фикстуры и сгенерированные playbook находятся в `/tmp/lewo-v2-stand-je1h9pqa`. Сводный лог находится в `/tmp/lewo-prebuilt-stand.log`. Контейнеры, сети, том, registry и временные образы испытания удалены.

## Границы приёмки и метрики

В контрольном производственном выпуске шаг проверки и применения занял **394 с** по данным GitHub Actions, из них **167 с** на `--check` и **220 с** на apply по замерам задания. Короткий маршрут исключает оба полных прохода и restart всего стека. Локальные **7,4 с** переключения и проверок относятся к синтетическому OCI-образу и лабораторной сети. Сопоставимое производство и экономия в секундах проверяются при rollout. [Контрольный выпуск](https://github.com/artem-alekseenko/config-cherryserver/actions/runs/46518523894)

Для полной сквозной приёмки нужны настоящий v2 artifact Lewo, токен установленного GitHub App, production-shaped стенд с systemd, приватный GHCR и отдельная БД для настоящих миграций Lewo. На этой сессии GitHub подтвердил actor контрольного выпуска `artem-lewo-production-release[bot]`, но пользовательский токен не получил сведения о разрешениях частного App и его установки. В Lewo найдены обе Firebase variables. `LEWO_PROD_BUILDX_VERSION` и `LEWO_PROD_BUILDKIT_VERSION` отсутствовали в списке repository variables при проверке. Перед включением владелец сверяет и при необходимости утверждает Variables: read и Pull requests: read, затем выставляет версии фактического builder. [GitHub Actions variables API](https://docs.github.com/en/rest/actions/variables) · [Порядок включения](lewo-production-runbook.md)

На сквозную приёмку вынесены работа с настоящим GHCR-образом и upload/download Actions, обе серверные точки входа с реальным systemd, несовместимая миграция и write-pause, отказ сразу перед переключением, два конкурирующих dispatch и восстановление после отказа записи inventory в связке GitHub → Ansible → GitHub. Локальные результаты подтверждают отдельные механизмы этих сценариев. Цель **300 с** и замеры первых трёх обычных релизов, включая web и backend, остаются частью отдельного запуска v2.
