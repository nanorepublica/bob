# bot/admin.py
from django.contrib import admin
from django.utils.html import format_html
from django.urls import reverse
from django.http import HttpResponseRedirect
from django.contrib import messages
import asyncio

from .models import DiscordServer, BobActivity, BotStatistics, BotConfiguration, BotTask
from .bot_client import bob_bot


@admin.register(DiscordServer)
class DiscordServerAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "guild_id",
        "member_count",
        "is_active",
        "joined_at",
        "activity_count",
    )
    list_filter = ("is_active", "joined_at")
    search_fields = ("name", "guild_id")
    readonly_fields = ("joined_at", "activity_link")
    ordering = ("-joined_at",)

    def activity_count(self, obj):
        return obj.activities.count()

    activity_count.short_description = "Activities"

    def activity_link(self, obj):
        if obj.pk:
            url = (
                reverse("admin:bob_bobactivity_changelist")
                + f"?server__id__exact={obj.pk}"
            )
            return format_html('<a href="{}">View Activities</a>', url)
        return "Save to view activities"

    activity_link.short_description = "Activities"

    actions = ["force_rename_server"]

    def force_rename_server(self, request, queryset):
        """Admin action to force rename all members in selected servers"""
        # Check bot status from database instead of local bot instance
        if not BotConfiguration.is_bot_connected():
            messages.error(request, "Bot is not connected")
            return

        # Queue tasks for the bot to process
        queued_count = 0

        for server in queryset:
            try:
                BotTask.queue_force_rename(
                    guild_id=server.guild_id,
                    created_by=f"admin_{request.user.username if request.user.is_authenticated else 'anonymous'}",
                )
                queued_count += 1
            except Exception as e:
                messages.error(request, f"Failed to queue task for {server.name}: {e}")

        if queued_count > 0:
            messages.success(
                request,
                f"Queued force rename tasks for {queued_count} servers. The bot will process them shortly.",
            )

    force_rename_server.short_description = "Force rename all members to Bob"


@admin.register(BobActivity)
class BobActivityAdmin(admin.ModelAdmin):
    list_display = (
        "activity_type",
        "server",
        "user_name",
        "timestamp",
        "short_description",
    )
    list_filter = ("activity_type", "server", "timestamp")
    search_fields = ("user_name", "old_name", "description")
    readonly_fields = ("timestamp",)
    ordering = ("-timestamp",)

    def short_description(self, obj):
        return (
            obj.description[:50] + "..."
            if len(obj.description) > 50
            else obj.description
        )

    short_description.short_description = "Description"

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("server")


@admin.register(BotStatistics)
class BotStatisticsAdmin(admin.ModelAdmin):
    list_display = (
        "total_renames",
        "total_reverts",
        "total_servers",
        "bot_start_time",
        "last_updated",
    )
    readonly_fields = ("bot_start_time", "last_updated")

    def has_add_permission(self, request):
        # Only allow one statistics record
        return not BotStatistics.objects.exists()

    def has_delete_permission(self, request, obj=None):
        # Don't allow deletion of statistics
        return False


@admin.register(BotConfiguration)
class BotConfigurationAdmin(admin.ModelAdmin):
    list_display = ("key", "short_value", "description", "last_updated")
    search_fields = ("key", "value", "description")
    readonly_fields = ("last_updated",)

    def short_value(self, obj):
        return obj.value[:50] + "..." if len(obj.value) > 50 else obj.value

    short_value.short_description = "Value"


@admin.register(BotTask)
class BotTaskAdmin(admin.ModelAdmin):
    list_display = (
        "task_type",
        "status",
        "guild_id",
        "created_by",
        "created_at",
        "started_at",
        "completed_at",
    )
    list_filter = ("task_type", "status", "created_by", "created_at")
    search_fields = ("guild_id", "created_by", "error_message")
    readonly_fields = ("created_at", "started_at", "completed_at")
    ordering = ("-created_at",)

    def has_add_permission(self, request):
        # Tasks should be created programmatically
        return False

    def get_queryset(self, request):
        return super().get_queryset(request)


# Customize admin site headers
admin.site.site_header = "🍌 Bob Bot Administration"
admin.site.site_title = "Bob Bot Admin"
admin.site.index_title = "Welcome to Bob Bot Administration"
