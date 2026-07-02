# Security Hardening (Задание 1) — Design

Sprint 9 project, BionicPRO case. Scope: this document covers only Задание 1
("Повышение безопасности системы") of the sprint assignment. The reports
service, S3/CDN caching, and CDC/Kafka work are separate, later design cycles.

## Context

The current repo has:
- `frontend/` — React/TS app using `keycloak-js` + `@react-keycloak/web`
  directly, obtaining tokens client-side via Keycloak's `reports-frontend`
  public client (Authorization Code flow, no PKCE) and attaching the raw
  access token as a Bearer header when calling `/reports`.
- `keycloak/realm-export.json` — realm `reports-realm`, clients
  `reports-frontend` (public) and `reports-api`, roles `user`,
  `administrator`, `prothetic_user`, six seeded users.
- `ldap/config.ldif` — LDAP seed data (People/Groups OUs, `user` and
  `prothetic_user` groups) not yet wired into Keycloak or docker-compose.
- `docker-compose.yaml` — `keycloak_db`, `keycloak`, `frontend` only.

Business trigger: the company was breached despite using Code Grant; users
sued and BionicPRO must strengthen SSO security, support authentication
against per-country identity sources without centralizing personal/medical
data, and add a Yandex ID login option — all without giving the frontend
direct access to IdP tokens.

## Goals

1. No attacker-exploitable token exposure to the frontend/browser.
2. Access to BionicPRO systems unified across countries, but each country's
   personal/medical data stays stored where that office operates (LDAP
   federation per office, not one central user database).
3. Support MFA and multiple external identity providers (Yandex ID today,
   others later) via Keycloak's identity brokering.

## Non-goals

- Building the reports backend API itself (Задание 2).
- S3/CDN caching (Задание 3) — though we add `minio` to docker-compose now
  since its config was already partially committed upstream.
- Kafka/Debezium/CDC (Задание 4).

## Architecture

New container: **bionicpro-auth** (Python/FastAPI). It is simultaneously:

- The only OAuth2/OIDC + PKCE client to Keycloak — the browser never talks to
  Keycloak directly.
- A session manager backed by **Redis** (`session_id → {access_token,
  refresh_token, roles, expires_at}`).
- A BFF/gateway: proxies `/api/*` to downstream services (today: a placeholder
  protected route; later: the reports-api built in Задание 2), attaching
  `Authorization: Bearer <access_token>` itself.
- Owner of a new **Postgres DB** (`bionicpro_auth_db`) that stores profile
  data fetched from Yandex ID on first brokered login.

Keycloak (`reports-realm`) changes:

- `reports-frontend` client: PKCE (`S256`) enforced, `standardFlowEnabled`,
  redirect URI restricted to bionicpro-auth's callback.
- New **LDAP User Federation** provider against the existing `openldap`
  service (`ldap/config.ldif`), representing the "other country
  representative office" user store — that office's user data stays in its
  own LDAP rather than being centralized into Keycloak's Postgres.
- **LDAP Group Mapper**: `ou=Groups` groups `user` / `prothetic_user` sync
  onto the matching realm roles.
- Browser flow: OTP Form set to `REQUIRED` for all users (MFA).
- New **Identity Provider**: Yandex ID (generic OAuth2: authorize at
  `oauth.yandex.ru/authorize`, token at `oauth.yandex.ru/token`, profile at
  `login.yandex.ru/info`), `clientId`/`clientSecret` from env placeholders
  (real values supplied later), **Consent Required** enabled so first-time
  linking shows Keycloak's standard consent screen.

```
Browser --(cookie only)--> bionicpro-auth --(PKCE/OIDC)--> Keycloak --> keycloak_db (local realm users)
                                |                              |--> OpenLDAP (country-office users)
                                |                              |--> Yandex ID (external broker)
                                |--> Redis (sessions)
                                |--> bionicpro_auth_db (Yandex profile cache)
                                |--(Bearer token, proxied)--> downstream services (reports-api, later)
```

## Login flow (PKCE, backend-driven)

1. Browser hits `GET /auth/login` on bionicpro-auth (frontend has no Keycloak
   SDK; it just navigates here).
2. bionicpro-auth generates `code_verifier`/`code_challenge` (S256) + `state`,
   stores them server-side keyed by a short-lived `oauth_txn` HttpOnly cookie,
   redirects the browser to Keycloak's `/auth` endpoint.
3. User authenticates (local password + OTP, LDAP-federated credentials, or
   "Login with Yandex ID" broker — indistinguishable to bionicpro-auth).
4. Keycloak redirects to `GET /auth/callback?code&state`. bionicpro-auth
   validates `state`, exchanges `code` + `code_verifier` for tokens directly
   with Keycloak's token endpoint (server-to-server; the code never reaches
   browser JS).
5. bionicpro-auth creates a Redis session, sets a `session_id` cookie
   (`HttpOnly; Secure; SameSite=Lax`), redirects to the frontend.
6. Frontend calls `GET /auth/whoami` (cookie-only) to render authenticated
   state — it never receives a JWT.
7. If this is the user's first login via the Yandex broker, bionicpro-auth
   upserts the Yandex profile into `bionicpro_auth_db`.

## Protected requests, refresh, rotation

On every `/api/*` (gateway) or explicitly protected route:

1. Look up the session by cookie in Redis.
2. If `access_token` is expired (lifetime ≤ 2 minutes, so this is frequent)
   but `refresh_token` is still valid, call Keycloak's token endpoint with
   `grant_type=refresh_token` and update the Redis entry.
3. **Rotate**: mint a new `session_id`, move the Redis entry to the new key
   (delete the old one), set the refreshed cookie, and proxy the request
   onward with `Authorization: Bearer <access_token>`. This is the mechanism
   that defeats session fixation.
4. If the refresh token itself is expired/invalid, return 401; the frontend
   re-initiates `/auth/login`.

Redis session TTL is set longer than the access-token TTL (sliding window,
matching/exceeding Keycloak's refresh-token lifetime) so step 3 always has
room to refresh before the session itself expires.

`POST /auth/logout` revokes the refresh token at Keycloak and deletes the
Redis session + cookie.

## Data model

`bionicpro_auth_db`:

```sql
CREATE TABLE yandex_profile (
  user_id       UUID PRIMARY KEY,
  keycloak_sub  TEXT NOT NULL UNIQUE,
  yandex_login  TEXT NOT NULL,
  email         TEXT,
  display_name  TEXT,
  avatar_url    TEXT,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

## Testing / acceptance

- Login via local Keycloak user succeeds and sets only a session cookie
  (verify no token appears in any browser-visible response/localStorage).
- Login via LDAP-federated user (`john.doe`/`jane.smith`/`alex.johnson`)
  succeeds and receives the roles mapped from their LDAP group.
- OTP enrollment is forced on first login and required on subsequent logins.
- Login via Yandex ID shows a consent screen, links the account, and a row
  appears in `yandex_profile`.
- Calling a protected route with an expired access token but valid session
  transparently refreshes and rotates the session id (cookie value changes
  between two consecutive authenticated requests).
- Calling a protected route with no/invalid cookie returns 401.
- `POST /auth/logout` invalidates the session; a subsequent protected call
  with the old cookie returns 401.

## Deliverables

- `docs/architecture/c4-security.drawio` — updated C4 container diagram
- `bionicpro-auth/` — FastAPI service (`/auth/login`, `/auth/callback`,
  `/auth/refresh` (internal, called from the rotation path), `/auth/whoami`,
  `/auth/logout`, `/api/*` proxy), Dockerfile
- `docker-compose.yaml` — add `bionicpro-auth`, `bionicpro_auth_db`
  (Postgres), `redis`, re-add `openldap`, add `minio`
- `keycloak/realm-export.json` — PKCE-only client, LDAP federation + group
  mapper, OTP-required browser flow, Yandex IdP with consent required
- `frontend/src/*` — remove `keycloak-js`/`@react-keycloak/web`; replace with
  cookie-based `whoami` check + redirect to `/auth/login`
- `keycloak/keycloak-results-export.json` — final exported realm after any
  manual Keycloak console changes that can't be pre-seeded
