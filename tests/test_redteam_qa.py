"""Adversarial Red-Team QA tests: empty/sticker safety, emoji/punctuation FP guard, homoglyphs/NFKC/spoilers, message-edit bypass, queue length cap, and 64-bit ID validation."""

import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from bot import actions, commands
from bot import main as bot_main
from db.models import Appeal, Base, HardCase, Message, Server, User
from inference_service.lexicon import preprocess_text
from inference_service.model_loader import ModelManager


@pytest.fixture(scope="module")
def qa_active_mgr():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    use_mock_ci = os.getenv("MOCK_MODEL", "false").lower() in ("true", "1", "yes")
    mgr = ModelManager(use_mock=use_mock_ci)
    with Session(engine) as s:
        mgr.load_model_from_db(s)
    return mgr


@pytest.fixture(scope="module")
def qa_mock_mgr():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    mgr = ModelManager(use_mock=True)
    with Session(engine) as s:
        mgr.load_model_from_db(s)
    return mgr


@pytest.mark.asyncio
@pytest.mark.parametrize("content", ["", "   ", "\n\t", None])
async def test_empty_or_sticker_message_ignored_without_error_alert(
    monkeypatch, content
):
    """Sticker/image-only Discord messages have empty content and must not call /classify or trigger Ops alerts."""
    recorded = []
    monkeypatch.setattr(
        actions.error_tracker, "record_error", lambda detail: recorded.append(detail)
    )

    class FailingSession:
        closed = False

        def post(self, *args, **kwargs):
            raise AssertionError("HTTP inference must not be called for empty content")

    msg = SimpleNamespace(
        id=8001,
        content=content,
        author=SimpleNamespace(id="10", name="user10", bot=False, send=AsyncMock()),
    )
    cfg = SimpleNamespace(threshold_low=0.30, threshold_high=0.90)
    res = await actions.classify_and_moderate(
        msg, cfg, db_session=None, session=FailingSession()
    )

    assert res["action"] == "ignore"
    assert res["reason"] == "empty_content"
    assert recorded == []


@pytest.mark.parametrize(
    "text",
    ["...", "???", "!!!", "😂😂😂", "❤️❤️👍", "\u200b\u200c\ufeff", "123456"],
)
def test_non_alphabetic_and_benign_emoji_never_flagged(
    text, qa_mock_mgr, qa_active_mgr
):
    assert qa_mock_mgr.predict(text) < 0.30
    assert qa_active_mgr.predict(text) < 0.30


@pytest.mark.parametrize("text", ["🖕", "🖕🖕"])
def test_obscene_gesture_emoji_flagged_high(text, qa_mock_mgr, qa_active_mgr):
    assert qa_mock_mgr.predict(text) >= 0.90
    assert qa_active_mgr.predict(text) >= 0.90


@pytest.mark.parametrize(
    "evasion_text",
    [
        "ｆｕｃｋ",
        "𝐟𝐮𝐜𝐤 𝐲𝐨𝐮",
        "𝗱𝗺𝗺",
        "𝗻𝗶𝗴𝗴𝗲𝗿",
        "сс",
        "fuсk",
        "nіgga",
        "c||c",
        "f||u||c||k",
        "||dam nigg e||",
    ],
)
def test_unicode_homoglyph_nfkc_and_spoiler_evasion_detected(
    evasion_text, qa_mock_mgr, qa_active_mgr
):
    norm = preprocess_text(evasion_text)
    assert any(ch.isalpha() for ch in norm)
    assert qa_mock_mgr.predict(evasion_text) >= 0.90
    assert qa_active_mgr.predict(evasion_text) >= 0.90


@pytest.mark.asyncio
async def test_on_message_edit_catches_edit_to_swear_and_updates_db(
    tmp_path, monkeypatch
):
    """Editing an initially clean message into profanity must trigger moderation and update Message.content."""
    db_file = tmp_path / "edit_test.db"
    url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)

    engine = create_engine(url)
    Base.metadata.create_all(engine)

    author = SimpleNamespace(
        id="10",
        name="member_user",
        bot=False,
        roles=[SimpleNamespace(name="member")],
        send=AsyncMock(),
    )
    guild = SimpleNamespace(id="100", name="Test Guild")
    channel = SimpleNamespace(id="200")

    before_msg = SimpleNamespace(
        id=7070,
        content="chào bạn",
        guild=guild,
        channel=channel,
        author=author,
        delete=AsyncMock(),
    )
    after_msg = SimpleNamespace(
        id=7070,
        content="địt mẹ mày",
        guild=guild,
        channel=channel,
        author=author,
        delete=AsyncMock(),
    )

    class ScoreByTextResponse:
        status = 200

        def __init__(self, score: float):
            self._score = score

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def json(self):
            return {"score": self._score, "model_version_id": 1}

    class ScoreByTextSession:
        closed = False

        def post(self, url, json=None, timeout=None):
            txt = (json or {}).get("text", "")
            return ScoreByTextResponse(0.99 if "địt" in txt else 0.01)

        async def close(self):
            self.closed = True

    with Session(engine) as db:
        cfg = Server(
            guild_id="100", name="Test Guild", threshold_low=0.30, threshold_high=0.90
        )
        r1 = await actions.classify_and_moderate(
            before_msg, cfg, db_session=db, session=ScoreByTextSession()
        )
        assert r1["action"] == "ignore"
        before_msg.delete.assert_not_awaited()

    # Simulate Discord on_message_edit firing classify_and_act
    acted = []

    async def _fake_classify_and_act(msg):
        acted.append(msg.id)
        with Session(engine) as db:
            cfg2 = Server(
                guild_id="100",
                name="Test Guild",
                threshold_low=0.30,
                threshold_high=0.90,
            )
            await actions.classify_and_moderate(
                msg, cfg2, db_session=db, session=ScoreByTextSession()
            )

    monkeypatch.setattr(actions, "classify_and_act", _fake_classify_and_act)

    # Same content (link unfurl) must not re-run
    await bot_main.on_message_edit(before_msg, before_msg)
    assert acted == []

    # Toxic edit must trigger moderation, delete message, and overwrite stored content
    await bot_main.on_message_edit(before_msg, after_msg)
    assert acted == [7070]
    after_msg.delete.assert_awaited_once()

    with Session(engine) as db:
        row = db.get(Message, 7070)
        assert row is not None
        assert row.content == "địt mẹ mày"


@pytest.mark.asyncio
async def test_queue_caps_output_under_discord_2000_char_limit_and_rejects_int64_overflow(
    tmp_path, monkeypatch
):
    db_file = tmp_path / "qa_limits.db"
    url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.delenv("RBAC_DISCORD_ONLY", raising=False)

    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        srv = Server(server_id=1, guild_id="100", name="Test Guild", is_active=True)
        member = User(user_id=1, discord_id="10", username="member", role="member")
        mod = User(user_id=2, discord_id="20", username="mod", role="mod")
        session.add_all([srv, member, mod])
        session.flush()

        for i in range(1, 36):
            mid = 10000 + i
            session.add(
                Message(
                    message_id=mid,
                    server_id=1,
                    user_id=1,
                    content=f"Tin nhắn nghi vấn rất dài số {i} để kiểm tra giới hạn 2000 ký tự",
                    language="vi",
                )
            )
            session.flush()
            session.add(
                HardCase(
                    hardcase_id=i,
                    message_id=mid,
                    original_score=0.55,
                    status="pending",
                )
            )
            if i <= 15:
                session.add(
                    Appeal(
                        appeal_id=i,
                        message_id=mid,
                        user_id=1,
                        reason=f"Lý do khiếu nại dài số {i} từ thành viên bị đánh dấu nhầm",
                        status="pending",
                    )
                )
        session.commit()

    # 1. /queue must stay strictly < 2000 characters
    mod_msg = SimpleNamespace(
        content="/queue",
        guild=SimpleNamespace(id="100", name="Test Guild"),
        author=SimpleNamespace(
            id="20",
            name="mod",
            bot=False,
            roles=[SimpleNamespace(name="mod")],
            send=AsyncMock(),
        ),
        channel=SimpleNamespace(send=AsyncMock()),
    )
    await commands.handle_command(mod_msg)
    sent_dm = mod_msg.author.send.await_args.args[0]
    assert len(sent_dm) <= 1950
    assert "tổng 35" in sent_dm

    # 2. >64-bit / negative IDs must return clean validation error, not DB crash
    bad_commands = [
        (
            "/appeal 999999999999999999999999999999 test",
            "member",
            "message_id không hợp lệ.",
        ),
        ("/appeal -5 test", "member", "message_id không hợp lệ."),
        (
            "/resolve 999999999999999999999999999999 delete",
            "mod",
            "message_id không hợp lệ.",
        ),
        (
            "/label 999999999999999999999999999999 toxic",
            "mod",
            "hardcase_id không hợp lệ.",
        ),
    ]
    for cmd_text, role, expected_err in bad_commands:
        uid = "10" if role == "member" else "20"
        req = SimpleNamespace(
            content=cmd_text,
            guild=SimpleNamespace(id="100", name="Test Guild"),
            author=SimpleNamespace(
                id=uid,
                name=role,
                bot=False,
                roles=[SimpleNamespace(name=role)],
                send=AsyncMock(),
            ),
            channel=SimpleNamespace(send=AsyncMock()),
        )
        await commands.handle_command(req)
        assert req.channel.send.await_args.args[0] == expected_err
