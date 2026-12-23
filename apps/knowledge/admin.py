from django.contrib import admin

from .models import KnowledgeDoc, KnowledgeSource


@admin.register(KnowledgeSource)
class KnowledgeSourceAdmin(admin.ModelAdmin):
    list_display = ("name", "tenant", "kind", "is_active", "use_as_gifts", "doc_count")
    list_filter = ("kind", "is_active", "use_as_gifts", "data_origin")
    search_fields = ("name", "url")


@admin.register(KnowledgeDoc)
class KnowledgeDocAdmin(admin.ModelAdmin):
    list_display = ("title", "tenant", "source", "department", "approved_as_gift", "is_active")
    list_filter = ("approved_as_gift", "is_active", "data_origin")
    search_fields = ("title", "summary")
