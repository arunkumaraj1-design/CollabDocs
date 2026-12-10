# Demo video script (about 8 minutes)

## Before recording

1. `python manage.py migrate`
2. `python manage.py runserver` in a terminal **that is visible on screen** (the middleware logs there).
3. Import `CollabDocs_Postman_Collection.json` into Postman.
4. Open a second terminal for the rollback command.
5. Do one practice run. Every request below is named exactly as in the collection.

Arrange Postman on the left and the server terminal on the right.

Send the requests **in the order below**. Later ones use IDs saved by earlier ones.

---

### 0:00 – Introduction (30 s)
"CollabDocs is an API-only document platform built with Django REST Framework and PostgreSQL:
workspaces, roles, versioned documents, threaded comments, tags and an audit log."
Show the folder structure briefly.

### 0:30 – Users and login (50 s) · folder **Users**
1. Register owner → 201
2. Register editor → 201
3. Register viewer → 201
4. Login owner → 200, point at the JWT tokens
5. Login editor
6. Login viewer

Point at the terminal: "Every request prints method, path, status and time. That is my custom middleware."
Show `core/middleware.py` for a few seconds.

### 1:20 – Workspace and atomic creation (70 s) · folder **Workspaces**
1. Create workspace → "`my_role` is admin and `member_count` is 1: the owner was added in the same transaction."
   Show `create_workspace` in `workspaces/services.py`.
2. Add member - editor → 201
3. Add member - viewer → 201
4. Error 409 - duplicate member → "The unique constraint raises IntegrityError, which I catch and return as 409."
5. Error 403 - viewer cannot add members

### 2:30 – Documents and versioning (90 s) · folder **Documents**
1. Create document (as editor) → `version_count` is 1
2. Update document (PUT, creates version 2)
3. Update document (PATCH, creates version 3)
4. Version history
5. Restore version 1 → "Restoring adds version 4; history is never rewritten."
6. Publish document (admin)
7. Error 403 - viewer cannot edit
8. Error 403 - editor cannot archive

### 4:00 – Comments (40 s) · folder **Comments**
1. Add comment
2. Reply to comment (threaded)
3. Get comment thread → show the nested `replies`

### 4:40 – Tags (30 s) · folder **Tags**
1. Create tag
2. Assign tag to document
3. Filter documents by tag

### 5:10 – Aggregation (50 s)
1. Workspaces → Workspace stats (aggregation)
2. Tags → Document summary (aggregation). It expects five versions: create, PUT, PATCH, restore, publish.

Show the `aggregate(Count(...))` code in `documents/views.py` → `summary`.

### 6:00 – AuditLog written by the signal (60 s) · folder **Audit Logs**
1. List audit logs
2. Document history written by the signal → one `created` and four `updated`
3. For a live example, send **Documents → Update document (PATCH)** once more, then send
   **Document history written by the signal** again: there is a new `updated` entry at the top.
   (The version-count and entry-count tests on these two requests turn red now, because there is one more
   update than they expect. Stay on the response body.)

Show `documents/signals.py` and explain: "`_state.adding` is already False in post_save, so I capture it
in pre_save." Show `ready()` in `documents/apps.py`.

### 7:00 – Transaction rollback (70 s)
In the second terminal:

```
python manage.py demo_rollback
```

Explain the output: "The first case makes adding the owner fail: no workspace is left behind. The second
fails while saving the version, after the document and audit log were already written. All of it is
undone and the title is unchanged."

Show `_save_with_version` and `update_document` in `documents/services.py`.

### 8:10 – Close (20 s)
Run `python manage.py test` beforehand and show the passing result. Mention the README.

---

After uploading, paste the link at the top of `README.md`.
