import uuid
from datetime import datetime, time

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Q
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from .exceptions import Conflict, SimulatedFailure
from .models import AuditLog, Comment, Document, DocumentVersion, Tag, User, Workspace, WorkspaceMember
from .serializers import (
    AddMemberSerializer,
    AddTagsSerializer,
    AuditLogSerializer,
    CommentSerializer,
    DocumentSerializer,
    DocumentUpdateSerializer,
    DocumentVersionSerializer,
    TagNameSerializer,
    TagSerializer,
    UserSerializer,
    WorkspaceMemberSerializer,
    WorkspaceSerializer,
)

# --------------------------------------------------------------------------- #
# Query-param helpers: bad input returns a 400 with a clear message.
# --------------------------------------------------------------------------- #


def uuid_param(request, name, required=False):
    raw = request.query_params.get(name)
    if raw in (None, ""):
        if required:
            raise ValidationError({name: [f"Query parameter '{name}' is required."]})
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise ValidationError({name: [f"'{raw}' is not a valid UUID."]})


def choice_list_param(request, name, choices):
    """Comma-separated values validated against a TextChoices enum, e.g. ?status=draft,published"""
    raw = request.query_params.get(name)
    if not raw:
        return None
    values = [v.strip().lower() for v in raw.split(",") if v.strip()]
    invalid = [v for v in values if v not in choices.values]
    if invalid:
        raise ValidationError(
            {name: [f"Invalid value(s): {', '.join(invalid)}. Allowed: {', '.join(choices.values)}."]}
        )
    return values


def datetime_param(request, name, end_of_day=False):
    """Accept an ISO date (2026-01-31) or datetime (2026-01-31T10:00:00Z)."""
    raw = request.query_params.get(name)
    if not raw:
        return None
    # Check for a bare date first: on Python 3.11+ parse_datetime() also accepts
    # "2026-01-31" and returns midnight, which would cut a date_to range short.
    day = parse_date(raw)
    if day is not None:
        value = datetime.combine(day, time.max if end_of_day else time.min)
    else:
        value = parse_datetime(raw)
        if value is None:
            raise ValidationError({name: [f"'{raw}' is not a valid ISO date or datetime."]})
    if timezone.is_naive(value):
        value = timezone.make_aware(value, timezone.get_current_timezone())
    return value


def bool_param(request, name):
    raw = request.query_params.get(name)
    if raw is None:
        return None
    if raw.lower() in ("true", "1", "yes"):
        return True
    if raw.lower() in ("false", "0", "no"):
        return False
    raise ValidationError({name: [f"'{raw}' is not a boolean. Use true or false."]})


def maybe_simulate_failure(request, what):
    """
    DEBUG-only demo hook: `?simulate_failure=true` raises *inside* the atomic
    block after the writes have happened, proving they are all rolled back.
    """
    if settings.DEBUG and request.query_params.get("simulate_failure", "").lower() == "true":
        raise SimulatedFailure(
            f"Simulated failure during {what}: the transaction was rolled back and nothing was saved."
        )


# --------------------------------------------------------------------------- #
# Users
# --------------------------------------------------------------------------- #


class UserViewSet(viewsets.ModelViewSet):
    """POST /api/users/ creates a user; GET /api/users/{id}/ retrieves one."""

    serializer_class = UserSerializer

    def get_queryset(self):
        queryset = User.objects.all()
        search = self.request.query_params.get("search")
        if self.action == "list" and search:
            queryset = queryset.filter(
                Q(first_name__icontains=search) | Q(last_name__icontains=search) | Q(email__icontains=search)
            )
        return queryset


# --------------------------------------------------------------------------- #
# Workspaces
# --------------------------------------------------------------------------- #


class WorkspaceViewSet(viewsets.ModelViewSet):
    serializer_class = WorkspaceSerializer

    def get_queryset(self):
        queryset = Workspace.objects.select_related("owner").annotate(
            member_count=Count("members", distinct=True),
            document_count=Count("documents", distinct=True),
        ).order_by("-created_at")
        if self.action == "list":
            params = self.request.query_params
            owner = uuid_param(self.request, "owner")
            member = uuid_param(self.request, "member")
            is_active = bool_param(self.request, "is_active")
            if owner:
                queryset = queryset.filter(owner_id=owner)
            if member:
                queryset = queryset.filter(members__user_id=member)
            if is_active is not None:
                queryset = queryset.filter(is_active=is_active)
            if params.get("search"):
                queryset = queryset.filter(name__icontains=params["search"])
        return queryset

    def create(self, request, *args, **kwargs):
        """Create the workspace AND its owner's admin membership in one transaction."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            workspace = serializer.save()
            WorkspaceMember.objects.create(
                workspace=workspace, user=workspace.owner, role=WorkspaceMember.Role.ADMIN
            )
            AuditLog.record(actor=workspace.owner, action=AuditLog.Action.CREATED, instance=workspace)
            maybe_simulate_failure(request, "workspace creation")

        try:
            workspace = self.get_queryset().get(pk=workspace.pk)  # re-read with annotations
        except Workspace.DoesNotExist:
            raise NotFound(f"Workspace '{workspace.pk}' could not be loaded after creation.")
        return Response(self.get_serializer(workspace).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get", "post"], url_path="members")
    def members(self, request, pk=None):
        workspace = self.get_object()

        if request.method == "GET":
            members = workspace.members.select_related("user").order_by("joined_at")
            roles = choice_list_param(request, "role", WorkspaceMember.Role)
            if roles:
                members = members.filter(role__in=roles)
            page = self.paginate_queryset(members)
            data = WorkspaceMemberSerializer(page if page is not None else members, many=True).data
            return self.get_paginated_response(data) if page is not None else Response(data)

        serializer = AddMemberSerializer(data=request.data, context={"workspace": workspace})
        serializer.is_valid(raise_exception=True)
        user, role = serializer.validated_data["user"], serializer.validated_data["role"]
        try:
            with transaction.atomic():
                member = WorkspaceMember.objects.create(workspace=workspace, user=user, role=role)
                AuditLog.record(actor=workspace.owner, action=AuditLog.Action.MEMBER_ADDED, instance=member)
        except IntegrityError:
            # The UniqueConstraint on (workspace, user) fired: duplicate member.
            raise Conflict(f"User '{user.pk}' is already a member of workspace '{workspace.pk}'.")

        member = WorkspaceMember.objects.select_related("user").get(pk=member.pk)
        return Response(WorkspaceMemberSerializer(member).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"])
    def summary(self, request, pk=None):
        workspace = self.get_object()

        totals = Workspace.objects.filter(pk=workspace.pk).aggregate(
            document_count=Count("documents", distinct=True),
            member_count=Count("members", distinct=True),
            total_comments=Count("documents__comments", distinct=True),
            total_versions=Count("documents__versions", distinct=True),
        )
        by_status = dict.fromkeys(Document.Status.values, 0)
        by_status.update(
            workspace.documents.values("status").annotate(count=Count("id")).values_list("status", "count")
        )
        by_role = dict.fromkeys(WorkspaceMember.Role.values, 0)
        by_role.update(
            workspace.members.values("role").annotate(count=Count("id")).values_list("role", "count")
        )

        return Response({
            "workspace_id": str(workspace.pk),
            "name": workspace.name,
            "is_active": workspace.is_active,
            **totals,
            "documents_by_status": by_status,
            "members_by_role": by_role,
        })


# --------------------------------------------------------------------------- #
# Documents
# --------------------------------------------------------------------------- #


def create_version(document, saved_by):
    """Snapshot the document's content. Must be called inside transaction.atomic()."""
    version_number = document.versions.count() + 1
    return DocumentVersion.objects.create(
        document=document, content=document.content, version_number=version_number, saved_by=saved_by
    )


class DocumentViewSet(viewsets.ModelViewSet):
    def get_serializer_class(self):
        if self.action in ("update", "partial_update"):
            return DocumentUpdateSerializer
        return DocumentSerializer

    def get_queryset(self):
        queryset = (
            Document.objects.select_related("workspace", "created_by")
            .prefetch_related("tags")
            .annotate(version_count=Count("versions", distinct=True))
            .order_by("-updated_at")
        )
        if self.action == "list":
            queryset = self.filter_list(queryset)
        return queryset

    def filter_list(self, queryset):
        request, params = self.request, self.request.query_params

        workspace = uuid_param(request, "workspace")
        created_by = uuid_param(request, "created_by")
        statuses = choice_list_param(request, "status", Document.Status)
        updated_after = datetime_param(request, "updated_after")
        updated_before = datetime_param(request, "updated_before", end_of_day=True)

        if workspace:
            queryset = queryset.filter(workspace_id=workspace)
        if created_by:
            queryset = queryset.filter(created_by_id=created_by)
        if statuses:
            queryset = queryset.filter(status__in=statuses)
        if params.get("tag"):
            # ?tag=python or ?tag=python,django: documents carrying ANY of the tags.
            names = [n.strip().lower() for n in params["tag"].split(",") if n.strip()]
            tag_q = Q()
            for name in names:
                tag_q |= Q(tags__name__iexact=name)
            queryset = queryset.filter(tag_q).distinct()
        if params.get("search"):
            # OR search across title and content.
            term = params["search"].strip()
            queryset = queryset.filter(Q(title__icontains=term) | Q(content__icontains=term))
        if updated_after:
            queryset = queryset.filter(updated_at__gte=updated_after)
        if updated_before:
            queryset = queryset.filter(updated_at__lte=updated_before)

        ordering = params.get("ordering")
        allowed = {"title", "-title", "updated_at", "-updated_at", "status", "-status"}
        if ordering:
            if ordering not in allowed:
                raise ValidationError({"ordering": [f"Allowed values: {', '.join(sorted(allowed))}."]})
            queryset = queryset.order_by(ordering)
        return queryset

    def create(self, request, *args, **kwargs):
        """Create the document and its first version atomically."""
        serializer = DocumentSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            document = serializer.save()  # post_save signal writes AuditLog('created') here
            create_version(document, saved_by=document.created_by)
            maybe_simulate_failure(request, "document creation")

        document = self.get_queryset().get(pk=document.pk)
        return Response(DocumentSerializer(document).data, status=status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        """Save the edit and a new version (plus the audit entry) atomically."""
        partial = kwargs.pop("partial", False)
        document = self.get_object()  # 404 if it doesn't exist

        with transaction.atomic():
            # Lock the row so concurrent edits can't compute the same version number.
            locked = Document.objects.select_for_update().select_related("workspace").get(pk=document.pk)
            serializer = DocumentUpdateSerializer(locked, data=request.data, partial=partial)
            serializer.is_valid(raise_exception=True)
            document = serializer.save()  # post_save signal writes AuditLog('updated') here
            version = create_version(document, saved_by=document._actor)
            maybe_simulate_failure(request, "document update")

        data = DocumentSerializer(self.get_queryset().get(pk=document.pk)).data
        data["saved_version"] = version.version_number
        return Response(data, status=status.HTTP_200_OK)

    def perform_destroy(self, instance):
        with transaction.atomic():
            instance.delete()  # post_delete signal writes AuditLog('deleted')

    @action(detail=True, methods=["get"])
    def versions(self, request, pk=None):
        document = self.get_object()
        versions = document.versions.select_related("saved_by").order_by("version_number")
        page = self.paginate_queryset(versions)
        data = DocumentVersionSerializer(page if page is not None else versions, many=True).data
        return self.get_paginated_response(data) if page is not None else Response(data)

    @action(detail=True, methods=["get"])
    def stats(self, request, pk=None):
        document = self.get_object()

        counts = Document.objects.filter(pk=document.pk).aggregate(
            version_count=Count("versions", distinct=True),
            comment_count=Count("comments", distinct=True),
            contributor_count=Count("versions__saved_by", distinct=True),
            latest_version=Max("versions__version_number"),
        )
        comment_split = document.comments.aggregate(
            top_level_comments=Count("id", filter=Q(parent__isnull=True)),
            replies=Count("id", filter=Q(parent__isnull=False)),
        )
        contributor_ids = (
            document.versions.exclude(saved_by__isnull=True)
            .values_list("saved_by", flat=True)
            .distinct()
        )

        return Response({
            "document_id": str(document.pk),
            "title": document.title,
            "status": document.status,
            **counts,
            **comment_split,
            "contributor_ids": [str(user_id) for user_id in contributor_ids],
            "tag_count": document.tags.count(),
        })

    @action(detail=True, methods=["post"])
    def tags(self, request, pk=None):
        document = self.get_object()
        serializer = AddTagsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        already = set(document.tags.values_list("id", flat=True))
        with transaction.atomic():
            tags = list(Tag.objects.filter(id__in=serializer.validated_data["tag_ids"]))
            for name in serializer.validated_data["names"]:
                tag, _ = Tag.objects.get_or_create(name=name)
                tags.append(tag)
            document.tags.add(*tags)  # ManyToMany .add() ignores tags already attached

        added = sorted({t.name for t in tags if t.id not in already})
        skipped = sorted({t.name for t in tags if t.id in already})
        return Response({
            "document_id": str(document.pk),
            "added": added,
            "already_present": skipped,
            "tags": TagNameSerializer(document.tags.order_by("name"), many=True).data,
        }, status=status.HTTP_200_OK)


# --------------------------------------------------------------------------- #
# Comments
# --------------------------------------------------------------------------- #


class CommentViewSet(viewsets.ModelViewSet):
    serializer_class = CommentSerializer
    http_method_names = ["get", "post", "delete", "head", "options"]

    def get_queryset(self):
        return Comment.objects.select_related("author", "document")

    def list(self, request, *args, **kwargs):
        """GET /api/comments/?document={id} returns a threaded tree of comments."""
        document_id = uuid_param(request, "document", required=True)
        try:
            document = Document.objects.only("id").get(pk=document_id)
        except Document.DoesNotExist:
            raise NotFound(f"Document with id '{document_id}' was not found.")

        comments = self.get_queryset().filter(document=document)
        author = uuid_param(request, "author")
        created_after = datetime_param(request, "created_after")
        if author:
            comments = comments.filter(author_id=author)
        if created_after:
            comments = comments.filter(created_at__gte=created_after)
        if request.query_params.get("search"):
            comments = comments.filter(content__icontains=request.query_params["search"])
        comments = list(comments.order_by("created_at"))

        # Build the tree in memory from the single query above.
        ids = {c.id for c in comments}
        children_map, roots = {}, []
        for comment in comments:
            if comment.parent_id in ids:
                children_map.setdefault(comment.parent_id, []).append(comment)
            else:
                roots.append(comment)  # top-level (or its parent was filtered out)

        context = {**self.get_serializer_context(), "children_map": children_map}
        return Response({
            "document": str(document_id),
            "total_comments": len(comments),
            "top_level_count": len(roots),
            "results": CommentSerializer(roots, many=True, context=context).data,
        })


# --------------------------------------------------------------------------- #
# Tags & audit logs
# --------------------------------------------------------------------------- #


class TagViewSet(viewsets.ModelViewSet):
    serializer_class = TagSerializer

    def get_queryset(self):
        queryset = Tag.objects.annotate(document_count=Count("documents")).order_by("name")
        search = self.request.query_params.get("search")
        if self.action == "list" and search:
            queryset = queryset.filter(name__icontains=search)
        return queryset

    def perform_create(self, serializer):
        try:
            with transaction.atomic():
                serializer.save()
        except IntegrityError:
            raise Conflict(f"Tag '{serializer.validated_data['name']}' already exists.")


class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    """GET /api/audit-logs/?actor=&date_from=&date_to=&action=&model_name=&object_id="""

    serializer_class = AuditLogSerializer

    def get_queryset(self):
        queryset = AuditLog.objects.select_related("actor")
        if self.action != "list":
            return queryset

        request = self.request
        actor = uuid_param(request, "actor")
        actions = choice_list_param(request, "action", AuditLog.Action)
        date_from = datetime_param(request, "date_from")
        date_to = datetime_param(request, "date_to", end_of_day=True)
        if date_from and date_to and date_from > date_to:
            raise ValidationError({"date_from": ["date_from must be earlier than or equal to date_to."]})

        if actor:
            queryset = queryset.filter(actor_id=actor)
        if actions:
            queryset = queryset.filter(action__in=actions)
        if date_from:
            queryset = queryset.filter(timestamp__gte=date_from)
        if date_to:
            queryset = queryset.filter(timestamp__lte=date_to)
        if request.query_params.get("model_name"):
            queryset = queryset.filter(model_name__iexact=request.query_params["model_name"])
        if request.query_params.get("object_id"):
            queryset = queryset.filter(object_id=request.query_params["object_id"])
        return queryset
