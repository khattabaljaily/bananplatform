from django.contrib import admin
from django.contrib import messages
from django.utils.html import format_html
from .models import TranslationLog, ChatUser, ChatMessage, ChatPairKey
from .cipher import hash_key


@admin.register(TranslationLog)
class TranslationLogAdmin(admin.ModelAdmin):
    list_display = ('direction', 'original_text', 'translated_text', 'created_at')
    list_filter = ('direction',)
    readonly_fields = ('created_at',)


@admin.register(ChatUser)
class ChatUserAdmin(admin.ModelAdmin):
    list_display = ('username', 'display_id', 'user_tag', 'created_at', 'last_seen', 'reset_key_action')
    search_fields = ('username', 'display_id')
    readonly_fields = ('display_id', 'created_at', 'last_seen', 'key_hash')
    list_filter = ('created_at',)
    
    def user_tag(self, obj):
        return format_html('<strong style="color:#6c3fc5">@{}#{}</strong>', obj.username, obj.display_id)
    user_tag.short_description = 'User Tag'
    
    def reset_key_action(self, obj):
        return format_html(
            '<a class="button" href="/admin/translator/chatuser/{}/reset-key/" '
            'style="background:#dc3545; color:white; padding:5px 10px; border-radius:5px; text-decoration:none">'
            'Reset Key</a>',
            obj.pk
        )
    reset_key_action.short_description = 'إجراءات'
    
    actions = ['reset_multiple_keys']
    
    def reset_multiple_keys(self, request, queryset):
        default_key = "RimazChat2026"
        hashed = hash_key(default_key)
        count = queryset.update(key_hash=hashed)
        self.message_user(
            request,
            f'تم إعادة تعيين {count} مفاتيح إلى: {default_key}',
            messages.SUCCESS
        )
    reset_multiple_keys.short_description = 'إعادة تعيين المفاتيح المحددة'


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
    list_display = ('sender', 'recipient', 'content_preview', 'is_encrypted', 'created_at')
    list_filter = ('is_encrypted', 'created_at')
    search_fields = ('sender__username', 'recipient__username', 'content')
    readonly_fields = ('created_at',)
    
    def content_preview(self, obj):
        return obj.content[:100] + ('...' if len(obj.content) > 100 else '')
    content_preview.short_description = 'محتوى الرسالة'


@admin.register(ChatPairKey)
class ChatPairKeyAdmin(admin.ModelAdmin):
    list_display = ('user_one', 'user_two', 'current_key', 'updated_at')
    search_fields = ('user_one__username', 'user_two__username', 'user_one__display_id', 'user_two__display_id', 'current_key')
    readonly_fields = ('updated_at',)
