from django.utils import timezone
from rest_framework import serializers

from apps.channels.identity import channel_identity
from common.tenancy import TenantScopedSerializer

from .models import ConsentStatus, Contact, ContactGroup


class ContactSerializer(TenantScopedSerializer):
    has_consent = serializers.BooleanField(read_only=True)
    channel_identity = serializers.SerializerMethodField()

    def get_channel_identity(self, obj) -> dict:
        return channel_identity(obj.channel)

    # Đợt A: the UI shows a person's name, never the raw login ("thu-staff-13").
    owner_staff_name = serializers.SerializerMethodField()

    def get_owner_staff_name(self, obj) -> str:
        from apps.permissions.serializers import _staff_names

        return _staff_names(self, obj.tenant_id).get(obj.owner_staff_ref, obj.owner_staff_ref)

    class Meta:
        model = Contact
        fields = [
            "id",
            "channel",
            "channel_identity",
            "zalo_user_id",
            "display_name",
            "avatar_url",
            "relationship_type",
            "relationship_notes",
            "reply_permission",
            "consent_status",
            "consent_source",
            "consent_at",
            "has_consent",
            "crs_customer_id",
            "segment",
            "owner_staff_ref",
            "owner_staff_name",
            "has_messaged_first",
            "data_origin",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "has_messaged_first", "created_at", "updated_at"]

    def validate(self, attrs):
        instance = self.instance
        status = attrs.get(
            "consent_status", getattr(instance, "consent_status", ConsentStatus.UNKNOWN)
        )
        source = attrs.get("consent_source", getattr(instance, "consent_source", ""))
        status_changed = instance is None or status != instance.consent_status
        if status == ConsentStatus.GRANTED and not source:
            raise serializers.ValidationError(
                {"consent_source": "Cần ghi nguồn đồng ý (consent_source)."}
            )
        if status_changed and status != ConsentStatus.UNKNOWN and not attrs.get("consent_at"):
            attrs["consent_at"] = timezone.now()
        if instance is not None and "channel" in attrs and attrs["channel"] != instance.channel:
            raise serializers.ValidationError({"channel": "Không chuyển liên hệ sang kênh khác."})
        return attrs


class ContactGroupSerializer(TenantScopedSerializer):
    member_count = serializers.SerializerMethodField()

    class Meta:
        model = ContactGroup
        fields = [
            "id",
            "name",
            "contacts",
            "member_count",
            "default_permission",
            "data_origin",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_member_count(self, obj) -> int:
        return len(obj.contacts.all())  # prefetched by the viewset
