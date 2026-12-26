from django.contrib import admin

from apps.comments.models import Comment


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ['target_key', 'object_id', 'author', 'created_at', 'deleted_at']
    list_filter = ['target_key', 'company']
    search_fields = ['body']
    readonly_fields = ['content_type', 'object_id', 'target_key', 'author']
