from types import SimpleNamespace
from unittest.mock import AsyncMock, call

import discord
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from bot import commands, main, rbac
from db.models import Base, Server


@pytest.mark.asyncio
async def test_ready_syncs_global_commands_before_removing_guild_copies(monkeypatch):
    guild = discord.Object(id=123)
    main.tree.copy_global_to(guild=guild)
    sync = AsyncMock()
    monkeypatch.setattr(main.tree, "sync", sync)
    monkeypatch.setattr(type(main.client), "guilds", property(lambda self: [guild]))
    try:
        await main.on_ready()
        assert sync.await_args_list == [call(), call(guild=guild)]
        assert main.tree.get_commands(guild=guild) == []
        assert main.tree.get_command("label") is not None
    finally:
        main.tree.clear_commands(guild=guild)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value,expected",
    [
        ("0.8", 0.8),
        ("0,75", 0.75),
        ("NaN", 0.30),
        ("1e-1", 0.30),
        ("0.7,5", 0.30),
        ("1.1", 0.30),
        ("1.0000000000000000001", 0.30),
        ("0.9", 0.30),
        ("0.5 extra", 0.30),
    ],
)
async def test_slash_config_writes_only_valid_thresholds(monkeypatch, value, expected):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    monkeypatch.setenv("THRESHOLD_LOW", "0.30")
    monkeypatch.setenv("THRESHOLD_HIGH", "0.90")
    monkeypatch.setattr(rbac, "_engine", lambda url: engine)
    guild = SimpleNamespace(id=10, name="Guild", owner_id=20)
    user = SimpleNamespace(id=20, name="Admin", bot=False, roles=[])
    interaction = SimpleNamespace(
        guild=guild,
        user=user,
        response=SimpleNamespace(
            defer=AsyncMock(), is_done=lambda: False, send_message=AsyncMock()
        ),
    )
    value_option = next(p for p in main.slash_config.parameters if p.name == "value")
    assert value_option.type is discord.AppCommandOptionType.string
    await main.slash_config.callback(interaction, "threshold_low", value)
    with Session(engine) as db:
        server = db.scalar(select(Server).where(Server.guild_id == "10"))
        assert server.threshold_low == expected
        assert server.threshold_high == 0.90


def test_command_text_cannot_format_mentions_or_markdown():
    excerpt = commands._discord_excerpt("notes: **draft** @everyone", 60)
    assert r"\*\*draft\*\*" in excerpt
    assert "@everyone" not in excerpt
    mentions = main.client.allowed_mentions
    assert not (mentions.everyone or mentions.users or mentions.roles)
