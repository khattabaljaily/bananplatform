from django.contrib import admin

from .models import EncryptedNote, TranslationLog


@admin.register(TranslationLog)
class TranslationLogAdmin(admin.ModelAdmin):
    list_display = ('direction', 'original_text', 'translated_text', 'created_at')
    list_filter = ('direction',)
    readonly_fields = ('created_at',)


@admin.register(EncryptedNote)
class EncryptedNoteAdmin(admin.ModelAdmin):
    list_display = ('title', 'category', 'key_hint', 'created_at', 'updated_at')
    list_filter = ('category', 'created_at', 'updated_at')
    search_fields = ('title', 'key_hint')
    readonly_fields = ('created_at', 'updated_at')

