# BionicPRO — спринт 9

Проектная работа спринта 9 курса «Архитектура программного обеспечения:
продвинутый уровень» (Яндекс Практикум). Кейс BionicPRO: усиление
безопасности SSO, сервис пользовательских отчётов, снижение нагрузки на
БД через S3/CDN-кэш, CDC-репликация CRM.

Дизайн-документ с обоснованием решений: `docs/superpowers/specs/2026-07-02-security-hardening-design.md`.

## Структура репозитория

| Задание | Что где искать |
|---|---|
| 1. Безопасность SSO | `docs/architecture/c4-security.drawio`, `bionicpro-auth/`, `keycloak/realm-export.json`, `ldap/`, `frontend/` |
| 2. Сервис отчётов | `docs/architecture/c4-reports.drawio`, `airflow/`, `reports-api/`, `crm-db/`, `olap-db/` |
| 3. S3 + CDN кэш | `reports-api/app/cache.py`, `nginx/` |
| 4. CDC для CRM | `debezium/`, `olap-db/init.sql` (Kafka engine + MaterializedView), `airflow/dags/crm_report_mart_dag.py` |

## Как запустить

```bash
docker compose up -d --build
```

Сервисы (после старта):

- Frontend — http://localhost:3000
- bionicpro-auth (BFF/шлюз) — http://localhost:8000
- Keycloak admin console — http://localhost:8080 (admin/admin)
- reports-api (напрямую, без шлюза) — http://localhost:8001
- Airflow UI — http://localhost:8081 (учётка admin создаётся автоматически при первом старте — пароль смотреть в логах контейнера `airflow`)
- MinIO console — http://localhost:9001 (minio_user/minio_password)
- Nginx (эмуляция CDN) — http://localhost:8090
- Kafka Connect REST — http://localhost:8083

Тестовые пользователи Keycloak (`reports-realm`): `prothetic1/2/3` (роль
`prothetic_user`, есть отчёты), `user1`/`user2` (роль `user`, без
доступа к отчётам), `admin1` (роль `administrator`). Пароли — см.
`keycloak/realm-export.json`. Пользователи `john.doe`, `jane.smith`,
`alex.johnson` приходят из OpenLDAP (представительство в другой стране)
после первого логина/синка LDAP-провайдера в Keycloak.

## Что проверено вживую

При подготовке решения локально поднимался docker-compose стенд (в
изолированных project-name, чтобы не задеть другие запущенные проекты)
для каждого из четырёх заданий:

- **Keycloak realm** импортируется с нуля без ошибок; PKCE, LDAP User
  Federation с ролевым маппингом (все три LDAP-пользователя получают
  верные роли) и Yandex ID identity provider подтверждены через Admin
  REST API.
- **CDC-пайплайн**: обновление строки в CRM (`UPDATE customers ...`)
  доходит через Debezium → Kafka → ClickHouse KafkaEngine →
  MaterializedView за секунды; консьюмер-офсеты переживают пересоздание
  контейнера ClickHouse.
- Витрина `report_mart` (запрос из Airflow DAG) корректно строится по
  `crm_customers_cdc` + `emg_sensor_data`.

В процессе тестирования найдены и исправлены несколько ошибок, которые
не ловятся статической проверкой YAML/JSON/SQL — детали в сообщениях
соответствующих коммитов (`git log`).

## Что осталось сделать руками перед сдачей

Часть требований Задания 1 принципиально нельзя выполнить редактированием
файлов — они требуют реального интерактивного прогона:

1. **Зарегистрировать OAuth-приложение на oauth.yandex.ru** и подставить
   реальные `clientId`/`clientSecret` вместо плейсхолдеров
   `REPLACE_WITH_YANDEX_OAUTH_CLIENT_ID` / `REPLACE_WITH_YANDEX_OAUTH_CLIENT_SECRET`
   в `keycloak/realm-export.json` (identity provider `yandex`).
2. **Поднять стек, авторизоваться под тестовым пользователем**, пройти
   обязательную настройку OTP (Google Authenticator/FreeOTP) и логин
   через Yandex ID (проверить экран consent и появление записи в
   `bionicpro_auth_db.yandex_profile`).
3. **Экспортировать итоговый realm** и сохранить в
   `keycloak/keycloak-results-export.json`:
   ```bash
   docker compose exec keycloak /opt/keycloak/bin/kc.sh export \
     --dir /tmp/export --realm reports-realm --users realm_file
   docker compose cp keycloak:/tmp/export/reports-realm-realm.json \
     keycloak/keycloak-results-export.json
   ```
4. Проверить страницу протеза в браузере (логин → скачивание отчёта →
   повторный запрос отдаёт закэшированную ссылку с CDN).

## Известные ограничения (осознанный выбор ради скорости, не баг)

- Сессионный секрет и учётные данные (`REPORTS_LINK_SECRET`,
  MinIO/Postgres пароли) захардкожены как dev-значения в
  `docker-compose.yaml` — для реального окружения вынести в секреты.
- Airflow работает в `SequentialExecutor` + SQLite (режим `standalone`) —
  достаточно для одного DAG в учебном проекте, не для продакшена.
