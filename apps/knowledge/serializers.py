from __future__ import annotations

from rest_framework import serializers

from common.tenancy import TenantScopedSerializer

from .models import KnowledgeDoc, KnowledgeSource, SourceKind
from .readers import guess_kind


class KnowledgeSourceSerializer(TenantScopedSerializer):
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    # Không bắt buộc: khách chỉ dán link, ``validate`` đoán loại nguồn từ chính link đó.
    kind = serializers.ChoiceField(choices=SourceKind.choices, required=False)
    name = serializers.CharField(max_length=200, required=False)

    class Meta:
        model = KnowledgeSource
        fields = [
            "id",
            "name",
            "kind",
            "kind_display",
            "url",
            "is_active",
            "use_as_gifts",
            "department",
            "last_synced_at",
            "last_error",
            "doc_count",
            "data_origin",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "last_synced_at",
            "last_error",
            "doc_count",
            "created_at",
            "updated_at",
        ]

    def validate(self, attrs):
        instance = self.instance
        url = attrs.get("url", getattr(instance, "url", "") or "").strip()
        kind = attrs.get("kind") or getattr(instance, "kind", "")
        # Khách chỉ cần dán link; loại nguồn đoán từ chính link nếu chưa chọn.
        if url and not kind:
            kind = guess_kind(url)
            attrs["kind"] = kind
        if kind != SourceKind.UPLOAD and not url:
            raise serializers.ValidationError(
                {"url": "Hãy dán link kho tri thức (Drive, Notion, blog...)."}
            )
        if kind == SourceKind.UPLOAD:
            attrs["url"] = ""
        else:
            attrs["url"] = url
            if not url.lower().startswith(("http://", "https://")):
                raise serializers.ValidationError(
                    {"url": "Link phải bắt đầu bằng http:// hoặc https://."}
                )
        if not attrs.get("name") and not getattr(instance, "name", ""):
            attrs["name"] = url[:200] or "Kho tài liệu"
        return attrs


class KnowledgeDocSerializer(TenantScopedSerializer):
    source_name = serializers.CharField(source="source.name", read_only=True, default="")
    # Chỉ báo CÓ file hay không. Không trả địa chỉ tải file: file quà đi kèm tin nhắn Zalo do
    # máy chủ đọc và gửi, nên không cần (và không nên) mở một đường tải công khai.
    has_file = serializers.SerializerMethodField()

    class Meta:
        model = KnowledgeDoc
        fields = [
            "id",
            "source",
            "source_name",
            "title",
            "url",
            "summary",
            "department",
            "has_file",
            "is_active",
            "approved_as_gift",
            "data_origin",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "source_name", "has_file", "created_at", "updated_at"]

    def get_has_file(self, obj) -> bool:
        return bool(obj.file)
