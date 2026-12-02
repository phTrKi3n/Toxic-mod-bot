"""
tests/test_bot.py — khớp TC04, TC05, TC06 ở Chương V mục I.2 của báo cáo.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from bot import commands
from db.models import Appeal, Base, HardCase, Message, ModerationAction, Server, User


@pytest.fixture()
def db_url(tmp_path, monkeypatch):
    db_file = tmp_path / "bot_test.db"
    url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.delenv("RBAC_DISCORD_ONLY", raising=False)

    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        srv = Server(
            server_id=1,
            guild_id="100",
            name="Test Guild",
            threshold_low=0.30,
            threshold_high=0.90,
            is_active=True,
        )
        member = User(user_id=1, discord_id="10", username="member_user", role="member")
        mod = User(user_id=2, discord_id="20", username="mod_user", role="mod")
        labeler = User(
            user_id=3, discord_id="30", username="labeler_user", role="labeler"
        )
        admin = User(user_id=4, discord_id="40", username="admin_user", role="admin")
        session.add_all([srv, member, mod, labeler, admin])
        session.flush()

        msg1 = Message(
            message_id=501,
            server_id=1,
            user_id=1,
            content="Tin nhắn nghi vấn cần duyệt",
            language="vi",
        )
        msg2 = Message(
            message_id=502,
            server_id=1,
            user_id=1,
            content="Tin nhắn bị xoá cần khiếu nại",
            language="vi",
        )
        session.add_all([msg1, msg2])
        session.flush()

        hc = HardCase(
            hardcase_id=1,
            message_id=501,
            original_score=0.55,
            status="pending",
        )
        session.add(hc)
        session.commit()

    return url


def _make_discord_msg(
    content: str, uid: str, uname: str, role: str, guild_id: str = "100"
):
    return SimpleNamespace(
        content=content,
        guild=SimpleNamespace(id=guild_id, name="Test Guild"),
        author=SimpleNamespace(
            id=uid,
            name=uname,
            bot=False,
            roles=[SimpleNamespace(name=role)],
            send=AsyncMock(),
        ),
        channel=SimpleNamespace(send=AsyncMock(), fetch_message=AsyncMock()),
    )


@pytest.mark.asyncio
async def test_mod_can_restore_flagged_message(db_url):
    """TC04: Mod gọi /resolve <id> restore cho tin nhắn trong hàng đợi."""
    msg = _make_discord_msg(
        "/resolve 501 restore", uid="20", uname="mod_user", role="mod"
    )
    await commands.handle_command(msg)

    engine = create_engine(db_url)
    with Session(engine) as session:
        action = session.scalar(
            select(ModerationAction).where(ModerationAction.message_id == 501)
        )
        assert action is not None
        assert action.action_type == "restore"
        assert action.decided_by == 2

        hc = session.scalar(select(HardCase).where(HardCase.message_id == 501))
        assert hc is not None
        assert hc.status == "labeled"
        assert hc.corrected_label == "not_toxic"


@pytest.mark.asyncio
async def test_appeal_creates_pending_record(db_url):
    """TC05: Thành viên gửi /appeal tạo bản ghi Appeal(status='pending') cho đúng tin nhắn của mình."""
    msg = _make_discord_msg(
        "/appeal 502 Em chỉ trích dẫn câu trong phim",
        uid="10",
        uname="member_user",
        role="member",
    )
    await commands.handle_command(msg)

    engine = create_engine(db_url)
    with Session(engine) as session:
        appeal = session.scalar(select(Appeal).where(Appeal.message_id == 502))
        assert appeal is not None
        assert appeal.status == "pending"
        assert appeal.user_id == 1
        assert "trích dẫn" in appeal.reason


@pytest.mark.asyncio
async def test_member_cannot_call_resolve_command(db_url):
    """TC06: Thành viên thường gọi /resolve bị từ chối quyền."""
    msg = _make_discord_msg(
        "/resolve 501 restore", uid="10", uname="member_user", role="member"
    )
    await commands.handle_command(msg)
    msg.channel.send.assert_awaited_once_with("Bạn không có quyền sử dụng lệnh này.")


@pytest.mark.asyncio
async def test_labeler_can_label_hardcase(db_url):
    """Kiểm tra lệnh /label cho phép labeler gắn nhãn HardCase trong cùng server."""
    msg = _make_discord_msg(
        "/label 1 toxic", uid="30", uname="labeler_user", role="labeler"
    )
    await commands.handle_command(msg)

    engine = create_engine(db_url)
    with Session(engine) as session:
        hc = session.get(HardCase, 1)
        assert hc is not None
        assert hc.status == "labeled"
        assert hc.corrected_label == "toxic"
        assert hc.labeled_by == 3


@pytest.mark.asyncio
async def test_slash_command_adapter_runs_config(db_url):
    """Verify Discord Slash Command adapter updates server thresholds with ephemeral response."""
    deferred = {"done": False}

    async def _defer(*args, **kwargs):
        deferred["done"] = True

    response = SimpleNamespace(
        is_done=lambda: deferred["done"],
        defer=AsyncMock(side_effect=_defer),
        send_message=AsyncMock(),
    )
    interaction = SimpleNamespace(
        id=999999,
        guild=SimpleNamespace(id="100", name="Test Guild"),
        user=SimpleNamespace(
            id="40",
            name="admin_user",
            bot=False,
            roles=[SimpleNamespace(name="admin")],
            send=AsyncMock(),
        ),
        channel=SimpleNamespace(send=AsyncMock(), fetch_message=AsyncMock()),
        response=response,
        followup=SimpleNamespace(send=AsyncMock()),
    )

    await commands.handle_slash_command(interaction, "/config threshold_high 0.85")
    response.defer.assert_awaited_once_with(ephemeral=True)
    interaction.followup.send.assert_awaited_once()
    assert "0.85" in interaction.followup.send.await_args.args[0]

    engine = create_engine(db_url)
    with Session(engine) as session:
        srv = session.scalar(select(Server).where(Server.guild_id == "100"))
        assert srv is not None
        assert abs(srv.threshold_high - 0.85) < 1e-6


@pytest.mark.asyncio
async def test_resolve_delete_works_across_channels(db_url):
    """Admin in #chung can delete a message posted in #len-ke-hoach-phien."""
    target_discord_msg = SimpleNamespace(id=501, delete=AsyncMock())

    async def _fetch_other(mid):
        return target_discord_msg if mid == 501 else None

    async def _fetch_missing(mid):
        return None

    other_channel = SimpleNamespace(
        id=2002, fetch_message=AsyncMock(side_effect=_fetch_other)
    )
    chung_channel = SimpleNamespace(
        id=2001, send=AsyncMock(), fetch_message=AsyncMock(side_effect=_fetch_missing)
    )
    msg = SimpleNamespace(
        content="/resolve 501 delete",
        guild=SimpleNamespace(
            id="100",
            name="Test Guild",
            text_channels=[chung_channel, other_channel],
            threads=[],
        ),
        author=SimpleNamespace(
            id="40",
            name="admin_user",
            bot=False,
            roles=[SimpleNamespace(name="admin")],
            send=AsyncMock(),
        ),
        channel=chung_channel,
    )

    await commands.handle_command(msg)
    target_discord_msg.delete.assert_awaited_once()
    assert "delete" in chung_channel.send.await_args.args[0]


@pytest.mark.asyncio
async def test_approve_then_restore_reposts_once_and_queue_lists_appeals(db_url):
    """Approving an appeal on a deleted message reposts it once in public channel and marks HardCase not_toxic."""
    member_dm = SimpleNamespace(send=AsyncMock())
    public_channel = SimpleNamespace(id=3001, send=AsyncMock())

    # 1. Seed a deleted action + pending appeal for message 502
    engine = create_engine(db_url)
    with Session(engine) as session:
        session.add(
            ModerationAction(message_id=502, action_type="delete", decided_by=None)
        )
        session.add(
            Appeal(message_id=502, user_id=1, reason="Em nói đùa", status="pending")
        )
        session.commit()

    # 2. Mod runs /queue and verifies pending appeal appears alongside HardCase
    queue_msg = SimpleNamespace(
        content="/queue",
        guild=SimpleNamespace(id="100", name="Test Guild"),
        author=SimpleNamespace(
            id="20",
            name="mod_user",
            bot=False,
            roles=[SimpleNamespace(name="mod")],
            send=AsyncMock(),
        ),
        channel=SimpleNamespace(send=AsyncMock()),
    )
    await commands.handle_command(queue_msg)
    dm_queue = queue_msg.author.send.await_args.args[0]
    assert "HardCase" in dm_queue
    assert "Appeal" in dm_queue
    assert "502" in dm_queue

    # 3. Admin approves appeal via /resolve 502 approve
    approve_msg = SimpleNamespace(
        content="/resolve 502 approve",
        guild=SimpleNamespace(
            id="100",
            name="Test Guild",
            get_member=lambda uid: member_dm if str(uid) == "10" else None,
        ),
        author=SimpleNamespace(
            id="40",
            name="admin_user",
            bot=False,
            roles=[SimpleNamespace(name="admin")],
            send=AsyncMock(),
        ),
        channel=public_channel,
    )
    await commands.handle_command(approve_msg)
    assert public_channel.send.await_count == 2  # 1 restore embed + 1 confirmation
    member_dm.send.assert_awaited_once()

    # 4. Calling /resolve 502 restore afterwards does NOT duplicate the repost embed
    public_channel.send.reset_mock()
    restore_msg = SimpleNamespace(
        content="/resolve 502 restore",
        guild=approve_msg.guild,
        author=approve_msg.author,
        channel=public_channel,
    )
    await commands.handle_command(restore_msg)
    assert public_channel.send.await_count == 1

    with Session(engine) as session:
        hc = session.scalar(select(HardCase).where(HardCase.message_id == 502))
        assert hc is not None
        assert hc.corrected_label == "not_toxic"
        assert hc.status == "labeled"


@pytest.mark.asyncio
async def test_resolve_delete_notifies_author_via_dm_and_flag_includes_id(db_url):
    """Manual /resolve delete must DM author with message ID and /appeal command; flag DM includes ID."""
    from bot.actions import _flag_for_review

    member_dm = SimpleNamespace(send=AsyncMock())
    target_discord_msg = SimpleNamespace(id=501, delete=AsyncMock())
    flagged_msg = SimpleNamespace(id=1003, author=SimpleNamespace(send=AsyncMock()))

    await _flag_for_review(flagged_msg, 0.58)
    flagged_msg.author.send.assert_awaited_once()
    assert "(#1003)" in flagged_msg.author.send.await_args.args[0]

    channel = SimpleNamespace(
        id=2001,
        send=AsyncMock(),
        fetch_message=AsyncMock(return_value=target_discord_msg),
    )
    msg = SimpleNamespace(
        content="/resolve 501 delete",
        guild=SimpleNamespace(
            id="100",
            name="Test Guild",
            text_channels=[channel],
            threads=[],
            get_member=lambda uid: member_dm if str(uid) == "10" else None,
        ),
        author=SimpleNamespace(
            id="40",
            name="admin_user",
            bot=False,
            roles=[SimpleNamespace(name="admin")],
            send=AsyncMock(),
        ),
        channel=channel,
    )

    await commands.handle_command(msg)
    target_discord_msg.delete.assert_awaited_once()
    member_dm.send.assert_awaited_once()
    dm_text = member_dm.send.await_args.args[0]
    assert "#501" in dm_text
    assert "/appeal 501" in dm_text
