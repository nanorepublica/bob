# bot/management/__init__.py
# Empty file

# bot/management/commands/__init__.py
# Empty file

# bot/management/commands/runbot.py
import asyncio
import logging
from django.core.management.base import BaseCommand
from django.conf import settings

from bob.bot_client import bob_bot

logger = logging.getLogger("bot")


class Command(BaseCommand):
    help = "Run the Discord bot"

    def add_arguments(self, parser):
        parser.add_argument(
            "--token",
            type=str,
            help="Discord bot token (overrides settings)",
        )

    def handle(self, *args, **options):
        """Handle the command"""
        self.stdout.write(self.style.SUCCESS("Starting Discord Bob Bot..."))

        # Override token if provided
        if options.get("token"):
            settings.DISCORD_TOKEN = options["token"]

        if not settings.DISCORD_TOKEN:
            self.stdout.write(
                self.style.ERROR(
                    "Discord token not found! Set DISCORD_TOKEN environment variable or use --token"
                )
            )
            return

        try:
            # Run the bot
            asyncio.run(bob_bot.start())
        except KeyboardInterrupt:
            self.stdout.write(self.style.WARNING("Bot stopped by user"))
        except Exception as e:
            self.stdout.write(self.style.ERROR(f"Error running bot: {e}"))
            logger.error(f"Error running bot: {e}")
