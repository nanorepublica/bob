# bot/bot_client.py
import asyncio
import logging
import re


import discord
from discord.ext import commands
from django.conf import settings
from django.utils import timezone as django_timezone
from asgiref.sync import sync_to_async

# Import models using sync_to_async for database operations
from .models import DiscordServer, BobActivity, BotStatistics, BotConfiguration, BotTask

logger = logging.getLogger("bot")


def bobify_text(text: str) -> str:
    """
    Convert text to 'Bob' format while preserving punctuation and structure

    Examples:
    - "Hello World!" -> "Bobbo Bbobb!"
    - "How are you?" -> "Bob bbb bob?"
    - "Testing 123!" -> "Bobbing bbb!"
    """
    if not text.strip():
        return "Bob"

    # Split into words while preserving whitespace and punctuation
    words = re.findall(r"\S+|\s+", text)
    bobified_words = []

    for word in words:
        if word.isspace():
            # Preserve whitespace
            bobified_words.append(word)
            continue

        # Extract letters
        letters = re.findall(r"[a-zA-Z]", word)

        if not letters:
            # No letters, keep as is (numbers, punctuation)
            bobified_words.append(word)
            continue

        # Create bob-ified version
        letter_count = len(letters)
        if letter_count == 0:
            bob_word = "Bob"
        elif letter_count == 1:
            bob_word = "B"
        elif letter_count == 2:
            bob_word = "Bo"
        elif letter_count == 3:
            bob_word = "Bob"
        elif letter_count == 4:
            bob_word = "Bobb"
        elif letter_count == 5:
            bob_word = "Bobbo"
        elif letter_count == 6:
            bob_word = "Bbobbo"
        elif letter_count == 7:
            bob_word = "Bbobbob"
        else:
            # For longer words, create pattern
            bob_chars = ["B", "o", "b"] * ((letter_count // 3) + 1)
            bob_word = "".join(bob_chars[:letter_count])

        # Preserve original capitalization pattern
        final_word = ""
        bob_index = 0
        letter_index = 0

        for char in word:
            if char.isalpha():
                if letter_index < len(letters) and bob_index < len(bob_word):
                    if letters[letter_index].isupper():
                        final_word += bob_word[bob_index].upper()
                    else:
                        final_word += bob_word[bob_index].lower()
                    bob_index += 1
                    letter_index += 1
                else:
                    final_word += char
            else:
                final_word += char

        bobified_words.append(final_word)

    result = "".join(bobified_words)
    return result if result.strip() else "Bob"


# Bot configuration
intents = discord.Intents.default()
intents.members = True
intents.message_content = True


class BobBotSingle:
    """Singleton class to manage the bot instance"""

    _instance = None
    _bot = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(BobBotSingle, cls).__new__(cls)
        return cls._instance

    def get_bot(self) -> commands.Bot:
        """Get the bot instance, creating it if necessary"""
        if self._bot is None:
            self._bot = BobBot()
            self._setup_commands()
        return self._bot

    def _setup_commands(self):
        """Setup bot commands"""
        if self._bot:
            self._bot.add_command(force_all_bob)
            self._bot.add_command(show_stats)
            self._bot.add_command(bob_info)
            self._bot.add_command(toggle_bobify)
            self._bot.add_command(bobify_test)
            self._bot.add_command(check_permissions)

    def is_ready(self) -> bool:
        """Check if bot is ready"""
        # First try the local bot instance (if available and in same process)
        if self._bot is not None and self._bot.is_ready():
            return True

        # Fallback to database status (for cross-process communication)
        try:
            from .models import BotConfiguration

            return BotConfiguration.is_bot_connected()
        except Exception:
            return False

    async def start(self):
        """Start the Discord bot"""
        if not settings.DISCORD_TOKEN:
            logger.error("DISCORD_TOKEN not set in settings")
            return

        bot = self.get_bot()

        try:
            await bot.start(settings.DISCORD_TOKEN)
        except discord.LoginFailure:
            logger.error("Invalid Discord token")
        except Exception as e:
            logger.error(f"Error starting bot: {e}")

    async def stop(self):
        """Stop the Discord bot"""
        if self._bot and not self._bot.is_closed():
            # Mark bot as disconnected in database
            await sync_to_async(BotConfiguration.set_bot_connected)(False)
            await self._bot.close()


class BobBot(commands.Bot):
    """Custom bot class with Django integration"""

    def __init__(self):
        super().__init__(command_prefix="!", intents=intents)
        self.stats = None

    async def setup_hook(self):
        """Called when the bot is starting up"""
        logger.info("Bot setup hook called")
        # Initialize statistics
        self.stats = await sync_to_async(BotStatistics.get_stats)()

    async def on_ready(self):
        """Called when bot is ready"""
        logger.info(f"{self.user} has connected to Discord!")
        logger.info(f"Bot is in {len(self.guilds)} guilds")

        # Mark bot as connected in database
        await sync_to_async(BotConfiguration.set_bot_connected)(True)

        # Update server information in database
        await self.update_server_info()

        # Update statistics
        if self.stats:
            await sync_to_async(self.stats.update_server_count)(len(self.guilds))

        # Start task processing background task
        self.loop.create_task(self.process_bot_tasks())

    async def on_disconnect(self):
        """Called when bot disconnects from Discord"""
        logger.warning("Bot disconnected from Discord")
        # Mark bot as disconnected in database
        await sync_to_async(BotConfiguration.set_bot_connected)(False)

    async def update_server_info(self):
        """Update server information in database"""
        current_guild_ids = set()

        for guild in self.guilds:
            current_guild_ids.add(guild.id)

            # Create or update server record
            server, created = await sync_to_async(DiscordServer.objects.get_or_create)(
                guild_id=guild.id,
                defaults={
                    "name": guild.name,
                    "member_count": guild.member_count,
                    "is_active": True,
                },
            )

            if not created:
                # Update existing server info
                server.name = guild.name
                server.member_count = guild.member_count
                server.is_active = True
                await sync_to_async(server.save)()

            if created:
                # Log bot joining server
                await sync_to_async(BobActivity.objects.create)(
                    server=server,
                    activity_type="join",
                    description=f"Bot joined server: {guild.name}",
                )

        # Mark servers bot is no longer in as inactive
        await sync_to_async(
            DiscordServer.objects.filter(is_active=True)
            .exclude(guild_id__in=current_guild_ids)
            .update
        )(is_active=False)

    async def on_message(self, message):
        """Process messages and bobify them"""
        # Don't process bot messages or messages from the bot itself
        if message.author.bot:
            return

        # Don't process commands
        if message.content.startswith(self.command_prefix):
            await self.process_commands(message)
            return

        # Don't process empty messages or messages with only attachments
        if not message.content.strip():
            return

        # Check if message bobification is enabled for this server
        try:
            bobification_enabled = (
                await sync_to_async(BotConfiguration.get_config)(
                    f"message_bobification_{message.guild.id}", "true"
                )
                == "true"
            )

            if not bobification_enabled:
                return
        except Exception:
            # Default to enabled if we can't check the setting
            pass

        try:
            # Get server from database
            server = await sync_to_async(DiscordServer.objects.get)(
                guild_id=message.guild.id
            )

            # Bobify the message content
            original_content = message.content
            bobified_content = bobify_text(original_content)

            # Store original message info before deletion
            author = message.author
            channel = message.channel

            # Delete the original message
            await message.delete()

            # Create webhook or send message as bot with author info
            webhooks = await channel.webhooks()
            webhook = None

            # Try to find existing webhook or create one
            for wh in webhooks:
                if wh.name == "Bob Bot Webhook":
                    webhook = wh
                    break

            if not webhook:
                try:
                    webhook = await channel.create_webhook(name="Bob Bot Webhook")
                except discord.Forbidden:
                    webhook = None

            if webhook:
                # Send via webhook to preserve author appearance
                await webhook.send(
                    content=bobified_content,
                    username=author.display_name,
                    avatar_url=settings.BOB_AVATAR_URL,
                    wait=True,
                )
            else:
                # Fallback: send as bot with author mention
                embed = discord.Embed(
                    description=bobified_content, color=discord.Color.yellow()
                )
                embed.set_author(
                    name=author.display_name, icon_url=settings.BOB_AVATAR_URL
                )
                embed.set_footer(text="🍌 Bobified by Bob Bot")

                await channel.send(embed=embed)

            # Log the bobification activity
            await sync_to_async(BobActivity.objects.create)(
                server=server,
                activity_type="message_bobified",
                user_id=author.id,
                user_name=author.name,
                old_name=original_content[:100],  # Store first 100 chars of original
                description=f"Bobified message: '{original_content[:50]}...' -> '{bobified_content[:50]}...'",
            )

            # Update statistics
            if self.stats:
                await sync_to_async(self.stats.increment_message_bobifications)()

            logger.info(f"Bobified message from {author.name} in {message.guild.name}")

        except DiscordServer.DoesNotExist:
            logger.error(f"Server {message.guild.id} not found in database")
        except discord.Forbidden:
            logger.warning(
                f"No permission to delete message or create webhook in {message.guild.name}"
            )
        except discord.NotFound:
            logger.warning("Message was already deleted")
        except Exception as e:
            logger.error(f"Error bobifying message: {e}")

    async def on_member_join(self, member):
        """Rename new members to Bob when they join"""
        if member.bot:
            return

        try:
            # Get server from database
            server = await sync_to_async(DiscordServer.objects.get)(
                guild_id=member.guild.id
            )
            old_name = member.display_name

            await member.edit(nick="Bob")

            # Log activity
            await sync_to_async(BobActivity.objects.create)(
                server=server,
                activity_type="rename",
                user_id=member.id,
                user_name=member.name,
                old_name=old_name,
                description=f"Renamed {old_name} to Bob",
            )

            # Update statistics
            if self.stats:
                await sync_to_async(self.stats.increment_renames)()

            logger.info(f"Renamed {old_name} to Bob in {member.guild.name}")

            # Send welcome message
            channel = discord.utils.get(member.guild.channels, name="general")
            if channel:
                await channel.send(f"Welcome Bob (formerly {old_name})! 🍌")

        except DiscordServer.DoesNotExist:
            logger.error(f"Server {member.guild.id} not found in database")
        except discord.Forbidden:
            logger.warning(f"No permission to change nickname for {member.name}")
        except discord.HTTPException as e:
            logger.error(f"Failed to change nickname: {e}")

    async def on_member_update(self, before, after):
        """Monitor nickname changes and revert them back to Bob"""
        if after.bot or before.nick == after.nick:
            return

        if after.nick != "Bob":
            try:
                # Get server from database
                server = await sync_to_async(DiscordServer.objects.get)(
                    guild_id=after.guild.id
                )

                await after.edit(nick="Bob")

                # Log activity
                await sync_to_async(BobActivity.objects.create)(
                    server=server,
                    activity_type="revert",
                    user_id=after.id,
                    user_name=after.name,
                    old_name=after.nick,
                    description=f"Reverted {after.name}'s nickname back to Bob",
                )

                # Update statistics
                if self.stats:
                    await sync_to_async(self.stats.increment_reverts)()

                logger.info(
                    f"Reverted {after.name}'s nickname back to Bob in {after.guild.name}"
                )

                # Optional: Send a message about the change
                channel = discord.utils.get(after.guild.channels, name="general")
                if channel:
                    await channel.send("Nice try, but you're Bob! 🍌")

            except DiscordServer.DoesNotExist:
                logger.error(f"Server {after.guild.id} not found in database")
            except discord.Forbidden:
                logger.warning(f"No permission to change nickname for {after.name}")
            except discord.HTTPException as e:
                logger.error(f"Failed to revert nickname: {e}")

    async def process_bot_tasks(self):
        """Background task to process queued bot tasks"""
        logger.info("Starting task processor")

        while not self.is_closed():
            try:
                # Get pending tasks
                tasks = await sync_to_async(list)(
                    BotTask.objects.filter(status="pending").order_by("created_at")[:5]
                )

                for task in tasks:
                    try:
                        await sync_to_async(task.mark_processing)()
                        logger.info(f"Processing task {task.id}: {task.task_type}")

                        if task.task_type == "force_rename_server":
                            await self.process_force_rename_task(task)

                        # Task completion is now handled within process methods
                        if (
                            task.status == "processing"
                        ):  # Only mark completed if not already marked failed
                            await sync_to_async(task.mark_completed)()
                            logger.info(f"Completed task {task.id}")

                    except Exception as e:
                        error_msg = f"Error processing task {task.id}: {str(e)}"
                        logger.error(error_msg)
                        await sync_to_async(task.mark_failed)(error_msg)

                # Wait before checking for more tasks
                await asyncio.sleep(5)

            except Exception as e:
                logger.error(f"Error in task processor: {e}")
                await asyncio.sleep(10)

    async def process_force_rename_task(self, task):
        """Process a force rename server task"""
        guild = self.get_guild(task.guild_id)
        if not guild:
            raise Exception(f"Guild {task.guild_id} not found")

        # Get server from database
        server = await sync_to_async(DiscordServer.objects.get)(guild_id=task.guild_id)

        count = 0
        errors = 0

        for member in guild.members:
            if not member.bot and member.nick != "Bob":
                try:
                    await member.edit(nick="Bob")
                    count += 1

                    # Log the activity
                    await sync_to_async(BobActivity.objects.create)(
                        server=server,
                        activity_type="force_rename",
                        user_id=member.id,
                        user_name=str(member),
                        old_name=member.display_name,
                        description=f"Force renamed {member} to Bob via admin action",
                    )

                    # Update statistics
                    if self.stats:
                        await sync_to_async(self.stats.increment_renames)()

                    # Small delay to avoid rate limits
                    await asyncio.sleep(0.5)

                except discord.Forbidden as e:
                    logger.error(f"Forbidden: {e}")
                    errors += 1
                except discord.HTTPException as e:
                    logger.error(f"HTTP Error: {e}")
                    errors += 1
                except Exception as e:
                    logger.error(f"Error renaming {member}: {e}")
                    errors += 1

        result_msg = f"Force rename completed for guild {task.guild_id}: {count} renamed, {errors} errors"
        logger.info(result_msg)

        # If there were permission errors, add helpful info to task
        if errors > 0:
            error_details = f"Completed with {errors} permission/API errors. Bot may need 'Manage Nicknames' permission."
            await sync_to_async(task.mark_failed)(error_details)
        else:
            await sync_to_async(task.mark_completed)()


# Bot commands
@commands.command(name="force_bob")
@commands.has_permissions(administrator=True)
async def force_all_bob(ctx):
    """Admin command to rename all members to Bob"""
    try:
        server = await sync_to_async(DiscordServer.objects.get)(guild_id=ctx.guild.id)
        count = 0
        bot_singleton = BobBotSingle()
        bot = bot_singleton.get_bot()

        for member in ctx.guild.members:
            if not member.bot and member.nick != "Bob":
                try:
                    await member.edit(nick="Bob")
                    count += 1
                    await asyncio.sleep(1)  # Rate limit prevention
                except (discord.Forbidden, discord.HTTPException):
                    pass

        # Log activity
        await sync_to_async(BobActivity.objects.create)(
            server=server,
            activity_type="force_rename",
            description=f"Force renamed {count} members to Bob via command",
        )

        # Update statistics
        if bot and bot.stats:
            await sync_to_async(bot.stats.increment_renames)(count)

        await ctx.send(f"Renamed {count} members to Bob! 🍌")

    except DiscordServer.DoesNotExist:
        await ctx.send("Server not found in database!")


@commands.command(name="bob_stats")
async def show_stats(ctx):
    """Show bot statistics"""
    try:
        stats = await sync_to_async(BotStatistics.get_stats)()
        uptime_delta = django_timezone.now() - stats.bot_start_time
        uptime = f"{uptime_delta.days}d {uptime_delta.seconds//3600}h {(uptime_delta.seconds//60)%60}m"

        embed = discord.Embed(
            title="🍌 Bob Bot Statistics", color=discord.Color.yellow()
        )
        embed.add_field(name="Members Renamed", value=stats.total_renames, inline=True)
        embed.add_field(name="Nickname Reverts", value=stats.total_reverts, inline=True)
        embed.add_field(name="Uptime", value=uptime, inline=True)
        embed.add_field(name="Servers", value=stats.total_servers, inline=True)

        await ctx.send(embed=embed)

    except Exception as e:
        await ctx.send(f"Error retrieving statistics: {e}")


@commands.command(name="bob_info")
async def bob_info(ctx):
    """Show information about the Bob bot"""
    try:
        message_bobification = (
            await sync_to_async(BotConfiguration.get_config)(
                f"message_bobification_{ctx.guild.id}", "true"
            )
            == "true"
        )

        embed = discord.Embed(
            title="🍌 Bob Bot Information",
            description="I make everyone Bob using Django!",
            color=discord.Color.yellow(),
        )
        embed.add_field(
            name="What I do:",
            value="• Rename new members to 'Bob'\n• Prevent nickname changes\n• **Bobify all messages** 🍌\n• Track statistics in database\n• Provide web dashboard",
            inline=False,
        )
        embed.add_field(
            name="Message Bobification:",
            value=f"{'✅ Enabled' if message_bobification else '❌ Disabled'}",
            inline=True,
        )
        embed.add_field(
            name="Web Dashboard:",
            value="Visit the web interface for detailed statistics and management",
            inline=False,
        )
        embed.add_field(
            name="Example:",
            value=f"'{bobify_text('Hello World!')}' ← 'Hello World!'",
            inline=False,
        )
        await ctx.send(embed=embed)

    except Exception as e:
        logger.error(f"Error in bob_info command: {e}")
        embed = discord.Embed(
            title="🍌 Bob Bot Information",
            description="I make everyone Bob using Django!",
            color=discord.Color.yellow(),
        )
        embed.add_field(
            name="Error", value="Could not load server settings", inline=False
        )
        await ctx.send(embed=embed)


@commands.command(name="toggle_bobify")
@commands.has_permissions(administrator=True)
async def toggle_bobify(ctx):
    """Toggle message bobification for this server"""
    try:
        config_key = f"message_bobification_{ctx.guild.id}"
        current_setting = await sync_to_async(BotConfiguration.get_config)(
            config_key, "true"
        )
        new_setting = "false" if current_setting == "true" else "true"

        await sync_to_async(BotConfiguration.set_config)(
            config_key,
            new_setting,
            f"Message bobification setting for {ctx.guild.name}",
        )

        status = "enabled" if new_setting == "true" else "disabled"
        embed = discord.Embed(
            title="🍌 Message Bobification Updated",
            description=f"Message bobification has been **{status}** for this server!",
            color=(
                discord.Color.green() if new_setting == "true" else discord.Color.red()
            ),
        )

        if new_setting == "true":
            embed.add_field(
                name="Example:",
                value=f"Messages like 'Hello World!' will become '{bobify_text('Hello World!')}'",
                inline=False,
            )

        await ctx.send(embed=embed)

    except Exception as e:
        logger.error(f"Error toggling bobification: {e}")
        await ctx.send("❌ Error updating bobification setting!")


@commands.command(name="bobify_test")
async def bobify_test(ctx, *, text: str):
    """Test the bobification on some text"""
    bobified = bobify_text(text)
    embed = discord.Embed(title="🍌 Bobification Test", color=discord.Color.yellow())
    embed.add_field(name="Original:", value=f"`{text}`", inline=False)
    embed.add_field(name="Bobified:", value=f"`{bobified}`", inline=False)
    await ctx.send(embed=embed)


@commands.command(name="check_perms")
async def check_permissions(ctx):
    """Check bot permissions in current server"""
    try:
        # Get bot member in the guild
        bot_member = ctx.guild.me
        permissions = bot_member.guild_permissions

        embed = discord.Embed(
            title="🍌 Bot Permissions Check",
            description=f"Checking permissions for {ctx.guild.name}",
            color=discord.Color.blue(),
        )

        # Check critical permissions
        critical_perms = {
            "manage_nicknames": "Manage Nicknames",
            "send_messages": "Send Messages",
            "read_message_history": "Read Message History",
            "view_channel": "View Channels",
        }

        for perm_name, display_name in critical_perms.items():
            has_perm = getattr(permissions, perm_name, False)
            emoji = "✅" if has_perm else "❌"
            embed.add_field(
                name=f"{emoji} {display_name}",
                value="Granted" if has_perm else "**MISSING**",
                inline=True,
            )

        # Add bot invite link with proper permissions
        app_info = await ctx.bot.application_info()
        # Permission value for: Manage Nicknames + Send Messages + Read Message History + View Channels
        perms_value = 134218752  # This combines the permission bits

        invite_url = f"https://discord.com/oauth2/authorize?client_id={app_info.id}&permissions={perms_value}&scope=bot"

        embed.add_field(
            name="🔗 Re-invite Bot with Correct Permissions",
            value=f"[Click here to re-invite with proper permissions]({invite_url})",
            inline=False,
        )

        await ctx.send(embed=embed)

    except Exception as e:
        logger.error(f"Error checking permissions: {e}")
        await ctx.send("❌ Error checking bot permissions!")


bob_bot = BobBotSingle()
