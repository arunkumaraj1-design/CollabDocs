# CollabDocs

API-only backend for collaborative documents: workspaces, role-based access, versioned documents,
threaded comments, tags and an audit trail. A simplified Notion / Google Docs without the frontend.

**Demo video:** https://drive.google.com/file/d/1vBPnwkjK6E586ebzMkFCIFv3boLnYtkj/view?usp=sharing
**Repository:** https://github.com/stella0507/CollabDocs

## Features

- Registration and JWT login
- Workspaces with **admin / editor / viewer** roles
- Documents with automatic, sequential version history and restore
- Threaded comments
- Tags (many-to-many with documents)
- Audit log, written by a `post_save` signal for documents
- Statistics endpoints built on database aggregation
- Request logging middleware

## Technology

Python 3.13 · Django 5.2 · Django REST Framework · SimpleJWT · PostgreSQL · python-decouple

## Setup

You need Python 3.13 and a running PostgreSQL server.

### 1. Install dependencies

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

macOS / Linux:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Create the database

```bash
psql -U postgres -c "CREATE DATABASE collabdocs;"
```

(or create a database called `collabdocs` in pgAdmin). On Windows, if `psql` is not recognised, run it
by its full path, for example `& "C:\Program Files\PostgreSQL\17\bin\psql.exe" -U postgres -c "CREATE DATABASE collabdocs;"`.

### 3. Configure the environment

```bash
cp .env.example .env        # PowerShell: Copy-Item .env.example .env
```

Edit `.env`:

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Django secret. Generate with `python -c "import secrets; print(secrets.token_urlsafe(50))"` |
| `DEBUG` | `True` for local development only |
| `ALLOWED_HOSTS` | Comma separated host names |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | PostgreSQL connection |
| `ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS` | Optional JWT lifetimes |

### 4. Apply migrations

```bash
python manage.py migrate
```

### 5. Run the server

```bash
python manage.py runserver
```

The API is at `http://127.0.0.1:8000/api/`.

### Run the tests

```bash
python manage.py test
```

The database user needs permission to create databases (`ALTER USER <name> CREATEDB;`),
because Django builds a temporary test database.

### Show a transaction rollback

```bash
python manage.py demo_rollback
```

It forces two failures, prints row counts before and after, and cleans up its own data.

## Authentication

1. Register: `POST /api/users/` with `username`, `email`, `password`
2. Log in: `POST /api/auth/token/` with `username`, `password` → `access` and `refresh` tokens
3. Send `Authorization: Bearer <access>` on every other request
4. Renew: `POST /api/auth/token/refresh/` with `refresh`

## Using the Postman collection

1. In Postman, **Import** `CollabDocs_Postman_Collection.json`.
2. Start the server.
3. Check the collection variable `base_url` is `http://127.0.0.1:8000` (**Variables** tab of the collection).
4. Run the folders **in order**, top to bottom: Users, Workspaces, Documents, Comments, Tags, Audit Logs.
   To run everything at once, use **Run collection** on the whole collection. It contains 74 requests,
   each with a test script that checks the expected status code.

The first request generates a unique suffix for usernames, so the collection can be re-run.
Tokens and IDs are saved into collection variables automatically. Change `base_url` if your
server is not on `http://127.0.0.1:8000`.

## API reference

`W` = workspace ID, `D` = document ID. "Member" means any role in the relevant workspace.

### Auth and users

| Method | Path | Who | Description |
|---|---|---|---|
| POST | `/api/users/` | Anyone | Register |
| POST | `/api/auth/token/` | Anyone | Log in |
| POST | `/api/auth/token/refresh/` | Anyone | Refresh access token |
| GET | `/api/users/me/` | Signed in | My profile |
| GET | `/api/users/{id}/` | Signed in | User details (email visible only to self) |
| PUT, PATCH | `/api/users/{id}/` | Self | Update profile |

### Workspaces

| Method | Path | Who | Description |
|---|---|---|---|
| GET | `/api/workspaces/` | Signed in | My workspaces. `?search=&created_after=&created_before=` |
| POST | `/api/workspaces/` | Signed in | Create; creator becomes admin |
| GET | `/api/workspaces/{W}/` | Member | Details |
| PUT, PATCH | `/api/workspaces/{W}/` | Admin | Update |
| DELETE | `/api/workspaces/{W}/` | Admin | Soft delete (`is_active=False`) |
| GET | `/api/workspaces/{W}/members/` | Member | List members. `?role=admin,editor&search=` |
| POST | `/api/workspaces/{W}/members/` | Admin | Add member (`user_id`, `role`); 409 if duplicate |
| PUT, PATCH | `/api/workspaces/{W}/members/{user_id}/` | Admin | Change role |
| DELETE | `/api/workspaces/{W}/members/{user_id}/` | Admin | Remove member |
| GET | `/api/workspaces/{W}/stats/` | Member | Aggregated statistics |

### Documents

| Method | Path | Who | Description |
|---|---|---|---|
| GET | `/api/documents/` | Signed in | `?workspace=&status=draft,published&search=&tag=&created_after=&created_before=&ordering=title` |
| POST | `/api/documents/` | Admin, editor | Create (version 1) |
| GET | `/api/documents/{D}/` | Member | Details |
| PUT, PATCH | `/api/documents/{D}/` | Admin, editor | Update (new version). Status changes: admin only |
| DELETE | `/api/documents/{D}/` | Admin | Delete |
| GET | `/api/documents/{D}/versions/` | Member | Version history |
| POST | `/api/documents/{D}/restore/` | Admin, editor | Restore (`version_number`) |
| GET | `/api/documents/{D}/summary/` | Member | Aggregated summary |
| GET | `/api/documents/{D}/tags/` | Member | Tags on the document |
| POST | `/api/documents/{D}/tags/` | Admin, editor | Assign tag (`tag_id`) |
| DELETE | `/api/documents/{D}/tags/{tag_id}/` | Admin, editor | Remove tag |

### Comments

| Method | Path | Who | Description |
|---|---|---|---|
| GET | `/api/comments/` | Signed in | `?document=&parent=&top_level=true&search=&created_after=&created_before=` |
| POST | `/api/comments/` | Admin, editor | Comment, or reply with `parent` |
| GET | `/api/comments/{id}/` | Member | Comment with its nested replies |
| PUT, PATCH | `/api/comments/{id}/` | Author | Edit |
| DELETE | `/api/comments/{id}/` | Author or admin | Delete (replies become top-level) |

### Tags

| Method | Path | Who | Description |
|---|---|---|---|
| GET | `/api/tags/` | Signed in | List with usage counts. `?search=` |
| POST | `/api/tags/` | Signed in | Create; 409 if the name exists |
| GET | `/api/tags/{id}/` | Signed in | Details |
| PUT, PATCH, DELETE | `/api/tags/{id}/` | Creator | Only if unused outside workspaces the creator can edit |

### Audit logs (read only)

| Method | Path | Who | Description |
|---|---|---|---|
| GET | `/api/audit-logs/` | Signed in | `?workspace=&model_name=&object_id=&actor=&action=created,updated&since=&until=` |
| GET | `/api/audit-logs/{id}/` | Admin of that workspace, or the actor | One entry |
| GET | `/api/audit-logs/summary/` | Signed in | Counts grouped by action |

List endpoints return 20 items per page (`?page=2`).

### Status codes

| Code | Meaning here |
|---|---|
| 200 / 201 / 204 | Success / created / deleted |
| 400 | Invalid input |
| 401 | Missing or invalid token |
| 403 | You are a member, but your role does not allow this |
| 404 | Does not exist, **or you are not allowed to know that it does** |
| 409 | Duplicate member, duplicate tag, or an attempt to remove/demote the owner |

## Architecture

```
config/       settings, URL routing
core/         UUID base model, logging middleware, error handling, query-param parsing
accounts/     User
workspaces/   Workspace, WorkspaceMember, access rules
documents/    Document, DocumentVersion, Comment, Tag, signals
audit/        AuditLog
tests/        test suite
```

Each app separates **views** (HTTP), **serializers** (validation), **permissions** (who may act)
and **services** (writes, wrapped in transactions).

## Data model

```
User ──< WorkspaceMember >── Workspace ──< Document ──< DocumentVersion
 │                              │             │  └──< Comment ──< Comment (replies)
 │                              │             └──>──< Tag
 └──< AuditLog >────────────────┘
```

All eight models use UUID primary keys. Enumerations use `TextChoices`.

| Constraint | Purpose |
|---|---|
| `unique_workspace_member` (workspace, user) | One membership per user |
| `unique_document_version_number` (document, version_number) | No duplicate versions |
| `unique_tag_name_ci`, `unique_user_email_ci` | Case-insensitive uniqueness |

## Transactions and versioning

- **Workspace creation** – workspace, owner's admin membership and audit entry share one
  `transaction.atomic()` block (`workspaces/services.py`).
- **Document save** – the document, its new `DocumentVersion` and the audit entry share one block
  (`documents/services.py`). The version number is `document.versions.count() + 1`.
- **Concurrency** – updates take a row lock with `select_for_update()`, so two simultaneous edits
  cannot overwrite each other's fields or compute the same version number. A test runs eight
  parallel writers and checks the numbering stays sequential.
- **Restore** never rewrites history; it creates a new version containing the old text.
- **Duplicate member** – the database constraint raises `IntegrityError`, which is caught and
  returned as 409. Nothing is written.

## Signals and audit logging

`documents/signals.py` is connected in `DocumentsConfig.ready()`.

Django sets `instance._state.adding` to `False` *before* `post_save` runs, so reading it there would
label every save "updated". A `pre_save` receiver records the value and `post_save` uses it.

To avoid double entries there is one rule: **document create/update is logged by the signal only**;
everything else (deletes, membership, comments, tags) is logged explicitly by a service, inside the
same transaction.

## Request logging middleware

`core/middleware.py`, first in `MIDDLEWARE`. Example console output:

```
[REQUEST] POST /api/documents/ -> 201 (84.31 ms)
[REQUEST] GET /api/workspaces/ -> 200 (22.07 ms)
```

## Query optimisation

| Technique | Where |
|---|---|
| `select_related` | Workspaces (owner), documents (workspace, authors), comments (user, document), members, versions, audit logs |
| `prefetch_related` | Document tags |
| `Q` objects | Document search (title **OR** content), audit log visibility, workspace search |
| `annotate(Count)` | Workspace list, document list, comment list, tag list, workspace stats, audit summary |
| `aggregate` | Workspace stats, document summary |
| `values_list` | Membership and document ID subqueries, role lookup |
| Lookups | `__gte`, `__lte`, `__in`, `__icontains`, `__iexact` |

`tests/test_queries.py` checks that query counts stay constant as data grows (no N+1).
