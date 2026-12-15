# Editor auth, invites, and access notes

## Current implementation

- **Session transport (`editor-backend/src/auth/`):**
  - `POST /token` ([router.py](../../editor-backend/src/auth/router.py)) verifies credentials (using `DUMMY_PASSWORD_HASH` in [utils.py](../../editor-backend/src/auth/utils.py) when a user is missing to avoid timing/status enumeration), sets the `editor_access_token` `HttpOnly; SameSite=Lax` cookie (`Secure` driven by `EDITOR_COOKIE_SECURE`), and still returns a Bearer token JSON payload for API clients, Swagger, and backend tests.
  - `get_current_user` ([dependencies.py](../../editor-backend/src/auth/dependencies.py)) delegates to `resolve_user_from_token`, accepting `Authorization: Bearer` first and falling back to the `editor_access_token` cookie. All Editor endpoints outside `/token`, `/logout`, `/register`, and `/healthz` require authentication (`get_optional_user` was removed).
  - Tokens carry `sub = str(user.user_id)` and `ver = user.token_version`. `POST /logout` bumps `users.token_version` and clears the cookie, invalidating all previously minted tokens for that user.
- **Access control invariants:**
  - `UserType.ADMIN` only gates platform admin routes via `require_admin` ([dependencies.py](../../editor-backend/src/auth/dependencies.py), currently `/invite-codes`). Admins have no read/write bypass on novels, chapters, labels, autolabels, or filters, and cannot impersonate other users via editing endpoints.
  - All Editor resource access (`novel_mod_access_select`, `chapter_mod_access_select`, and downstream label/autolabel/filter/memory checks) is strictly contributor-only via `NovelContributor` membership; `novel_visibility` and `chapter_is_public` no longer grant non-contributor read access.
- **DB-backed invite codes:**
  - `InviteCode` ([models.py](../../editor-backend/src/auth/models.py)) stores `code_prefix` and a unique SHA-256 `code_hash` (never plaintext), plus `note`, `max_uses`, `uses_count`, `expires_at`, and `revoked_at`.
  - Admin endpoints (`POST /invite-codes`, `GET /invite-codes`, `DELETE /invite-codes/{inviteCodeId}`) require `require_admin` (`403` for non-admins).
  - `POST /register` calls `register_user_with_invite` ([service.py](../../editor-backend/src/auth/service.py)), which atomically increments `uses_count` via a conditional `UPDATE ... RETURNING` inside the same transaction as `INSERT INTO users` (so duplicate-username `409` rollbacks do not consume the invite code), and auto-logs in the new `user` via the `HttpOnly` cookie.
- **Frontend auth & novel role:**
  - [custom-fetch.ts](../../editor-frontend/src/api/custom-fetch.ts) uses `credentials: "include"` (no `localStorage` tokens).
  - [AuthContext.tsx](../../editor-frontend/src/auth/AuthContext.tsx) owns `AuthProvider`, `useAuth`, and `RequireAuth`; [App.tsx](../../editor-frontend/src/App.tsx) guards `AppShell` routes (`/edit`, `/settings`) and `/edit/novels/:novelId`.
  - [EditNovelPage.tsx](../../editor-frontend/src/edit/pages/EditNovelPage.tsx) derives the active `Role` via `deriveNovelRole` strictly from `NovelContributor` membership (contributors map to their `contributorRole`; non-contributors fall back to `viewer`).
  - [InviteCodesSection.tsx](../../editor-frontend/src/auth/components/InviteCodesSection.tsx) is rendered on [SettingsPage.tsx](../../editor-frontend/src/settings/pages/SettingsPage.tsx) only for admins.
- **E2E auth helper:** [e2e/helpers/api.ts](../../e2e/helpers/api.ts) (`loginByApi`) injects the `editor_access_token` `HttpOnly` cookie on the Playwright browser context while still returning the Bearer token for direct API fixture calls.

## Follow-up proposals (not yet implemented)

- **Drop legacy visibility columns & UI:** Remove the now-unused `novel_visibility` and `chapter_is_public` columns (Alembic migration), visibility update endpoints, and frontend visibility dialogs.
- **Arbitrary file upload → chapter parser (post-deploy):** Expand chapter ingestion beyond structured uploads to parse `.txt`, `.epub`, and eventually `.pdf` files into chapters under mild constraints (e.g., heading heuristics / TOC extraction plus a user confirmation preview step before creating chapters).
