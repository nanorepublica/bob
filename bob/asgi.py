# discord_bob_bot/asgi.py
import os
import django
from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "bob.settings")
django.setup()

from bob.bot_client import bob_bot

django_asgi_app = get_asgi_application()


async def application(scope, receive, send):
    """
    ASGI application that handles both HTTP and the Discord bot
    """
    if scope["type"] == "http":
        await django_asgi_app(scope, receive, send)
    elif scope["type"] == "lifespan":
        # Handle lifespan events
        message = await receive()
        if message["type"] == "lifespan.startup":
            # Start Discord bot on startup
            await bob_bot.start()
            await send({"type": "lifespan.startup.complete"})
        elif message["type"] == "lifespan.shutdown":
            # Clean shutdown
            await send({"type": "lifespan.shutdown.complete"})
    else:
        # Unknown scope type
        raise ValueError(f'Unknown scope type: {scope["type"]}')
