from django.contrib import admin

from .models import CallLog, Conversation, ConversationParticipant, Message


class ConversationParticipantInline(admin.TabularInline):
    model = ConversationParticipant
    extra = 0
    raw_id_fields = ['user']


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ['id', 'company', 'is_group', 'name', 'last_message_at']
    list_filter = ['is_group', 'company']
    inlines = [ConversationParticipantInline]


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ['id', 'conversation', 'sender', 'created_at']
    raw_id_fields = ['conversation', 'sender']
    search_fields = ['content']


@admin.register(CallLog)
class CallLogAdmin(admin.ModelAdmin):
    list_display = ['id', 'conversation', 'caller', 'callee', 'status', 'started_at', 'duration_seconds']
    list_filter = ['status']
    raw_id_fields = ['conversation', 'caller', 'callee']
    date_hierarchy = 'started_at'
