# ==========================================
# sub.py (サポートチケット / メッセージ送信 / ポイント)
# ==========================================
import asyncio
import io
import random
import re
import traceback
from datetime import datetime, timedelta

import discord
from discord import app_commands
from discord.ext import commands

import db
from db import JST

# --- 固定設定（サポートチケット） ---
INBOX_CATEGORY_ID = 1513901626610553043   # 問い合わせが入るカテゴリー
LOG_CHANNEL_ID = 1510042822533840936      # ログが送信されるチャンネル
RATING_CHANNEL_ID = 1510639675239432313   # 評価と改善点が届くチャンネル
ADMIN_ROLE_ID = 1510405214811852900       # 運営・管理者ロールID

# --- ポイントシステム用設定 ---
POINT_DATABASE_CHANNEL_ID = 1527164312634920980  # 旧ポイント通知チャンネル（移行コマンドでのみ使用）
WORK_ROLE_ID = 1510021467155202057
WORK_COOLDOWN_SEC = 6 * 3600   # /work のクールタイム
WORK_BAD_LUCK_RATE = 0.10      # 運が悪い確率（この場合 10〜100pt）
ADMIN_ROLE_ID_POINTS = 1510405214811852900

COLOR = discord.Color.from_rgb(255, 87, 34)


def simple_embed(description: str, title: str = None) -> discord.Embed:
    return discord.Embed(title=title, description=description, color=COLOR)


def truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


async def handle_app_error(interaction: discord.Interaction, error: Exception):
    """スラッシュコマンド共通のエラー処理"""
    original = getattr(error, "original", error)
    if isinstance(original, db.DatabaseError):
        text = "データベースに接続できません。しばらくしてからお試しください。"
    else:
        traceback.print_exception(type(original), original, original.__traceback__)
        text = "エラーが発生しました。"
    try:
        if interaction.response.is_done():
            await interaction.followup.send(text, ephemeral=True)
        else:
            await interaction.response.send_message(text, ephemeral=True)
    except Exception:
        pass


# ==========================================
# サポートチケット (Modmail) 共通関数
# ==========================================
def get_ticket_user_id(topic: str):
    if not topic:
        return None
    m = re.search(r"User ID:\s*(\d+)", topic)
    return int(m.group(1)) if m else None


def get_ticket_staff_id(topic: str):
    if not topic:
        return None
    m = re.search(r"Staff ID:\s*(\d+)", topic)
    return int(m.group(1)) if m else None


def is_staff(member) -> bool:
    if not isinstance(member, discord.Member):
        return False
    if member.guild_permissions.administrator:
        return True
    return any(r.id == ADMIN_ROLE_ID for r in member.roles)


def attachments_text(message: discord.Message) -> str:
    return "\n".join(a.url for a in message.attachments)


class FeedbackModal(discord.ui.Modal):
    def __init__(self, rating_stars: int, user_id: int):
        super().__init__(title="フィードバック")
        self.rating_stars = rating_stars
        self.user_id = user_id

    feedback_text = discord.ui.TextInput(
        label="改善点・問題点があればご記入ください",
        style=discord.TextStyle.paragraph,
        placeholder="任意",
        required=False,
        max_length=1000,
    )

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        embed = discord.Embed(title="問い合わせ評価", color=COLOR, timestamp=datetime.now(JST))
        embed.add_field(name="ユーザー", value=f"<@{self.user_id}> (`{self.user_id}`)", inline=False)
        embed.add_field(name="評価", value=f"{self.rating_stars} / 5", inline=False)
        embed.add_field(name="改善点・問題点", value=self.feedback_text.value or "記述なし", inline=False)

        rating_channel = interaction.client.get_channel(RATING_CHANNEL_ID)
        if rating_channel:
            await rating_channel.send(embed=embed)
        await interaction.followup.send("ご協力ありがとうございました。", ephemeral=True)


class StarRatingView(discord.ui.View):
    STYLES = [
        discord.ButtonStyle.secondary,
        discord.ButtonStyle.danger,
        discord.ButtonStyle.danger,
        discord.ButtonStyle.success,
        discord.ButtonStyle.success,
        discord.ButtonStyle.primary,
    ]

    def __init__(self, user_id: int):
        super().__init__(timeout=600)
        self.user_id = user_id
        for stars in range(6):
            button = discord.ui.Button(label=str(stars), style=self.STYLES[stars])
            button.callback = self._make_callback(stars)
            self.add_item(button)

    def _make_callback(self, stars: int):
        async def callback(interaction: discord.Interaction):
            for child in self.children:
                child.disabled = True
            await interaction.message.edit(view=self)
            await interaction.response.send_modal(FeedbackModal(rating_stars=stars, user_id=self.user_id))
        return callback


class SupportClaimView(discord.ui.View):
    """担当者登録ボタン（再起動後も動く永続View）"""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="担当する", style=discord.ButtonStyle.primary, custom_id="modmail_claim_ticket")
    async def claim(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not is_staff(interaction.user):
            await interaction.response.send_message("この操作は運営スタッフのみ実行できます。", ephemeral=True)
            return

        channel = interaction.channel
        user_id = get_ticket_user_id(channel.topic)
        if user_id is None:
            await interaction.response.send_message("トピックからユーザーIDが読み取れません。", ephemeral=True)
            return
        if get_ticket_staff_id(channel.topic):
            await interaction.response.send_message("このチケットは既に他のスタッフが担当しています。", ephemeral=True)
            return

        await interaction.response.defer()
        staff = interaction.user

        done_view = SupportClaimView()
        done_view.claim.label = f"担当者: {staff.display_name}"
        done_view.claim.style = discord.ButtonStyle.success
        done_view.claim.disabled = True
        await interaction.message.edit(view=done_view)

        user_name = channel.name.split("-with-")[0]
        try:
            await channel.edit(
                name=f"{user_name}-with-{staff.name.lower()}"[:100],
                topic=f"User ID: {user_id} | Staff ID: {staff.id}",
            )
        except Exception as e:
            await channel.send(f"チャンネル情報の更新に失敗しました: {e}")

        await channel.send(embed=simple_embed(f"{staff.mention} が担当者になりました。通常発言がユーザーに転送されます。"))

        try:
            user = await interaction.client.fetch_user(user_id)
            await user.send(embed=simple_embed(
                f"担当者が {staff.display_name} に決定しました。用件をそのままお話しください。"
            ))
        except Exception as e:
            await channel.send(f"ユーザーへのDM通知に失敗しました: {e}")


class Modmail(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.enabled = True
        self._locks = {}

    def _lock(self, user_id: int) -> asyncio.Lock:
        return self._locks.setdefault(user_id, asyncio.Lock())

    async def _get_category(self):
        category = self.bot.get_channel(INBOX_CATEGORY_ID)
        if category is None:
            try:
                category = await self.bot.fetch_channel(INBOX_CATEGORY_ID)
            except Exception:
                return None
        return category

    @staticmethod
    def _find_ticket(category: discord.CategoryChannel, user_id: int):
        for ch in category.text_channels:
            if get_ticket_user_id(ch.topic) == user_id:
                return ch
        return None

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return
        if isinstance(message.channel, discord.DMChannel):
            await self._handle_dm(message)
        elif isinstance(message.channel, discord.TextChannel) and message.channel.category_id == INBOX_CATEGORY_ID:
            await self._handle_staff_message(message)

    async def _handle_dm(self, message: discord.Message):
        if not self.enabled:
            await message.channel.send("現在サポート機能は一時停止中です。再開までお待ちください。")
            return

        category = await self._get_category()
        if category is None:
            await message.channel.send("現在問い合わせを受け付けできません。時間をおいて再度お試しください。")
            return
        guild = category.guild

        body = message.content or ""
        files = attachments_text(message)
        if not body and not files:
            return
        text = (body + ("\n" + files if files else "")).strip()

        async with self._lock(message.author.id):
            ticket = self._find_ticket(category, message.author.id)

            if ticket is None:
                staff_role = guild.get_role(ADMIN_ROLE_ID)
                overwrites = {
                    guild.default_role: discord.PermissionOverwrite(read_messages=False),
                    guild.me: discord.PermissionOverwrite(read_messages=True, send_messages=True),
                }
                if staff_role:
                    overwrites[staff_role] = discord.PermissionOverwrite(
                        read_messages=True, send_messages=True, manage_messages=True
                    )
                try:
                    ticket = await guild.create_text_channel(
                        name=message.author.name.lower(),
                        category=category,
                        topic=f"User ID: {message.author.id}",
                        overwrites=overwrites,
                    )
                except Exception as e:
                    await message.channel.send(f"チケットの作成に失敗しました。運営へご連絡ください。\n`{e}`")
                    return

                await message.channel.send(embed=simple_embed(
                    "サーバー運営チームにメッセージが転送されました。担当者が決定するまでしばらくお待ちください。",
                    title="問い合わせを受け付けました",
                ))

                member = guild.get_member(message.author.id)
                roles_str = (
                    ", ".join(r.mention for r in member.roles if r != guild.default_role) if member else "取得不可"
                )
                join_at = member.joined_at.astimezone(JST).strftime("%Y/%m/%d %H:%M") if member and member.joined_at else "不明"

                info = discord.Embed(title="新規問い合わせ", color=COLOR)
                info.add_field(name="ユーザー", value=f"{message.author.mention} ({message.author})", inline=True)
                info.add_field(name="ユーザーID", value=f"`{message.author.id}`", inline=True)
                info.add_field(name="サーバー参加日", value=join_at, inline=False)
                info.add_field(name="所持ロール", value=truncate(roles_str or "なし", 1024), inline=False)
                info.add_field(name="メッセージ", value=truncate(text, 1024), inline=False)
                await ticket.send(embed=info, view=SupportClaimView())
                return

        embed = discord.Embed(description=truncate(text, 4000), color=COLOR)
        embed.set_author(name=f"{message.author} (DM)", icon_url=message.author.display_avatar.url)
        await ticket.send(embed=embed)

    async def _handle_staff_message(self, message: discord.Message):
        content = message.content or ""
        # 「/」「!」始まりは転送しない
        if content.startswith(("/", "!")):
            return
        user_id = get_ticket_user_id(message.channel.topic)
        if user_id is None:
            return
        if not content and not message.attachments:
            return

        try:
            user = await self.bot.fetch_user(user_id)
        except Exception:
            await message.channel.send("ユーザー情報を取得できませんでした。")
            return

        text = (content + ("\n" + attachments_text(message) if message.attachments else "")).strip()
        embed = discord.Embed(description=truncate(text, 4000), color=COLOR)
        embed.set_author(
            name=f"ダイヤ作成所（{message.author.display_name}）",
            icon_url=message.guild.icon.url if message.guild.icon else None,
        )
        try:
            await user.send(embed=embed)
        except discord.Forbidden:
            await message.channel.send("ユーザーのDMが閉じられているため転送できませんでした。")

    @commands.command(name="supportstop")
    @commands.has_permissions(administrator=True)
    async def support_stop(self, ctx: commands.Context):
        self.enabled = False
        await ctx.send("サポート機能を一時停止しました。")

    @commands.command(name="supportstart")
    @commands.has_permissions(administrator=True)
    async def support_start(self, ctx: commands.Context):
        self.enabled = True
        await ctx.send("サポート機能を再開しました。")

    @app_commands.command(name="close", description="-")
    async def close_ticket(self, interaction: discord.Interaction, reason: str = "理由なし"):
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel) or channel.category_id != INBOX_CATEGORY_ID:
            await interaction.response.send_message("このチャンネルでは実行できません。", ephemeral=True)
            return
        if not is_staff(interaction.user):
            await interaction.response.send_message("この操作は運営スタッフのみ実行できます。", ephemeral=True)
            return
        user_id = get_ticket_user_id(channel.topic)
        if user_id is None:
            await interaction.response.send_message("トピックからユーザーIDが読み取れません。", ephemeral=True)
            return

        await interaction.response.send_message("クローズ処理中です。")

        try:
            user = await self.bot.fetch_user(user_id)
        except Exception:
            user = None

        log_lines = []
        async for msg in channel.history(limit=500, oldest_first=True):
            ts = msg.created_at.astimezone(JST).strftime("%Y-%m-%d %H:%M")
            if msg.embeds:
                for emb in msg.embeds:
                    author_name = emb.author.name if emb.author else "システム"
                    if emb.description:
                        log_lines.append(f"[{ts}] {author_name}: {emb.description}")
            elif msg.content and not msg.author.bot:
                log_lines.append(f"[{ts}] {msg.author.name}（スタッフ内部）: {msg.content}")
        full_log_text = "\n".join(log_lines)

        log_channel = self.bot.get_channel(LOG_CHANNEL_ID)
        if log_channel:
            log_embed = discord.Embed(
                title=f"チケットクローズ: {channel.name}",
                description=(
                    f"対象ユーザー: {user.mention if user else channel.name}\n"
                    f"実行者: {interaction.user.mention}\n"
                    f"理由: {reason}"
                ),
                color=COLOR,
                timestamp=datetime.now(JST),
            )
            if len(full_log_text) > 900 or len(full_log_text) == 0:
                file = discord.File(io.BytesIO(full_log_text.encode("utf-8")), filename=f"log-{channel.name}.txt")
                await log_channel.send(embed=log_embed, file=file)
            else:
                log_embed.add_field(name="やり取り", value=f"```\n{full_log_text}\n```", inline=False)
                await log_channel.send(embed=log_embed)

        if user:
            try:
                await user.send(embed=simple_embed(f"運営スタッフによりチケットが閉じられました。\n理由: {reason}", title="問い合わせクローズ"))
                await user.send(
                    embed=simple_embed("今回の対応はいかがでしたか。下のボタンから 0 〜 5 で評価してください。", title="評価のお願い"),
                    view=StarRatingView(user_id=user.id),
                )
            except Exception:
                pass

        await asyncio.sleep(2)
        await channel.delete(reason=f"チケットクローズ: {reason}")

    @app_commands.command(name="change_staff", description="-")
    async def change_staff(self, interaction: discord.Interaction):
        channel = interaction.channel
        if not isinstance(channel, discord.TextChannel) or channel.category_id != INBOX_CATEGORY_ID:
            await interaction.response.send_message("このチャンネルでは実行できません。", ephemeral=True)
            return
        if not is_staff(interaction.user):
            await interaction.response.send_message("この操作は運営スタッフのみ実行できます。", ephemeral=True)
            return
        user_id = get_ticket_user_id(channel.topic)
        if user_id is None:
            await interaction.response.send_message("トピックからユーザーIDが読み取れません。", ephemeral=True)
            return

        await interaction.response.defer()
        user_name = channel.name.split("-with-")[0]
        await channel.edit(name=user_name[:100], topic=f"User ID: {user_id}")
        await interaction.followup.send(
            embed=simple_embed("担当者をリセットしました。ボタンを押して担当を交代してください。"),
            view=SupportClaimView(),
        )


# ==========================================
# メッセージ送信コマンド (!message / !t-message)
# ==========================================
def parse_send_time(text: str):
    """『@15:30』『15:30』『@2026/11/28-15:30』をJSTのdatetimeに変換（失敗時None）"""
    text = text.strip().lstrip("@").strip()
    now = datetime.now(JST)
    try:
        if "-" in text:
            return datetime.strptime(text, "%Y/%m/%d-%H:%M").replace(tzinfo=JST)
        t = datetime.strptime(text, "%H:%M")
        target = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        return target
    except ValueError:
        return None


class Messenger(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._tasks = set()

    @commands.command(name="message")
    async def message_cmd(self, ctx: commands.Context, channel: discord.TextChannel = None, *, message: str = None):
        if not is_staff(ctx.author):
            await ctx.send("このコマンドを実行する権限がありません。")
            return
        if channel is None or not message:
            await ctx.send("使い方: `!message #チャンネル メッセージ`")
            return
        try:
            await channel.send(message)
            await ctx.send(f"{channel.mention} に送信しました。")
        except Exception as e:
            await ctx.send(f"送信に失敗しました: {e}")

    @commands.command(name="t-message")
    async def t_message_cmd(self, ctx: commands.Context, time_str: str = None, channel: discord.TextChannel = None, *, message: str = None):
        if not is_staff(ctx.author):
            await ctx.send("このコマンドを実行する権限がありません。")
            return
        usage = "使い方: `!t-message @15:30 #チャンネル メッセージ`\n日付指定: `@2026/11/28-15:30`（日本時間）"
        if time_str is None or channel is None or not message:
            await ctx.send(usage)
            return
        target = parse_send_time(time_str)
        if target is None:
            await ctx.send("時刻の形式が正しくありません。\n" + usage)
            return
        delay = (target - datetime.now(JST)).total_seconds()
        if delay <= 0:
            await ctx.send("過去の時刻は指定できません。")
            return

        await ctx.send(f"{target.strftime('%Y/%m/%d %H:%M')} (JST) に {channel.mention} へ送信します。")
        task = asyncio.create_task(self._send_later(ctx, channel, message, delay))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _send_later(self, ctx, channel, message, delay):
        await asyncio.sleep(delay)
        try:
            await channel.send(message)
            await ctx.send(f"{ctx.author.mention} 予約メッセージを {channel.mention} に送信しました。")
        except Exception as e:
            await ctx.send(f"{ctx.author.mention} 予約メッセージの送信に失敗しました: {e}")


# ==========================================
# 旧ポイント通知チャンネル -> Firebase 移行コマンド
# ==========================================
async def parse_points_channel(bot: commands.Bot):
    """旧ポイント通知チャンネルの履歴から全ユーザーのポイントを復元する"""
    channel = bot.get_channel(POINT_DATABASE_CHANNEL_ID)
    if not channel:
        channel = await bot.fetch_channel(POINT_DATABASE_CHANNEL_ID)

    users = {}
    count = 0
    async for message in channel.history(limit=None, oldest_first=True):
        if message.author.id != bot.user.id or not message.embeds:
            continue
        embed = message.embeds[0]
        if not (embed.title and "ポイント変動通知" in embed.title):
            continue

        target_field = change_field = None
        reason_field = "システムによる操作"
        for field in embed.fields:
            if field.name == "対象者ID":
                target_field = field.value
            elif field.name == "変動値":
                change_field = field.value
            elif field.name in ("理由", "使用用途（理由）"):
                reason_field = field.value
        if not (target_field and change_field):
            continue

        uid = "".join(filter(str.isdigit, target_field))
        try:
            amount = int(change_field.replace(" pt", "").replace("+", "").replace(" ", ""))
        except ValueError:
            continue

        entry = users.setdefault(uid, {"points": 0, "logs": []})
        entry["points"] += amount
        sign = "+" if amount >= 0 else ""
        ts = message.created_at.astimezone(JST).strftime("%Y-%m-%d %H:%M")
        entry["logs"].append(f"[{ts}] {sign}{amount} pt ({reason_field})")
        count += 1
    return users, count


class PointsAdmin(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="migratepoints")
    async def migrate_points(self, ctx: commands.Context, mode: str = None):
        """旧通知チャンネルの履歴から Firebase へポイントを移行する（1回だけ実行）"""
        if not any(r.id == ADMIN_ROLE_ID_POINTS for r in getattr(ctx.author, "roles", [])):
            return
        try:
            if await db.points_exist() and mode != "force":
                await ctx.send("既にFirebaseにポイントデータがあります。上書きする場合は `!migratepoints force` を実行してください。")
                return
            await ctx.send("移行を開始します。")
            users, count = await parse_points_channel(self.bot)
            saved = await db.bulk_set_points(users)
            await ctx.send(f"移行が完了しました。{count} 件の履歴から {saved} 人分を保存しました。")
        except db.DatabaseError:
            await ctx.send("データベースに接続できません。")
        except Exception as e:
            await ctx.send(f"移行に失敗しました: {e}")


async def is_owner(interaction: discord.Interaction) -> bool:
    """Botの所有者、またはサーバーの所有者か"""
    if await interaction.client.is_owner(interaction.user):
        return True
    return interaction.guild is not None and interaction.guild.owner_id == interaction.user.id


async def send_point_log(client, title: str, actor, target, amount: int, reason: str, balance: int):
    channel = client.get_channel(POINT_DATABASE_CHANNEL_ID)
    if channel is None:
        try:
            channel = await client.fetch_channel(POINT_DATABASE_CHANNEL_ID)
        except Exception:
            return
    embed = discord.Embed(title=title, color=COLOR, timestamp=datetime.now(JST))
    embed.add_field(name="実行者", value=f"{actor.mention} (`{actor.id}`)", inline=False)
    embed.add_field(name="対象者", value=f"{target.mention} (`{target.id}`)", inline=False)
    embed.add_field(name="ポイント", value=f"{amount:,} pt", inline=True)
    embed.add_field(name="残高", value=f"{balance:,} pt", inline=True)
    embed.add_field(name="理由", value=reason, inline=False)
    try:
        await channel.send(embed=embed)
    except Exception:
        pass


async def change_points_by_owner(interaction: discord.Interaction, user: discord.User, amount: int, reason, give: bool):
    if not await is_owner(interaction):
        await interaction.response.send_message("このコマンドは所有者のみ実行できます。", ephemeral=True)
        return
    if amount < 1:
        await interaction.response.send_message("1以上の数値を指定してください。", ephemeral=True)
        return
    shown = reason or "理由なし"
    label = "付与" if give else "減算"
    entry = f"{label}: {reason}" if reason else label
    new_points = await db.change_points(user.id, amount if give else -amount, entry)
    await interaction.response.send_message(embed=simple_embed(
        f"{user.mention} に {amount:,} pt を{label}しました。\n理由: {shown}\n残高: {new_points:,} pt",
        title=f"ポイント{label}",
    ))
    await send_point_log(
        interaction.client, f"ポイント{label}ログ", interaction.user, user, amount, shown, new_points
    )


# ==========================================
# ポイントシステム スラッシュコマンド
# ==========================================
def setup_points_commands(bot: commands.Bot):

    @bot.tree.command(name="work", description="-")
    async def work_command(interaction: discord.Interaction):
        if not any(role.id == WORK_ROLE_ID for role in interaction.user.roles):
            await interaction.response.send_message("このコマンドを実行する権限がありません。", ephemeral=True)
            return

        remaining = await db.reserve_cooldown(interaction.user.id, "work", WORK_COOLDOWN_SEC)
        if remaining > 0:
            total_min = (remaining + 59) // 60
            hours, minutes = divmod(total_min, 60)
            time_str = (f"{hours}時間" if hours else "") + f"{minutes}分"
            await interaction.response.send_message(f"次の仕事まであと {time_str} です。", ephemeral=True)
            return

        if random.random() < WORK_BAD_LUCK_RATE:
            earned = random.randint(10, 100)   # 運が悪いとき
        else:
            earned = random.randint(200, 300)

        new_points = await db.change_points(interaction.user.id, earned, "お仕事報酬")
        await interaction.response.send_message(embed=simple_embed(
            f"{interaction.user.mention} が仕事を完了しました。\n獲得: {earned} pt\n残高: {new_points:,} pt",
            title="仕事完了",
        ))

    @bot.tree.command(name="points", description="-")
    async def points_command(interaction: discord.Interaction, user: discord.User = None):
        target = user or interaction.user
        data = await db.get_points(target.id)
        await interaction.response.send_message(embed=simple_embed(
            f"{target.mention}: {data['points']:,} pt", title="ポイント残高"
        ))

    @bot.tree.command(name="pointlog", description="-")
    async def pointlog_command(interaction: discord.Interaction, user: discord.User = None):
        target = user or interaction.user
        data = await db.get_points(target.id)
        logs = data.get("logs", [])
        if not logs:
            await interaction.response.send_message(embed=simple_embed(f"{target.mention}: 履歴はありません。", title="ポイント履歴"))
            return

        text = "\n".join(reversed(logs[-100:]))
        if len(text) > 850:
            file = discord.File(io.BytesIO(text.encode("utf-8")), filename=f"history-{target.name}.txt")
            await interaction.response.send_message(
                embed=simple_embed(f"{target.mention}: 履歴が多いためファイルで添付します。", title="ポイント履歴"),
                file=file,
            )
        else:
            await interaction.response.send_message(embed=simple_embed(f"{target.mention}\n```\n{text}\n```", title="ポイント履歴"))

    @bot.tree.command(name="rankings", description="-")
    async def rankings_command(interaction: discord.Interaction):
        await interaction.response.defer()
        rows = [(uid, pts) for uid, pts in await db.top_points(10) if pts >= 1]
        if not rows:
            await interaction.followup.send(embed=simple_embed("1ポイント以上の所持者はいません。", title="ポイントランキング"))
            return

        lines = []
        for rank, (uid, pts) in enumerate(rows, start=1):
            name = f"ユーザー({uid})"
            try:
                user = interaction.client.get_user(int(uid)) or await interaction.client.fetch_user(int(uid))
                name = discord.utils.escape_markdown(user.display_name)
            except Exception:
                pass
            lines.append(f"{rank}. {name}: {pts:,} pt")
        await interaction.followup.send(embed=simple_embed("\n".join(lines), title="ポイントランキング"))

    @bot.tree.command(name="give_points", description="-")
    async def give_points_command(interaction: discord.Interaction, user: discord.User, amount: int, reason: str = None):
        await change_points_by_owner(interaction, user, amount, reason, give=True)

    @bot.tree.command(name="take_points", description="-")
    async def take_points_command(interaction: discord.Interaction, user: discord.User, amount: int, reason: str = None):
        await change_points_by_owner(interaction, user, amount, reason, give=False)
