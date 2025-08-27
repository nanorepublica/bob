# bot/views.py
import json
import asyncio

from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.utils import timezone
from asgiref.sync import sync_to_async

from .models import DiscordServer, BobActivity, BotStatistics, BotConfiguration
from .bot_client import bob_bot


# Async function-based views
async def dashboard_view(request):
    """Main dashboard view"""
    # Get statistics
    stats = await sync_to_async(BotStatistics.get_stats)()

    # Get recent activities (limit 10)
    recent_activities = await sync_to_async(list)(
        BobActivity.objects.select_related("server").order_by("-timestamp")[:10]
    )

    # Get server information
    servers = await sync_to_async(list)(
        DiscordServer.objects.filter(is_active=True).order_by("-member_count")
    )

    # Calculate uptime
    uptime_delta = timezone.now() - stats.bot_start_time
    uptime_str = f"{uptime_delta.days}d {uptime_delta.seconds//3600}h {(uptime_delta.seconds//60)%60}m"

    context = {
        "stats": stats,
        "uptime": uptime_str,
        "recent_activities": recent_activities,
        "servers": servers,
        "bot_connected": bob_bot.is_ready(),
        "avatar_url": await sync_to_async(BotConfiguration.get_config)(
            "avatar_url", settings.BOB_AVATAR_URL
        ),
    }

    return await sync_to_async(render)(request, "bob/dashboard.html", context)


async def api_stats_view(request):
    """API endpoint for bot statistics"""
    stats = await sync_to_async(BotStatistics.get_stats)()

    # Get recent activities
    activities = await sync_to_async(list)(
        BobActivity.objects.select_related("server")
        .order_by("-timestamp")[:10]
        .values("activity_type", "description", "timestamp", "server__name")
    )

    # Calculate uptime
    uptime_delta = timezone.now() - stats.bot_start_time
    uptime_str = f"{uptime_delta.days}d {uptime_delta.seconds//3600}h {(uptime_delta.seconds//60)%60}m"

    data = {
        "status": "success",
        "data": {
            "total_renames": stats.total_renames,
            "total_reverts": stats.total_reverts,
            "total_servers": stats.total_servers,
            "total_message_bobifications": stats.total_message_bobifications,
            "uptime": uptime_str,
            "bot_connected": bob_bot.is_ready(),
            "recent_activities": [
                {
                    "type": activity["activity_type"],
                    "description": activity["description"],
                    "timestamp": activity["timestamp"].isoformat(),
                    "server": activity["server__name"],
                }
                for activity in activities
            ],
        },
    }

    return JsonResponse(data)


async def api_servers_view(request):
    """API endpoint for server information"""
    servers = await sync_to_async(list)(
        DiscordServer.objects.filter(is_active=True).order_by("-member_count")
    )

    bot = bob_bot.get_bot()
    server_data = []

    for server in servers:
        # Get Bob count for this server if bot is connected
        bob_count = 0
        if bot and bot.is_ready():
            guild = bot.get_guild(server.guild_id)
            if guild:
                bob_count = sum(
                    1
                    for member in guild.members
                    if member.nick == "Bob" and not member.bot
                )

        server_data.append(
            {
                "id": server.guild_id,
                "name": server.name,
                "member_count": server.member_count,
                "bob_count": bob_count,
                "joined_at": server.joined_at.isoformat(),
                "is_active": server.is_active,
            }
        )

    return JsonResponse({"status": "success", "data": server_data})


@csrf_exempt
@require_http_methods(["POST"])
async def api_force_rename_view(request, guild_id):
    """API endpoint to force rename all members in a server"""
    try:
        bot = bob_bot.get_bot()
        if not bot or not bot.is_ready():
            return JsonResponse(
                {"status": "error", "message": "Bot is not connected"}, status=503
            )

        guild = bot.get_guild(int(guild_id))
        if not guild:
            return JsonResponse(
                {"status": "error", "message": "Server not found"}, status=404
            )

        # Get server from database
        server = await sync_to_async(DiscordServer.objects.get)(guild_id=guild_id)

        count = 0
        for member in guild.members:
            if not member.bot and member.nick != "Bob":
                try:
                    await member.edit(nick="Bob")
                    count += 1
                    await asyncio.sleep(1)  # Rate limit prevention
                except Exception:
                    pass

        # Log activity
        await sync_to_async(BobActivity.objects.create)(
            server=server,
            activity_type="force_rename",
            description=f"API force renamed {count} members to Bob",
        )

        # Update statistics
        stats = await sync_to_async(BotStatistics.get_stats)()
        await sync_to_async(stats.increment_renames)(count)

        return JsonResponse(
            {
                "status": "success",
                "data": {"renamed_count": count, "server_name": guild.name},
            }
        )

    except DiscordServer.DoesNotExist:
        return JsonResponse(
            {"status": "error", "message": "Server not found in database"}, status=404
        )


@csrf_exempt
@require_http_methods(["GET", "POST"])
async def api_avatar_view(request):
    """API endpoint to get/set avatar URL"""
    if request.method == "POST":
        data = json.loads(request.body)
        avatar_url = data.get("avatar_url")

        if not avatar_url:
            return JsonResponse(
                {"status": "error", "message": "avatar_url is required"}, status=400
            )

        # Save to database
        await sync_to_async(BotConfiguration.set_config)(
            "avatar_url", avatar_url, "Bob avatar URL"
        )

        return JsonResponse({"status": "success", "data": {"avatar_url": avatar_url}})
    avatar_url = await sync_to_async(BotConfiguration.get_config)(
        "avatar_url", settings.BOB_AVATAR_URL
    )
    return JsonResponse({"status": "success", "data": {"avatar_url": avatar_url}})


async def api_health_view(request):
    """Health check endpoint"""
    bot_connected = bob_bot.is_ready()
    bot = bob_bot.get_bot()
    server_count = len(bot.guilds) if bot and bot.is_ready() else 0

    return JsonResponse(
        {
            "status": "healthy" if bot_connected else "unhealthy",
            "data": {
                "bot_connected": bot_connected,
                "server_count": server_count,
                "timestamp": timezone.now().isoformat(),
            },
        }
    )


async def api_activities_view(request):
    """API endpoint for recent activities with filtering"""

    # Get query parameters
    limit = int(request.GET.get("limit", 20))
    activity_type = request.GET.get("type")
    server_id = request.GET.get("server_id")

    # Build query
    queryset = BobActivity.objects.select_related("server").order_by("-timestamp")

    if activity_type:
        queryset = queryset.filter(activity_type=activity_type)

    if server_id:
        queryset = queryset.filter(server__guild_id=server_id)

    # Limit results
    activities = await sync_to_async(list)(queryset[:limit])

    activity_data = [
        {
            "id": activity.id,
            "type": activity.activity_type,
            "description": activity.description,
            "user_name": activity.user_name,
            "old_name": activity.old_name,
            "server_name": activity.server.name,
            "server_id": activity.server.guild_id,
            "timestamp": activity.timestamp.isoformat(),
        }
        for activity in activities
    ]

    return JsonResponse({"status": "success", "data": activity_data})
