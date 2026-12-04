"""
bot/commands.py — Prefix & Slash command handlers with guild-scoped RBAC.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

import aiohttp
from sqlalchemy import select, update
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    import discord
else:
    try:
        import discord
    except ImportError:
        discord = None
from bot import rbac
from bot.actions import INFERENCE_URL, get_message_channel_id, sync_discord_context
from db.models import (
    Appeal,
    Classification,
    HardCase,
    Message,
    ModerationAction,
    Server,
    User,
)

logger = logging.getLogger("bot.commands")
_MAX_INT64 = (1 << 63) - 1


def _parse_positive_id(raw: str) -> int | None:
    if not re.fullmatch(r"[0-9]{1,19}", raw):
        return None
    val = int(raw)
    return val if 1 <= val <= _MAX_INT64 else None


def _discord_excerpt(text: str, limit: int) -> str:
    text = text[:limit]
    if discord is None:
        return text
    return discord.utils.escape_markdown(
        discord.utils.escape_mentions(text), ignore_links=False
    )[:limit]


def has_role(message: discord.Message, allowed_roles: set[str]) -> bool:
    """Check whether the command author has one of the allowed roles."""
    if getattr(message, "guild", None) is None:
        return False
    if getattr(message.author, "bot", False):
        return False

    user_roles = {role.name.lower() for role in getattr(message.author, "roles", [])}

    return bool(user_roles & allowed_roles)


def _sync_if_db_configured(message: discord.Message) -> None:
    url = os.getenv("DATABASE_URL")
    if not url:
        return
    try:
        with Session(rbac._engine(url)) as db:
            sync_discord_context(message, db)
            db.commit()
    except Exception:
        pass


def is_mod_or_admin(message: discord.Message) -> bool:
    return rbac.allowed(message, "queue")


def is_admin(message: discord.Message) -> bool:
    return rbac.allowed(message, "config")


def _can_label(message: discord.Message) -> bool:
    return rbac.allowed(message, "label")


async def handle_command(message: discord.Message) -> None:
    text = message.content.strip()
    command = text.split(maxsplit=1)[0] if text else ""

    if command in ("/appeal", "/queue", "/resolve", "/config", "/label"):
        _sync_if_db_configured(message)

    if command == "/appeal":
        await _handle_appeal(message)
    elif command == "/queue":
        await _handle_queue(message)
    elif command == "/resolve":
        await _handle_resolve(message)
    elif command == "/config":
        await _handle_config(message)
    elif command == "/label":
        await _handle_label(message)
    else:
        await message.channel.send("Lệnh không tồn tại.")


async def _handle_appeal(message: discord.Message) -> None:
    if not rbac.allowed(message, "appeal"):
        await message.channel.send(rbac.DENIED)
        return

    parts = message.content.strip().split(maxsplit=2)
    if len(parts) < 3:
        await message.channel.send("Cú pháp: /appeal <message_id> <lý do>")
        return

    target_message_id = _parse_positive_id(parts[1])
    if target_message_id is None:
        await message.channel.send("message_id không hợp lệ.")
        return

    reason = parts[2].strip()
    if not 1 <= len(reason) <= 1000 or "\x00" in reason:
        await message.channel.send("Lý do phải có từ 1 đến 1000 ký tự hợp lệ.")
        return
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        await message.channel.send("Lỗi cấu hình CSDL.")
        return

    try:
        engine = rbac._engine(database_url)
        with Session(engine) as session:
            _, user = sync_discord_context(message, session)
            target_msg = rbac.owned_appeal_target(
                session, message.guild.id, message.author.id, target_message_id
            )
            if target_msg is None or user is None:
                await message.channel.send(
                    "Không tìm thấy tin nhắn của bạn trong server này để khiếu nại."
                )
                return

            existing = session.scalar(
                select(Appeal).where(Appeal.message_id == target_message_id)
            )
            if existing is not None:
                await message.channel.send(
                    "Tin nhắn này đã được gửi khiếu nại trước đó."
                )
                return

            appeal = Appeal(
                message_id=target_message_id,
                user_id=user.user_id,
                reason=reason,
                status="pending",
            )
            session.add(appeal)
            session.commit()
            await message.channel.send(
                f"Đã gửi khiếu nại cho tin nhắn #{target_message_id} thành công."
            )
    except Exception:
        logger.error("Command /appeal failed", exc_info=True)
        await message.channel.send(
            "Đã xảy ra lỗi hệ thống khi xử lý lệnh. Vui lòng thử lại sau."
        )


async def _send_private_or_channel(message: discord.Message, content: str) -> None:
    if isinstance(message, _InteractionMessageAdapter):
        await message.channel.send(content)
        return
    author_send = getattr(getattr(message, "author", None), "send", None)
    if callable(author_send):
        try:
            await author_send(content)
            await message.channel.send(
                "Đã gửi danh sách hàng đợi qua tin nhắn riêng (DM)."
            )
            return
        except Exception:
            logger.warning(
                "Failed to DM queue list to moderator; withholding from public channel"
            )
    await message.channel.send(
        "Không thể gửi danh sách hàng đợi vì bạn đang tắt tin nhắn riêng (DM). Vui lòng bật DM hoặc dùng Slash Command /queue."
    )


async def _handle_queue(message: discord.Message) -> None:
    if not is_mod_or_admin(message):
        await message.channel.send("Bạn không có quyền sử dụng lệnh này.")
        return

    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        await message.channel.send("Lỗi cấu hình CSDL.")
        return

    try:
        engine = rbac._engine(database_url)
        with Session(engine) as session:
            hc_rows = session.execute(
                select(HardCase, Message)
                .join(Message, HardCase.message_id == Message.message_id)
                .join(Server, Message.server_id == Server.server_id)
                .where(
                    HardCase.status == "pending",
                    Server.guild_id == str(message.guild.id),
                    Server.is_active.is_(True),
                )
            ).all()
            appeal_rows = session.execute(
                select(Appeal, Message)
                .join(Message, Appeal.message_id == Message.message_id)
                .join(Server, Message.server_id == Server.server_id)
                .where(
                    Appeal.status == "pending",
                    Server.guild_id == str(message.guild.id),
                    Server.is_active.is_(True),
                )
            ).all()

            if not hc_rows and not appeal_rows:
                await message.channel.send(
                    "Hàng đợi rỗng, không có trường hợp nghi vấn nào."
                )
                return

            lines = []
            max_hc = 15
            max_ap = 10
            if hc_rows:
                lines.append(
                    f"**Danh sách hàng đợi HardCase (pending, tổng {len(hc_rows)}):**"
                )
                for hc, msg_row in hc_rows[:max_hc]:
                    snippet = _discord_excerpt(" ".join(msg_row.content.split()), 60)
                    lines.append(
                        f"- ID: {hc.hardcase_id} | Message ID: {hc.message_id} | Score: {hc.original_score:.2f} | Nội dung: {snippet}"
                    )
                if len(hc_rows) > max_hc:
                    lines.append(
                        f"... và {len(hc_rows) - max_hc} HardCase đang chờ khác."
                    )
            if appeal_rows:
                lines.append(
                    f"**Danh sách khiếu nại Appeal (pending, tổng {len(appeal_rows)}):**"
                )
                for ap, msg_row in appeal_rows[:max_ap]:
                    snippet = _discord_excerpt(" ".join(msg_row.content.split()), 60)
                    reason = _discord_excerpt(" ".join(ap.reason.split()), 60)
                    lines.append(
                        f"- Appeal #{ap.appeal_id} | Message ID: {ap.message_id} | Lý do: {reason} | Nội dung: {snippet}"
                    )
                if len(appeal_rows) > max_ap:
                    lines.append(
                        f"... và {len(appeal_rows) - max_ap} khiếu nại đang chờ khác."
                    )
            output = "\n".join(lines)
            if len(output) > 1950:
                output = (
                    output[:1900].rstrip()
                    + "\n... (đã rút gọn do giới hạn Discord 2000 ký tự)"
                )
            await _send_private_or_channel(message, output)
    except Exception:
        logger.error("Command /queue failed", exc_info=True)
        await message.channel.send(
            "Đã xảy ra lỗi hệ thống khi xử lý lệnh. Vui lòng thử lại sau."
        )


async def _find_discord_message_in_guild(message, target_message_id: int):
    """Locate a Discord message across the cached source channel, invoking channel, or guild channels."""
    candidates = []
    guild = getattr(message, "guild", None)
    cached_cid = get_message_channel_id(target_message_id)
    if guild is not None and cached_cid is not None:
        get_ch = getattr(guild, "get_channel", None)
        get_th = getattr(guild, "get_thread", None)
        ch = get_ch(cached_cid) if callable(get_ch) else None
        if ch is None and callable(get_th):
            ch = get_th(cached_cid)
        if ch is not None:
            candidates.append(ch)

    if getattr(message, "channel", None) is not None:
        candidates.append(message.channel)

    if guild is not None:
        candidates.extend(getattr(guild, "text_channels", ()) or ())
        candidates.extend(getattr(guild, "threads", ()) or ())

    seen = set()
    for ch in candidates:
        key = getattr(ch, "id", None) or id(ch)
        if key in seen:
            continue
        seen.add(key)
        fetch_msg = getattr(ch, "fetch_message", None)
        if not callable(fetch_msg):
            continue
        try:
            discord_msg = await fetch_msg(target_message_id)
            if discord_msg is not None:
                return discord_msg
        except Exception as err:
            if type(err).__name__ == "Forbidden":
                logger.warning(
                    f"Missing permission to fetch message {target_message_id} in channel {key}"
                )
    return None


def _get_public_target_channel(message, target_message_id: int):
    guild = getattr(message, "guild", None)
    cached_cid = get_message_channel_id(target_message_id)
    if guild is not None and cached_cid is not None:
        get_ch = getattr(guild, "get_channel", None)
        get_th = getattr(guild, "get_thread", None)
        ch = get_ch(cached_cid) if callable(get_ch) else None
        if ch is None and callable(get_th):
            ch = get_th(cached_cid)
        if ch is not None:
            return ch

    invoking = getattr(message, "channel", None)
    if (
        isinstance(invoking, _InteractionChannelAdapter)
        and invoking._raw_channel is not None
    ):
        return invoking._raw_channel
    return invoking


async def _notify_appeal_author(message, author_user: User | None, text: str) -> None:
    if author_user is None:
        return
    guild = getattr(message, "guild", None)
    if guild is None:
        return
    try:
        uid = int(author_user.discord_id)
    except (TypeError, ValueError):
        return
    member = None
    get_member = getattr(guild, "get_member", None)
    if callable(get_member):
        member = get_member(uid)
    if member is None:
        fetch_member = getattr(guild, "fetch_member", None)
        if callable(fetch_member):
            try:
                member = await fetch_member(uid)
            except Exception:
                member = None
    send_dm = getattr(member, "send", None)
    if callable(send_dm):
        try:
            await send_dm(text)
        except Exception:
            pass


async def _repost_restored_message(
    message, target_msg: Message, author_user: User | None
) -> bool:
    """Repost a deleted message's original content in a safe bot Embed and DM its author."""
    public_ch = _get_public_target_channel(message, target_msg.message_id)
    author_label = (
        author_user.username if author_user else f"User #{target_msg.user_id}"
    )
    reposted = False
    send_fn = getattr(public_ch, "send", None)
    if callable(send_fn):
        try:
            if discord is not None and hasattr(discord, "Embed"):
                embed = discord.Embed(
                    title="🔄 Tin nhắn đã được khôi phục sau khiếu nại",
                    description=_discord_excerpt(target_msg.content or "", 4000),
                    color=discord.Color.green(),
                )
                embed.set_footer(
                    text=f"Tác giả: {author_label} • Tin nhắn gốc #{target_msg.message_id}"
                )
                author_mention = (
                    f"<@{author_user.discord_id}>"
                    if author_user
                    else _discord_excerpt(author_label, 100)
                )
                await send_fn(
                    content=f"Tin nhắn của {author_mention} đã được duyệt khôi phục:",
                    embed=embed,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            else:
                await send_fn(
                    f"🔄 Khôi phục tin nhắn của {author_label}: {target_msg.content}"
                )
            reposted = True
        except Exception:
            logger.warning(
                f"Could not repost restored message #{target_msg.message_id}",
                exc_info=True,
            )

    await _notify_appeal_author(
        message,
        author_user,
        f"✅ Khiếu nại cho tin nhắn #{target_msg.message_id} của bạn đã được chấp nhận và khôi phục.",
    )
    return reposted


def _mark_hardcase_not_toxic(
    session: Session, target_message_id: int, reviewer_user_id: int | None
) -> None:
    hc = session.scalar(
        select(HardCase).where(HardCase.message_id == target_message_id)
    )
    if hc is not None:
        hc.corrected_label = "not_toxic"
        hc.labeled_by = reviewer_user_id
        hc.status = "labeled"
        return
    cls = session.scalar(
        select(Classification).where(Classification.message_id == target_message_id)
    )
    session.add(
        HardCase(
            message_id=target_message_id,
            original_score=cls.score if cls is not None else 0.90,
            corrected_label="not_toxic",
            labeled_by=reviewer_user_id,
            status="labeled",
        )
    )


async def _handle_resolve(message: discord.Message) -> None:
    if not is_mod_or_admin(message):
        await message.channel.send("Bạn không có quyền sử dụng lệnh này.")
        return

    parts = message.content.strip().split(maxsplit=2)
    if len(parts) < 3:
        await message.channel.send(
            "Cú pháp: /resolve <message_id> <delete|keep|restore|approve|reject>"
        )
        return

    target_message_id = _parse_positive_id(parts[1])
    if target_message_id is None:
        await message.channel.send("message_id không hợp lệ.")
        return

    action = parts[2].lower()
    if action not in ("delete", "keep", "restore", "approve", "reject"):
        await message.channel.send(
            "Hành động không hợp lệ. Chọn một trong: delete, keep, restore, approve, reject."
        )
        return

    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        await message.channel.send("Lỗi cấu hình CSDL.")
        return

    try:
        engine = rbac._engine(database_url)
        with Session(engine) as session:
            _, user = sync_discord_context(message, session)
            user_id = user.user_id if user else None

            target_msg = rbac.scoped_message(
                session, message.guild.id, target_message_id
            )
            if target_msg is None:
                await message.channel.send("Không tìm thấy tin nhắn thuộc server này.")
                return

            author_user = session.get(User, target_msg.user_id)
            was_deleted = (
                session.scalar(
                    select(ModerationAction).where(
                        ModerationAction.message_id == target_message_id,
                        ModerationAction.action_type == "delete",
                    )
                )
                is not None
            )
            already_restored = (
                session.scalar(
                    select(ModerationAction).where(
                        ModerationAction.message_id == target_message_id,
                        ModerationAction.action_type == "restore",
                    )
                )
                is not None
            )

            if action in ("approve", "reject"):
                appeal = session.scalar(
                    select(Appeal).where(Appeal.message_id == target_message_id)
                )
                if appeal is None:
                    await message.channel.send(
                        "Không tìm thấy khiếu nại cho tin nhắn này."
                    )
                    return

                new_status = "approved" if action == "approve" else "rejected"
                appeal.status = new_status
                appeal.resolved_by = user_id
                appeal.resolved_at = datetime.utcnow()

                if action == "approve":
                    session.add(
                        ModerationAction(
                            message_id=target_message_id,
                            action_type="restore",
                            decided_by=user_id,
                            decided_at=datetime.utcnow(),
                        )
                    )
                    _mark_hardcase_not_toxic(session, target_message_id, user_id)

                session.commit()
                if action == "approve" and was_deleted and not already_restored:
                    await _repost_restored_message(message, target_msg, author_user)
                elif action == "reject":
                    await _notify_appeal_author(
                        message,
                        author_user,
                        f"Khiếu nại cho tin nhắn #{target_message_id} của bạn đã bị từ chối.",
                    )

                await message.channel.send(
                    f"Đã cập nhật Appeal cho tin nhắn #{target_message_id} thành {new_status}."
                )
            else:
                db_action_type = "flag" if action == "keep" else action
                mod_action = ModerationAction(
                    message_id=target_message_id,
                    action_type=db_action_type,
                    decided_by=user_id,
                    decided_at=datetime.utcnow(),
                )
                session.add(mod_action)

                hc = session.scalar(
                    select(HardCase).where(
                        HardCase.message_id == target_message_id,
                        HardCase.status == "pending",
                    )
                )
                if hc is not None:
                    hc.corrected_label = (
                        "toxic" if action in ("delete", "keep") else "not_toxic"
                    )
                    hc.labeled_by = user_id
                    hc.status = "labeled"

                if action == "restore":
                    pending_appeal = session.scalar(
                        select(Appeal).where(
                            Appeal.message_id == target_message_id,
                            Appeal.status == "pending",
                        )
                    )
                    if pending_appeal is not None:
                        pending_appeal.status = "approved"
                        pending_appeal.resolved_by = user_id
                        pending_appeal.resolved_at = datetime.utcnow()

                if action == "delete":
                    discord_msg = await _find_discord_message_in_guild(
                        message, target_message_id
                    )
                    if discord_msg is not None:
                        try:
                            await discord_msg.delete()
                        except Exception as del_err:
                            if type(del_err).__name__ == "Forbidden":
                                logger.warning(
                                    f"Missing 'Manage Messages' permission to delete message {target_message_id}"
                                )

                session.commit()
                if action == "restore" and was_deleted and not already_restored:
                    await _repost_restored_message(message, target_msg, author_user)
                elif action == "delete" and not was_deleted:
                    await _notify_appeal_author(
                        message,
                        author_user,
                        f"⚠️ Tin nhắn của bạn (#{target_message_id}) đã bị xóa sau khi đội ngũ kiểm duyệt xem xét. "
                        f"Bạn có thể khiếu nại bằng lệnh `/appeal {target_message_id} <lý do>`.",
                    )

                await message.channel.send(
                    f"Đã ghi nhận ModerationAction '{action}' cho tin nhắn #{target_message_id}."
                )
    except Exception:
        logger.error("Command /resolve failed", exc_info=True)
        await message.channel.send(
            "Đã xảy ra lỗi hệ thống khi xử lý lệnh. Vui lòng thử lại sau."
        )


async def _handle_label(message: discord.Message) -> None:
    if not _can_label(message):
        await message.channel.send(rbac.DENIED)
        return

    parts = message.content.strip().split(maxsplit=2)
    if len(parts) < 3:
        await message.channel.send("Cú pháp: /label <hardcase_id> <toxic|not_toxic>")
        return

    hardcase_id = _parse_positive_id(parts[1])
    if hardcase_id is None:
        await message.channel.send("hardcase_id không hợp lệ.")
        return

    label_val = parts[2].lower()
    if label_val not in ("toxic", "not_toxic"):
        await message.channel.send("Nhãn không hợp lệ. Chọn: toxic hoặc not_toxic.")
        return

    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        await message.channel.send("Lỗi cấu hình CSDL.")
        return

    try:
        engine = rbac._engine(database_url)
        with Session(engine) as session:
            _, user = sync_discord_context(message, session)
            hc = rbac.scoped_hardcase(session, message.guild.id, hardcase_id)
            if hc is None:
                await message.channel.send("Không tìm thấy HardCase thuộc server này.")
                return

            hc.corrected_label = label_val
            hc.labeled_by = user.user_id if user else None
            hc.status = "labeled"
            session.commit()
            await message.channel.send(
                f"Đã gắn nhãn '{label_val}' cho HardCase #{hardcase_id}. "
                "Phản hồi đã được lưu để fine-tune theo lô khi được cấp phép."
            )
    except Exception:
        logger.error("Command /label failed", exc_info=True)
        await message.channel.send(
            "Đã xảy ra lỗi hệ thống khi xử lý lệnh. Vui lòng thử lại sau."
        )


async def _handle_config(message: discord.Message) -> None:
    if not is_admin(message):
        await message.channel.send("Bạn không có quyền sử dụng lệnh này.")
        return

    parts = message.content.strip().split(maxsplit=2)
    if len(parts) < 3:
        await message.channel.send(
            "Cú pháp: /config <threshold_low|threshold_high> <giá trị>"
        )
        return

    param_name = parts[1].lower()
    if param_name not in ("threshold_low", "threshold_high"):
        await message.channel.send(
            "Chỉ hỗ trợ cấu hình: threshold_low hoặc threshold_high."
        )
        return

    raw = parts[2].strip()
    if len(raw) > 32 or not re.fullmatch(r"[0-9]+(?:[.,][0-9]+)?", raw):
        await message.channel.send("Nhập ngưỡng dạng số thập phân, ví dụ 0.8 hoặc 0,8.")
        return
    decimal_value = Decimal(raw.replace(",", "."))

    if not (0 <= decimal_value <= 1):
        await message.channel.send("Giá trị ngưỡng phải nằm trong khoảng 0.0 đến 1.0.")
        return
    param_value = float(decimal_value)

    if not message.guild:
        await message.channel.send("Lệnh cấu hình chỉ dùng được trong server (guild).")
        return

    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        await message.channel.send("Lỗi cấu hình CSDL.")
        return

    try:
        engine = rbac._engine(database_url)
        with Session(engine) as session:
            srv, _ = sync_discord_context(message, session)
            if srv is None:
                await message.channel.send("Không thể khởi tạo cấu hình server.")
                return

            valid_order = (
                Server.threshold_high > param_value
                if param_name == "threshold_low"
                else Server.threshold_low < param_value
            )
            result = session.execute(
                update(Server)
                .where(Server.server_id == srv.server_id, valid_order)
                .values({param_name: param_value})
            )
            if result.rowcount != 1:
                await message.channel.send(
                    "Ngưỡng không hợp lệ: threshold_low phải nhỏ hơn threshold_high."
                )
                return

            session.commit()
            await message.channel.send(
                f"Đã cập nhật {param_name} = {param_value} cho server."
            )
    except Exception:
        logger.error("Command /config failed", exc_info=True)
        await message.channel.send(
            "Đã xảy ra lỗi hệ thống khi xử lý lệnh. Vui lòng thử lại sau."
        )


class _InteractionChannelAdapter:
    def __init__(self, interaction):
        self._interaction = interaction
        self._raw_channel = getattr(interaction, "channel", None)

    async def send(self, content: str) -> None:
        resp = getattr(self._interaction, "response", None)
        if resp is not None and not resp.is_done():
            await resp.send_message(content, ephemeral=True)
            return
        followup = getattr(self._interaction, "followup", None)
        if followup is not None:
            await followup.send(content, ephemeral=True)
        elif self._raw_channel is not None:
            await self._raw_channel.send(content)

    async def fetch_message(self, message_id: int):
        if self._raw_channel is not None and hasattr(
            self._raw_channel, "fetch_message"
        ):
            return await self._raw_channel.fetch_message(message_id)
        return None


class _InteractionMessageAdapter:
    def __init__(self, interaction, content: str):
        self.content = content
        self.guild = getattr(interaction, "guild", None)
        self.author = getattr(interaction, "user", None)
        self.channel = _InteractionChannelAdapter(interaction)
        self.id = getattr(interaction, "id", 0)


async def handle_slash_command(interaction, command_line: str) -> None:
    """Adapt a Discord Interaction into a prefix command message and run RBAC + business logic."""
    resp = getattr(interaction, "response", None)
    if (
        resp is not None
        and callable(getattr(resp, "defer", None))
        and not resp.is_done()
    ):
        await resp.defer(ephemeral=True)
    msg = _InteractionMessageAdapter(interaction, command_line)
    await handle_command(msg)


async def handle_status_slash(interaction) -> None:
    """Report active model health, server moderation thresholds, and caller RBAC role."""
    resp = getattr(interaction, "response", None)
    if (
        resp is not None
        and callable(getattr(resp, "defer", None))
        and not resp.is_done()
    ):
        await resp.defer(ephemeral=True)

    adapter = _InteractionMessageAdapter(interaction, "/status")
    role = rbac._discord_role(adapter) or "guest"
    low = float(os.getenv("THRESHOLD_LOW", "0.30"))
    high = float(os.getenv("THRESHOLD_HIGH", "0.90"))

    database_url = os.getenv("DATABASE_URL")
    guild = getattr(interaction, "guild", None)
    if database_url and guild is not None:
        try:
            with Session(rbac._engine(database_url)) as db:
                srv = db.scalar(select(Server).where(Server.guild_id == str(guild.id)))
                if srv is not None:
                    low = srv.threshold_low
                    high = srv.threshold_high
        except Exception:
            pass

    health_url = INFERENCE_URL.rsplit("/classify", 1)[0] + "/health"
    model_status = "unreachable"
    try:
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=2.0)
        ) as session:
            async with session.get(health_url) as r:
                if r.status == 200:
                    data = await r.json()
                    model_status = f"{data.get('status', 'healthy')} ({data.get('version_tag', 'unknown')})"
                else:
                    model_status = f"http_{r.status}"
    except Exception:
        pass

    await adapter.channel.send(
        f"**Toxic-Mod-Bot Status**\n"
        f"- Inference Service: `{model_status}`\n"
        f"- Server Thresholds: `low={low:.2f}`, `high={high:.2f}`\n"
        f"- Your Role: `{role}`"
    )
