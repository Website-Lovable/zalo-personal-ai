"""API Kho tri thức: khách khai báo nguồn của mình, đọc về, duyệt tài liệu làm quà.

``TenantScopedViewSet`` lọc sẵn theo tenant của người đăng nhập và ghi audit log, nên không
chỗ nào ở đây được tự viết lại truy vấn mà bỏ ``tenant``.
"""

from __future__ import annotations

from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, status
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from common.audit import log_action
from common.tenancy import TenantScopedViewSet

from . import services
from .models import KnowledgeDoc, KnowledgeSource, SourceKind
from .serializers import KnowledgeDocSerializer, KnowledgeSourceSerializer

#: File quà/tài liệu khách tải lên. Chặn ở 8 MB như kho quà: sidecar Zalo chỉ nhận thân tin
#: 12 MB mà bản base64 phồng lên ~1,34 lần.
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
ALLOWED_UPLOAD_SUFFIXES = (
    ".html", ".htm", ".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".md", ".csv",
    ".png", ".jpg", ".jpeg", ".mp3", ".zip",
)  # fmt: skip


class KnowledgeSourceViewSet(TenantScopedViewSet):
    queryset = KnowledgeSource.objects.all()
    serializer_class = KnowledgeSourceSerializer
    filterset_fields = ["kind", "is_active", "use_as_gifts", "data_origin"]
    search_fields = ["name", "url", "department"]
    audit_prefix = "knowledge_source"
    action_roles = {"sync": "team_lead", "upload": "team_lead"}

    def perform_create(self, serializer):
        try:
            services.check_source_quota(self.get_tenant())
        except services.KnowledgeError as exc:
            raise serializers.ValidationError({"detail": str(exc)}) from exc
        super().perform_create(serializer)

    @extend_schema(
        request=None,
        responses=inline_serializer(
            "KnowledgeSyncResult",
            {
                "added": serializers.IntegerField(),
                "updated": serializers.IntegerField(),
                "skipped": serializers.IntegerField(),
            },
        ),
    )
    @action(detail=True, methods=["post"])
    def sync(self, request, pk=None):
        """Đọc lại nguồn này ngay bây giờ."""
        source = self.get_object()
        try:
            result = services.sync_source(source)
        except services.KnowledgeError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        log_action("knowledge_source.synced", obj=source, request=request, changes=result)
        return Response(result)

    @extend_schema(request=None, responses=KnowledgeSourceSerializer(many=True))
    @action(detail=False, methods=["post"], url_path="sync-all")
    def sync_all(self, request):
        """Đọc lại mọi nguồn đang bật của khách."""
        totals = services.sync_tenant(self.get_tenant())
        return Response(totals)

    @extend_schema(request=None, responses=KnowledgeDocSerializer)
    @action(
        detail=True,
        methods=["post"],
        parser_classes=[MultiPartParser, FormParser],
    )
    def upload(self, request, pk=None):
        """Tải một file từ máy khách vào kho tri thức của họ."""
        source = self.get_object()
        upload = request.FILES.get("file")
        if upload is None:
            return Response({"detail": "Chưa chọn file."}, status=status.HTTP_400_BAD_REQUEST)
        name = (upload.name or "").lower()
        if not name.endswith(ALLOWED_UPLOAD_SUFFIXES):
            allowed = ", ".join(s.lstrip(".") for s in ALLOWED_UPLOAD_SUFFIXES)
            return Response(
                {"detail": f"Chỉ nhận file dạng: {allowed}."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if upload.size > MAX_UPLOAD_BYTES:
            return Response(
                {"detail": "File nặng quá 8 MB, Zalo sẽ không gửi được."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        tenant = self.get_tenant()
        try:
            services.check_doc_quota(tenant)
        except services.KnowledgeError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        doc = KnowledgeDoc.objects.create(
            tenant=tenant,
            data_origin=source.data_origin,
            source=source,
            title=(request.data.get("title") or upload.name)[:300],
            summary=(request.data.get("summary") or "")[:500],
            department=(request.data.get("department") or source.department)[:120],
            external_key=f"upload:{upload.name}"[:300],
        )
        doc.file.save(upload.name, upload, save=True)
        source.doc_count = KnowledgeDoc.objects.filter(source=source).count()
        source.save(update_fields=["doc_count", "updated_at"])
        log_action("knowledge_doc.uploaded", obj=doc, request=request)
        return Response(
            KnowledgeDocSerializer(doc, context=self.get_serializer_context()).data,
            status=status.HTTP_201_CREATED,
        )


class KnowledgeDocViewSet(TenantScopedViewSet):
    queryset = KnowledgeDoc.objects.select_related("source")
    serializer_class = KnowledgeDocSerializer
    filterset_fields = ["source", "is_active", "approved_as_gift", "department", "data_origin"]
    search_fields = ["title", "summary", "department"]
    audit_prefix = "knowledge_doc"
    action_roles = {"publish_gifts": "team_lead"}

    @extend_schema(
        request=None,
        responses=inline_serializer(
            "KnowledgePublishResult",
            {
                "created": serializers.IntegerField(),
                "updated": serializers.IntegerField(),
                "available": serializers.BooleanField(),
            },
        ),
    )
    @action(detail=False, methods=["post"], url_path="publish-gifts")
    def publish_gifts(self, request):
        """Đưa tài liệu đã duyệt vào kho quà của chính khách này."""
        tenant = self.get_tenant()
        result = services.publish_to_gifts(tenant)
        if not result["available"]:
            return Response(
                {"detail": "Bản cài này chưa bật chương trình quà nhóm Zalo."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        log_action("knowledge_doc.published_gifts", request=request, changes=result)
        return Response(result)


class KnowledgeSummaryView(TenantScopedViewSet):
    """Số liệu gọn cho trang Kho tri thức (không sửa gì)."""

    queryset = KnowledgeSource.objects.all()
    serializer_class = KnowledgeSourceSerializer
    http_method_names = ["get"]

    @extend_schema(
        responses=inline_serializer(
            "KnowledgeSummary",
            {
                "sources": serializers.IntegerField(),
                "docs": serializers.IntegerField(),
                "approved_gifts": serializers.IntegerField(),
                "max_sources": serializers.IntegerField(allow_null=True),
                "max_docs": serializers.IntegerField(allow_null=True),
            },
        )
    )
    def list(self, request, *args, **kwargs):
        tenant = self.get_tenant()
        docs = KnowledgeDoc.objects.filter(tenant=tenant)
        return Response(
            {
                "sources": KnowledgeSource.objects.filter(tenant=tenant).count(),
                "docs": docs.count(),
                "approved_gifts": docs.filter(approved_as_gift=True, is_active=True).count(),
                "max_sources": services.max_sources(tenant),
                "max_docs": services.max_docs(tenant),
                "kinds": [{"value": value, "label": label} for value, label in SourceKind.choices],
            }
        )
