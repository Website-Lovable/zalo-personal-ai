from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError

from apps.accounts.visibility import visible_to
from apps.integrations.aiva import events as aiva_events
from apps.integrations.aiva.outbox import enqueue_event
from apps.memory.models import LongTermMemory
from apps.memory.serializers import LongTermMemorySerializer
from common.audit import log_action
from common.tenancy import TenantScopedViewSet

from .models import Contact, ContactGroup
from .serializers import ContactGroupSerializer, ContactSerializer


class ContactViewSet(TenantScopedViewSet):
    queryset = Contact.objects.select_related("channel")
    serializer_class = ContactSerializer
    # ?search= across the whole contact book (server side; the UI no longer filters one page).
    search_fields = ["display_name", "zalo_user_id", "crs_customer_id", "owner_staff_ref"]
    filterset_fields = [
        "channel",
        "relationship_type",
        "reply_permission",
        "consent_status",
        "segment",
        "data_origin",
    ]
    audit_prefix = "contact"

    def get_queryset(self):
        return visible_to(self.request.user, super().get_queryset())

    def perform_update(self, serializer):
        before = serializer.instance.consent_status
        super().perform_update(serializer)
        contact = serializer.instance
        if contact.consent_status != before:
            log_action(
                "contact.consent_changed",
                obj=contact,
                request=self.request,
                changes={
                    "from": before,
                    "to": contact.consent_status,
                    "source": contact.consent_source,
                    "at": contact.consent_at.isoformat() if contact.consent_at else None,
                },
            )
            enqueue_event(
                contact.tenant,
                "consent.changed",
                {
                    "contact_ref": str(contact.pk),
                    "crs_customer_id": contact.crs_customer_id,
                    "consent_status": contact.consent_status,
                    "consent_source": contact.consent_source,
                },
                data_origin=contact.data_origin,
                contact=contact,
            )
            aiva_events.lead_inbound(contact)  # a contact who wrote earlier just consented

    @extend_schema(responses=LongTermMemorySerializer(many=True))
    @action(detail=True, methods=["get"])
    def memory(self, request, pk=None):
        contact = self.get_object()
        memories = LongTermMemory.objects.for_tenant(self.get_tenant()).filter(contact=contact)
        page = self.paginate_queryset(memories)
        serializer = LongTermMemorySerializer(page, many=True)
        return self.get_paginated_response(serializer.data)


class ContactGroupViewSet(TenantScopedViewSet):
    queryset = ContactGroup.objects.prefetch_related("contacts")
    serializer_class = ContactGroupSerializer
    filterset_fields = ["default_permission", "data_origin"]
    search_fields = ["name"]
    audit_prefix = "contact_group"

    @extend_schema(
        request=inline_serializer(
            "ContactGroupMembers",
            {
                "add": serializers.ListField(child=serializers.IntegerField(), required=False),
                "remove": serializers.ListField(child=serializers.IntegerField(), required=False),
            },
        ),
        responses=ContactSerializer(many=True),
    )
    @action(detail=True, methods=["get", "post"])
    def members(self, request, pk=None):
        """GET: the group's contacts (paginated, ?q=). POST {add: [ids], remove: [ids]}:
        change membership without sending the whole list. Ids of another tenant are refused."""
        group = self.get_object()
        tenant = self.get_tenant()
        if request.method == "POST":
            add = _ids(request.data.get("add"))
            remove = _ids(request.data.get("remove"))
            found = set(
                Contact.objects.for_tenant(tenant)
                .filter(pk__in=add | remove)
                .values_list("pk", flat=True)
            )
            if (add | remove) - found:
                raise ValidationError({"contacts": "Có liên hệ không tồn tại."})
            if add:
                group.contacts.add(*add)
            if remove:
                group.contacts.remove(*remove)
            self._audit("members_changed", group, {"add": sorted(add), "remove": sorted(remove)})
        qs = visible_to(request.user, group.contacts.filter(tenant=tenant))
        qs = qs.select_related("channel").order_by("display_name")
        search = (request.query_params.get("q") or "").strip()  # ?search= filters the groups
        if search:
            qs = qs.filter(display_name__icontains=search)
        page = self.paginate_queryset(qs)
        return self.get_paginated_response(ContactSerializer(page, many=True).data)


def _ids(value) -> set[int]:
    if value in (None, ""):
        return set()
    if not isinstance(value, list) or not all(isinstance(v, int) for v in value):
        raise ValidationError({"contacts": "Cần danh sách số id."})
    return set(value)
