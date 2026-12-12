# CollabDocs: Collaborative Document Platform (API)

CollabDocs is a REST API built with Django REST Framework and PostgreSQL. Users create workspaces, invite collaborators with roles, write documents that are versioned on every save, and leave threaded comments. Every document change is recorded in an audit log. Postman is the client; there is no frontend.

**Demo video:** _add your Loom / Google Drive link here_

---

## Tech stack

- Python 3.13, Django 6.1, Django REST Framework 3.18
- PostgreSQL (via `psycopg` 3)
- `python-dotenv` for configuration. Credentials are never hard-coded.

## Project structure

```
CollabDocs/
├── collabdocs/               # Django project (settings, root urls, wsgi/asgi)
├── core/                     # The application
│   ├── models.py             # 8 models (UUID PKs, TextChoices, constraints)
│   ├── serializers.py        # ModelSerializers, validation, SerializerMethodFields
│   ├── views.py              # ModelViewSets + @action endpoints, filtering, transactions
│   ├── urls.py               # DefaultRouter
│   ├── signals.py            # post_save on Document → AuditLog
│   ├── middleware.py         # Request logging middleware
│   ├── exceptions.py         # 409 Conflict + consistent error format
│   ├── admin.py
│   ├── tests.py              # API tests (transactions, signals, validation, filters)
│   └── migrations/
├── CollabDocs.postman_collection.json
├── requirements.txt
├── .env.example
└── manage.py
```

---

## Setup

### 1. Prerequisites
- Python 3.11+ (developed on 3.13)
- PostgreSQL 14+ running locally, or in Docker:
  ```bash
  docker run -d --name collabdocs-db -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=collabdocs -p 5432:5432 postgres:17-alpine
  ```

### 2. Install
```bash
git clone <your-repo-url> CollabDocs
cd CollabDocs
python -m venv .venv
# Windows:   .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure environment
Copy the example file and fill in your values:
```bash
cp .env.example .env
```

| Variable | Description |
|---|---|
| `DJANGO_SECRET_KEY` | Any long random string |
| `DJANGO_DEBUG` | `True` for local development (also enables the rollback demo, see below) |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hosts, e.g. `localhost,127.0.0.1` |
| `DB_NAME` / `DB_USER` / `DB_PASSWORD` | PostgreSQL credentials |
| `DB_HOST` / `DB_PORT` | Usually `localhost` / `5432` |

Create the database if it does not exist yet: `createdb collabdocs` (or use the Docker command above).

### 4. Apply migrations
```bash
python manage.py migrate
```

### 5. Run the server
```bash
python manage.py runserver
```
The API is served at `http://127.0.0.1:8000/api/`. Every request is logged to the console by the custom middleware:
```
[CollabDocs] POST /api/documents/ -> 201 (18.42 ms)
```

### 6. Run the tests (optional)
```bash
python manage.py test core
```

---

## Using the Postman collection

1. Import `CollabDocs.postman_collection.json` into Postman.
2. Make sure the server is running. The `base_url` collection variable defaults to `http://127.0.0.1:8000`.
3. Run the collection top to bottom (or click through the folders in order). Each request saves the IDs it creates (`owner_id`, `workspace_id`, `document_id`, …) into collection variables, and every request has test assertions.

The 17 required endpoints are numbered **1–17**. The other requests either set up data (extra users and members) or demonstrate error handling (400 / 403 / 404 / 409) and the rollback.

From the command line: `postman collection run CollabDocs.postman_collection.json`

---

## API endpoints

| # | Method | Endpoint | Description |
|---|---|---|---|
| 1 | POST | `/api/users/` | Create a user |
| 2 | GET | `/api/users/{id}/` | Get a user by ID |
| 3 | POST | `/api/workspaces/` | Create a workspace; the owner is added as an admin member in the same transaction |
| 4 | GET | `/api/workspaces/{id}/` | Workspace with `member_count` and `document_count` |
| 5 | POST | `/api/workspaces/{id}/members/` | Add a member with a role (`admin` / `editor` / `viewer`) |
| 6 | GET | `/api/workspaces/{id}/members/` | List members with their roles (`?role=editor,viewer`) |
| 7 | GET | `/api/workspaces/{id}/summary/` | Document, member, comment and version counts, plus breakdowns by status and role |
| 8 | POST | `/api/documents/` | Create a document and version 1 (atomic) |
| 9 | PUT | `/api/documents/{id}/` | Update a document; saves a new version (atomic) |
| 10 | GET | `/api/documents/` | List and filter documents (see below) |
| 11 | GET | `/api/documents/{id}/versions/` | All versions, ordered by version number |
| 12 | GET | `/api/documents/{id}/stats/` | Version, comment and contributor counts |
| 13 | POST | `/api/documents/{id}/tags/` | Add one or more tags (`{"names": [...], "tag_ids": [...]}`) |
| 14 | POST | `/api/comments/` | Add a top-level comment, or a reply (with `parent`) |
| 15 | GET | `/api/comments/?document={id}` | Comments for a document, as a threaded tree |
| 16 | POST | `/api/tags/` | Create a tag |
| 17 | GET | `/api/audit-logs/` | Audit logs filtered by actor and date range |

Because these are ModelViewSets, the standard list, retrieve, update and delete routes also exist (for example `GET /api/workspaces/`, `PATCH /api/documents/{id}/`).

### Query parameters

- **`GET /api/documents/`** accepts:
  - `workspace`: workspace UUID
  - `status`: one status, or a comma-separated list (`draft,published`)
  - `tag`: a tag name, or a comma-separated list of names
  - `search`: case-insensitive match on title **OR** content
  - `created_by`: user UUID
  - `updated_after`, `updated_before`: ISO date or datetime
  - `ordering`: `title`, `updated_at` or `status`, with an optional `-` prefix for descending
- **`GET /api/audit-logs/`** accepts:
  - `actor`: user UUID
  - `date_from`, `date_to`: ISO date (`2026-12-12`) or datetime. `date_to` with a date only covers the whole day.
  - `action`, `model_name`, `object_id`
- **`GET /api/comments/`** requires `document`. It also accepts `author`, `created_after` and `search`.

### Who can do what

There is no authentication (out of scope for this brief). Instead, the acting user is passed explicitly in the request body (`created_by`, `saved_by`, `author`), and the API checks that user's workspace role:

| Action | admin | editor | viewer | non-member |
|---|---|---|---|---|
| Create or edit documents | ✅ | ✅ | 403 | 403 |
| Comment | ✅ | ✅ | ✅ | 403 |

### Error format

Every error uses the same shape, with the right status code:
```json
{
  "status_code": 409,
  "error": "User '…' is already a member of workspace '…'.",
  "details": { "...field errors, for 400s..." }
}
```
Status codes used:
- **400**: validation errors
- **403**: role or membership violations
- **404**: unknown IDs, including malformed UUIDs in the URL
- **409**: duplicate member, user email or phone, or tag

---

## Design notes

### Transactions
- **Workspace creation:** the workspace insert, the owner's `WorkspaceMember(role=admin)` and the audit entry all run in one `transaction.atomic()` block.
- **Document create and update:** the document save, the new `DocumentVersion` and the audit entry (written by the `post_save` signal, which runs synchronously inside `save()`) share one atomic block.
  - On update, the document row is locked with `select_for_update()` before `version_number = document.versions.count() + 1` is computed, so concurrent edits cannot produce the same number.
  - A `UniqueConstraint(document, version_number)` acts as a second safety net.
- **Duplicate members:** these are *not* pre-checked. The database `UniqueConstraint(workspace, user)` raises `IntegrityError` inside a savepoint, and the view turns it into a **409**.

### Rollback demo
When `DJANGO_DEBUG=True`, adding `?simulate_failure=true` to these endpoints raises an error *inside* the atomic block, after all of its writes have happened:
- `POST /api/workspaces/`
- `POST /api/documents/`
- `PUT /api/documents/{id}/`

The response is a 500, and nothing is persisted: no workspace, member, version or audit row. The Postman collection includes this demo, followed by a request that verifies nothing was saved. The hook is disabled when DEBUG is off.

### Signals and `_state.adding`
The audit log is written by a `post_save` receiver on `Document`, in `core/signals.py`, connected in `CoreConfig.ready()`.

Django sets `instance._state.adding = False` *before* it sends `post_save`, so reading the flag inside the post_save handler would always report "updated". To work around this:
1. A `pre_save` receiver reads `_state.adding` while it is still accurate and stores the result on the instance.
2. The `post_save` receiver uses that stored value to choose between `created` and `updated`.

The actor is the user who made the change (`saved_by` on updates). If no such user is known, it falls back to the document's `created_by`.

### Query optimisation
- **`select_related`** is used on every endpoint that returns nested users, workspaces or documents, and `prefetch_related` is used for tags.
- **Aggregations:**
  - Workspace detail uses `annotate(Count)`.
  - Workspace summary and document stats use `aggregate(Count(..., distinct=True))`.
  - The status and role breakdowns use `values().annotate(Count)`.
- **`values_list()`** is used where only IDs or single values are needed: role lookups, contributor IDs, tag-ID validation and already-attached tags.
- **Threaded comments** load in a single query, and the tree is built in memory. Nesting does not cause extra queries.
