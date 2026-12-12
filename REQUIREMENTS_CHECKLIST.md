# Requirements checklist

Verified on 2026-12-10 with PostgreSQL 17 and Python 3.13: migrations applied to an empty
database, plus a permission matrix of 215 requests (43 method/route rows × 5 kinds of user).

| Command | Result |
|---|---|
| `python manage.py check` | No issues |
| `python manage.py makemigrations --check --dry-run` | No changes detected |
| `python manage.py migrate` | All migrations applied |
| `python manage.py test` | 87 run, 87 passed |
| `python manage.py demo_rollback` | Both scenarios rolled back |
| Postman collection JSON | Valid v2.1; 74 requests in 6 folders; all 46 method/route combinations covered; every POST/PUT/PATCH has a valid body |
| Postman collection against a live server | 74 requests, 95 assertions passed, 0 failed (executed with a Node script, not the Postman app) |

No linter or formatter is configured.

## Audit fixes

| Finding | Fix | Regression test | Status |
|---|---|---|---|
| An editor's in-flight save could republish a document an admin had just unpublished | Unchanged status is no longer written back (`DocumentSerializer.validate`) | `test_editor_cannot_republish_with_a_stale_status` | PASS |
| A late workspace update could undo a delete | Only edited fields are saved (`update_workspace`) | `test_late_workspace_update_does_not_undo_a_delete` | PASS |
| A null byte in a text filter returned 500 | `text_param` in `core/filters.py` returns 400 | `test_null_byte_in_text_filters_is_400_not_500` | PASS |
| A very deep comment thread returned 500 | Nesting stops at 50 levels (`CommentThreadSerializer.get_replies`) | `test_very_deep_thread_can_still_be_read` | PASS |
| Postman lacked PATCH on a workspace member | Request added | Collection run | PASS |

## Data models and constraints (brief §2, §4.1)

| Requirement | Implementation | Test evidence | Status |
|---|---|---|---|
| Eight models | `accounts`, `workspaces`, `documents`, `audit` `models.py` | Whole suite | PASS |
| UUID primary keys, `editable=False` | `core/models.py` `UUIDModel` | Migrations | PASS |
| `TextChoices` enums | `Role`, `Status`, `AuditLog.Action` | `test_invalid_payloads` | PASS |
| UniqueConstraint (workspace, user) | `workspaces/models.py` | `test_duplicate_member_is_409_and_leaves_no_audit_entry` | PASS |
| Tag ↔ Document ManyToMany | `Document.tags` | `test_assign_list_remove` | PASS |
| Self-referential `Comment.parent`, SET_NULL, `replies` | `documents/models.py` | `test_comment_and_threaded_replies`, `test_deleting_parent_keeps_replies` | PASS |
| `Workspace.is_active` default True | `workspaces/models.py` | `test_create_adds_owner_as_admin_and_audits` | PASS |
| Migrations apply from scratch | `*/migrations/` | Fresh clone `migrate` | PASS |

## API (brief §3, §4.2)

| Requirement | Implementation | Test evidence | Status |
|---|---|---|---|
| ModelViewSet for CRUD | Workspace, Document, Comment, Tag viewsets; ReadOnlyModelViewSet for audit; mixins for users (no list/delete) | API tests | PASS |
| `@action` for stats, summary, tags, versions | `workspaces/views.py`, `documents/views.py` | `test_stats_aggregates_real_data`, `test_summary_counts_are_not_inflated_by_joins` | PASS |
| ≥2 SerializerMethodField | `full_name`, `my_role`, `is_owner`, `tags`, `can_edit`, `reply_count`, `replies` | API tests | PASS |
| Custom validation in ≥2 serializers | User, Workspace, Document, Comment, Tag | `test_weak_password_rejected`, `test_short_name_rejected`, `test_invalid_status_transition`, `test_parent_must_be_on_same_document` | PASS |
| Correct status codes (400/404/409) | `core/exceptions.py`, serializers, permissions | Across suite and Postman | PASS |
| Role-based permissions | `*/permissions.py` | `test_viewer_can_read_but_not_write`, `test_non_admins_cannot_manage_members`, `test_outsider_cannot_see_or_touch` | PASS |
| JWT register / login / refresh | `config/urls.py` | `test_token_obtain_refresh_and_use` | PASS |

## QuerySets (brief §4.3)

| Requirement | Implementation | Test evidence | Status |
|---|---|---|---|
| `select_related` on nested data | All viewset querysets | `test_query_counts_do_not_grow_with_data` | PASS |
| `gte`, `lte`, `in`, `icontains` filtering | `core/filters.py`, `filter_queryset` methods | `DocumentFilterTests`, `test_filters`, `test_search_and_date_filters` | PASS |
| `Q` OR filtering on document list | `DocumentViewSet.filter_queryset` | `test_search_matches_title_or_content` | PASS |
| `aggregate`/`annotate` Count in ≥3 endpoints | Workspace list and stats, document list and summary, tags, audit summary | Stats and summary tests | PASS |
| `values_list` for IDs | `workspaces/access.py`, `documents/access.py` | Exercised by access tests | PASS |

## Transactions (brief §2.2, §4.4)

| Requirement | Implementation | Test evidence | Status |
|---|---|---|---|
| Workspace + owner membership atomic | `workspaces/services.py` `create_workspace` | `test_workspace_creation_rolls_back_when_membership_fails` | PASS |
| Document save + version atomic | `documents/services.py` | `test_document_creation_rolls_back_when_version_fails` | PASS |
| `version_number = versions.count() + 1` | `_save_with_version` | `test_each_update_adds_a_sequential_version`, `test_numbering_is_per_document` | PASS |
| Concurrency safe numbering | `select_for_update` | `test_parallel_updates_get_unique_sequential_numbers` | PASS |
| AuditLog in same transaction | Services and signal | `test_document_update_rolls_back_including_signal_audit_entry`, `test_document_deletion_rolls_back_audit_entry` | PASS |
| IntegrityError → 409 on duplicate member | `add_member` | `test_duplicate_member_is_409_and_leaves_no_audit_entry` | PASS |
| DoesNotExist handled | Views, services, `core/exceptions.py` | `test_restore_errors`, `test_remove_member_revokes_access` | PASS |

## Middleware and signals (brief §3.1, §4.5)

| Requirement | Implementation | Test evidence | Status |
|---|---|---|---|
| Logs method, path, status, ms; registered | `core/middleware.py`, `settings.py` | `tests/test_middleware.py`, live server output | PASS |
| `post_save` in `signals.py`, connected in `ready()` | `documents/signals.py`, `documents/apps.py` | `DocumentSignalTests` | PASS |
| Uses `_state.adding` (captured in `pre_save`) | `documents/signals.py` | `test_create_writes_exactly_one_created_entry` | PASS |
| Records actor, action, model_name, object_id | same | `test_update_writes_updated_entry_with_the_updating_actor` | PARTIAL: the brief says actor is `created_by`; on updates this records the user who made the change (`updated_by`) |

## Setup and submission (brief §4.6, §6)

| Requirement | Where | Status |
|---|---|---|
| PostgreSQL via `.env`, no hardcoded credentials | `config/settings.py`, `.env.example` | PASS |
| Pinned `requirements.txt` | root | PASS |
| README with setup, run, migrate | `README.md` | PASS |
| Postman collection in root, six folders, bodies for POST/PUT | `CollabDocs_Postman_Collection.json` | PASS |
| Collection imports into the Postman app | Imported and run with the Postman Collection Runner on 2026-12-12 (screenshot from the author): 95 tests passed, 0 failed, 0 errors, 0 skipped | PASS |
| Collection covers the 17 endpoints listed in the project prompt | See "Endpoint mapping" below | PASS |
| The brief's own endpoint and model field tables | The brief's text did not include those tables and the brief file is not in the repository, so the numbered list in the project prompt was used instead (below). Compare with the README's API reference | NOT VERIFIED |
| Public GitHub repository | https://github.com/stella0507/CollabDocs, readable without signing in | PASS |
| Demo video link in README | [Google Drive recording](https://drive.google.com/file/d/1vBPnwkjK6E586ebzMkFCIFv3boLnYtkj/view?usp=sharing), opens without signing in (checked 2026-12-12) | PASS |
| Demo video content: 5–10 minutes, audio, rollback, middleware logs, aggregation, audit log after an update | Recorded by the author. Not reviewed as part of this checklist | NOT VERIFIED |

## Endpoint mapping

The brief's own endpoint table was not available, so this maps the 17 numbered items from the project
prompt to routes and Postman requests. Every row below has at least one request, a status-code test, and
(for POST/PUT/PATCH) a sample JSON body. Generated by comparing the live URL configuration with the
collection file.

| # | Item | Route and methods | Postman requests |
|---|---|---|---|
| 1 | User registration | `POST /api/users/` | 4 |
| 2 | Retrieve user | `GET /api/users/{id}/` | 1 |
| 3 | Update profile | `PUT`, `PATCH /api/users/{id}/` | 3 |
| 4 | Create workspace | `POST /api/workspaces/` | 2 |
| 5 | List workspaces | `GET /api/workspaces/` | 2 |
| 6 | Retrieve workspace | `GET /api/workspaces/{id}/` | 2 |
| 7 | Update workspace | `PUT`, `PATCH /api/workspaces/{id}/` | 2 |
| 8 | Delete workspace | `DELETE /api/workspaces/{id}/` | 1 |
| 9 | Add member | `POST /api/workspaces/{id}/members/` | 5 |
| 10 | List members | `GET /api/workspaces/{id}/members/` | 2 |
| 11 | Update member role | `PUT`, `PATCH /api/workspaces/{id}/members/{user_id}/` | 2 |
| 12 | Remove member | `DELETE /api/workspaces/{id}/members/{user_id}/` | 1 |
| 13 | Document CRUD | `/api/documents/` and `/api/documents/{id}/` | 13 |
| 14 | Version history | `GET /api/documents/{id}/versions/` | 1 |
| 15 | Restore version | `POST /api/documents/{id}/restore/` | 2 |
| 16 | Statistics / summary | `GET /api/workspaces/{id}/stats/`, `GET /api/documents/{id}/summary/` | 2 |
| 17 | Comments with replies | `/api/comments/` and `/api/comments/{id}/` | 8 |
| – | Tags, tag assignment, audit logs, JWT login/refresh, `GET /api/users/me/` | see README | 21 |

Total: 53 + 21 = 74 requests.
