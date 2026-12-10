from collections import defaultdict

from django.db.models import Count, Max, Q
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from audit.models import AuditLog
from core.filters import choices_param, date_range, text_param, uuid_param
from workspaces.access import role_subquery

from . import services
from .access import accessible_documents
from .models import Comment, Document, Tag
from .permissions import CommentPermission, DocumentPermission, TagPermission
from .serializers import (
    AssignTagSerializer,
    CommentSerializer,
    CommentThreadSerializer,
    DocumentSerializer,
    DocumentVersionSerializer,
    RestoreVersionSerializer,
    TagSerializer,
)

UUID_PATTERN = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"


class DocumentViewSet(viewsets.ModelViewSet):
    serializer_class = DocumentSerializer
    permission_classes = [IsAuthenticated, DocumentPermission]
    filter_backends = [OrderingFilter]
    ordering_fields = ["title", "created_at", "updated_at", "status"]
    ordering = ["-updated_at"]

    def get_queryset(self):
        user = self.request.user
        return (
            accessible_documents(user)
            .select_related("workspace", "created_by", "updated_by")
            .prefetch_related("tags")
            .annotate(
                version_count=Count("versions", distinct=True),
                comment_count=Count("comments", distinct=True),
                my_role=role_subquery(user, "workspace_id"),
            )
            .order_by("-updated_at")
        )

    def filter_queryset(self, queryset):
        if self.action != "list":
            return queryset
        params = self.request.query_params
        workspace_id = uuid_param(params, "workspace")
        if workspace_id:
            queryset = queryset.filter(workspace_id=workspace_id)
        statuses = choices_param(params, "status", Document.Status)
        if statuses:
            queryset = queryset.filter(status__in=statuses)
        search = text_param(params, "search")
        if search:
            # OR across two columns.
            queryset = queryset.filter(Q(title__icontains=search) | Q(content__icontains=search))
        tag = text_param(params, "tag")
        if tag:
            tagged = Document.tags.through.objects.filter(tag__name__iexact=tag).values_list(
                "document_id", flat=True
            )
            queryset = queryset.filter(id__in=tagged)
        queryset = date_range(queryset, params)
        return super().filter_queryset(queryset)  # ?ordering=

    def _reload(self, pk):
        """Re-fetch with annotations and relations for the response body."""
        return self.get_queryset().get(pk=pk)

    def perform_create(self, serializer):
        document = services.create_document(self.request.user, **serializer.validated_data)
        serializer.instance = self._reload(document.pk)

    def perform_update(self, serializer):
        document = services.update_document(
            serializer.instance.pk, self.request.user, serializer.validated_data
        )
        serializer.instance = self._reload(document.pk)

    def perform_destroy(self, instance):
        services.delete_document(instance, self.request.user)

    @action(detail=True, methods=["get"])
    def versions(self, request, pk=None):
        document = self.get_object()
        versions = document.versions.select_related("created_by", "document").order_by("-version_number")
        page = self.paginate_queryset(versions)
        return self.get_paginated_response(DocumentVersionSerializer(page, many=True).data)

    @action(detail=True, methods=["post"])
    def restore(self, request, pk=None):
        document = self.get_object()
        serializer = RestoreVersionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.restore_version(document, request.user, serializer.validated_data["version_number"])
        return Response(self.get_serializer(self._reload(document.pk)).data)

    @action(detail=True, methods=["get"])
    def summary(self, request, pk=None):
        document = self.get_object()
        # Aliases must differ from relation names, hence the "_count" suffix.
        counts = Document.objects.filter(pk=document.pk).aggregate(
            version_count=Count("versions", distinct=True),
            latest_version=Max("versions__version_number"),
            contributor_count=Count("versions__created_by", distinct=True),
            comment_count=Count("comments", distinct=True),
            reply_count=Count("comments", filter=Q(comments__parent__isnull=False), distinct=True),
            tag_count=Count("tags", distinct=True),
        )
        activity = (
            AuditLog.objects.filter(model_name="Document", object_id=document.pk)
            .values("action")
            .annotate(count=Count("id"))
            .order_by("action")
        )
        return Response(
            {
                "document_id": document.pk,
                "title": document.title,
                "status": document.status,
                "word_count": len(document.content.split()),
                **counts,
                "activity": {row["action"]: row["count"] for row in activity},
            }
        )

    @action(detail=True, methods=["get", "post"])
    def tags(self, request, pk=None):
        document = self.get_object()
        if request.method == "POST":
            serializer = AssignTagSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            services.assign_tag(document, request.user, serializer.validated_data["tag"])
        # Query afresh: the prefetched list on `document` predates any change above.
        data = [{"id": str(tag.pk), "name": tag.name} for tag in Tag.objects.filter(documents=document)]
        code = status.HTTP_201_CREATED if request.method == "POST" else status.HTTP_200_OK
        return Response(data, status=code)

    @action(
        detail=True,
        methods=["delete"],
        url_path=rf"tags/(?P<tag_id>{UUID_PATTERN})",
        url_name="remove-tag",
    )
    def remove_tag(self, request, pk=None, tag_id=None):
        services.unassign_tag(self.get_object(), request.user, tag_id)
        return Response(status=status.HTTP_204_NO_CONTENT)


class CommentViewSet(viewsets.ModelViewSet):
    serializer_class = CommentSerializer
    permission_classes = [IsAuthenticated, CommentPermission]

    def get_queryset(self):
        document_ids = accessible_documents(self.request.user).values_list("id", flat=True)
        return (
            Comment.objects.filter(document_id__in=document_ids)
            .select_related("user", "document", "document__workspace", "parent")
            .annotate(reply_count=Count("replies"))
            .order_by("created_at")
        )

    def filter_queryset(self, queryset):
        if self.action != "list":
            return queryset
        params = self.request.query_params
        document_id = uuid_param(params, "document")
        if document_id:
            queryset = queryset.filter(document_id=document_id)
        parent_id = uuid_param(params, "parent")
        if parent_id:
            queryset = queryset.filter(parent_id=parent_id)
        if params.get("top_level", "").lower() == "true":
            queryset = queryset.filter(parent__isnull=True)
        search = text_param(params, "search")
        if search:
            queryset = queryset.filter(content__icontains=search)
        return date_range(queryset, params)

    def retrieve(self, request, *args, **kwargs):
        comment = self.get_object()
        children = defaultdict(list)
        thread = Comment.objects.filter(document_id=comment.document_id).select_related("user", "document")
        for item in thread.order_by("created_at"):
            if item.parent_id:
                children[item.parent_id].append(item)
        context = {**self.get_serializer_context(), "children": children}
        return Response(CommentThreadSerializer(comment, context=context).data)

    def perform_create(self, serializer):
        serializer.instance = services.create_comment(self.request.user, **serializer.validated_data)

    def perform_update(self, serializer):
        services.update_comment(serializer.instance, self.request.user, serializer.validated_data)

    def perform_destroy(self, instance):
        services.delete_comment(instance, self.request.user)


class TagViewSet(viewsets.ModelViewSet):
    serializer_class = TagSerializer
    permission_classes = [IsAuthenticated, TagPermission]

    def get_queryset(self):
        # Count only documents the caller can see, so usage elsewhere is not leaked.
        visible = accessible_documents(self.request.user).values_list("id", flat=True)
        return Tag.objects.annotate(
            document_count=Count("documents", filter=Q(documents__id__in=visible), distinct=True)
        ).order_by("name")

    def filter_queryset(self, queryset):
        search = text_param(self.request.query_params, "search")
        if self.action == "list" and search:
            queryset = queryset.filter(name__icontains=search)
        return queryset

    def perform_create(self, serializer):
        tag = services.save_tag(
            self.request.user, AuditLog.Action.CREATED, serializer, created_by=self.request.user
        )
        serializer.instance = self.get_queryset().get(pk=tag.pk)

    def perform_update(self, serializer):
        services.save_tag(self.request.user, AuditLog.Action.UPDATED, serializer)

    def perform_destroy(self, instance):
        services.delete_tag(instance, self.request.user)
