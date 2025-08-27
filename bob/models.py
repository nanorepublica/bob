# bot/models.py
from django.db import models
from django.utils import timezone


class DiscordServer(models.Model):
    """Model to track Discord servers the bot is in"""

    guild_id = models.BigIntegerField(unique=True)
    name = models.CharField(max_length=255)
    member_count = models.IntegerField(default=0)
    joined_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.name} ({self.guild_id})"

    class Meta:
        ordering = ["-joined_at"]


class BobActivity(models.Model):
    """Model to track bot activities"""

    ACTIVITY_TYPES = [
        ("rename", "Member Renamed"),
        ("revert", "Nickname Reverted"),
        ("force_rename", "Force Rename Command"),
        ("join", "Bot Joined Server"),
        ("leave", "Bot Left Server"),
        ("message_bobified", "Message Bobified"),
    ]

    server = models.ForeignKey(
        DiscordServer, on_delete=models.CASCADE, related_name="activities"
    )
    activity_type = models.CharField(max_length=20, choices=ACTIVITY_TYPES)
    user_id = models.BigIntegerField(null=True, blank=True)
    user_name = models.CharField(max_length=255, null=True, blank=True)
    old_name = models.CharField(max_length=255, null=True, blank=True)
    description = models.TextField()
    timestamp = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"{self.get_activity_type_display()} - {self.description[:50]}"

    class Meta:
        ordering = ["-timestamp"]


class BotStatistics(models.Model):
    """Model to store bot statistics"""

    total_renames = models.IntegerField(default=0)
    total_reverts = models.IntegerField(default=0)
    total_servers = models.IntegerField(default=0)
    total_message_bobifications = models.IntegerField(default=0)
    bot_start_time = models.DateTimeField(default=timezone.now)
    last_updated = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Bot Statistics"

    def __str__(self):
        return f"Bot Stats - {self.total_renames} renames, {self.total_reverts} reverts, {self.total_message_bobifications} messages bobified"

    @classmethod
    def get_stats(cls):
        """Get or create the singleton statistics object"""
        stats, created = cls.objects.get_or_create(pk=1)
        return stats

    def increment_renames(self, count=1):
        """Increment rename counter"""
        self.total_renames += count
        self.save(update_fields=["total_renames", "last_updated"])

    def increment_reverts(self, count=1):
        """Increment revert counter"""
        self.total_reverts += count
        self.save(update_fields=["total_reverts", "last_updated"])

    def update_server_count(self, count):
        """Update server count"""
        self.total_servers = count
        self.save(update_fields=["total_servers", "last_updated"])

    def increment_message_bobifications(self, count=1):
        """Increment message bobification counter"""
        self.total_message_bobifications += count
        self.save(update_fields=["total_message_bobifications", "last_updated"])


class BotConfiguration(models.Model):
    """Model to store bot configuration"""

    key = models.CharField(max_length=100, unique=True)
    value = models.TextField()
    description = models.TextField(blank=True)
    last_updated = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.key}: {self.value[:50]}"

    @classmethod
    def get_config(cls, key, default=None):
        """Get configuration value"""
        try:
            config = cls.objects.get(key=key)
            return config.value
        except cls.DoesNotExist:
            return default

    @classmethod
    def set_config(cls, key, value, description=""):
        """Set configuration value"""
        config, created = cls.objects.update_or_create(
            key=key, defaults={"value": value, "description": description}
        )
        return config

    @classmethod
    def is_bot_connected(cls):
        """Check if bot is currently connected"""
        status = cls.get_config("bot_connected", "false")
        return status.lower() == "true"

    @classmethod
    def set_bot_connected(cls, connected):
        """Set bot connection status"""
        cls.set_config(
            "bot_connected",
            "true" if connected else "false",
            "Bot connection status updated automatically",
        )


class BotTask(models.Model):
    """Model to queue tasks for the bot to process"""

    TASK_TYPES = [
        ("force_rename_server", "Force Rename Server"),
        ("individual_rename", "Individual Member Rename"),
    ]

    TASK_STATUS = [
        ("pending", "Pending"),
        ("processing", "Processing"),
        ("completed", "Completed"),
        ("failed", "Failed"),
    ]

    task_type = models.CharField(max_length=50, choices=TASK_TYPES)
    status = models.CharField(max_length=20, choices=TASK_STATUS, default="pending")
    guild_id = models.BigIntegerField()
    user_id = models.BigIntegerField(null=True, blank=True)
    parameters = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True)
    created_by = models.CharField(max_length=100, default="admin")

    def __str__(self):
        return f"{self.get_task_type_display()} - {self.status} ({self.guild_id})"

    class Meta:
        ordering = ["-created_at"]

    @classmethod
    def queue_force_rename(cls, guild_id, created_by="admin"):
        """Queue a force rename task for a server"""
        return cls.objects.create(
            task_type="force_rename_server", guild_id=guild_id, created_by=created_by
        )

    def mark_processing(self):
        """Mark task as processing"""
        self.status = "processing"
        self.started_at = timezone.now()
        self.save(update_fields=["status", "started_at"])

    def mark_completed(self):
        """Mark task as completed"""
        self.status = "completed"
        self.completed_at = timezone.now()
        self.save(update_fields=["status", "completed_at"])

    def mark_failed(self, error_message=""):
        """Mark task as failed"""
        self.status = "failed"
        self.completed_at = timezone.now()
        self.error_message = error_message
        self.save(update_fields=["status", "completed_at", "error_message"])
