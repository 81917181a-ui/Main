import os
import threading
import time

import discord
import requests
from discord.ext import commands

import airline
import sub

# ==========================================
# Flask (Render / UptimeRobot 等の死活監視用)
# ==========================================
try:
    from flask import Flask
except ModuleNotFoundError:
    class Flask:
        def __init__(self, name):
            self.name = name

        def route(self, path):
            def decorator(func):
                return func
            return decorator

        def run(self, *args, **kwargs):
            pass
    print("警告: flask がインストールされていないため、ダミーを使用します。")

app = Flask(__name__)


@app.route("/")
def home():
    return "Bot is running"


@app.route("/health")
def health():
    return "OK", 200


def run_flask():
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)


def self_ping():
    """10分ごとに自分を叩いてRenderのスリープを防ぐ"""
    url = "https://koushiki.onrender.com/health"
    while True:
        try:
            time.sleep(600)
            response = requests.get(url, timeout=30)
            print(f"Self-ping sent! Status: {response.status_code}")
        except Exception as e:
            print(f"Self-ping failed: {e}")


threading.Thread(target=run_flask, daemon=True).start()
threading.Thread(target=self_ping, daemon=True).start()



# ==========================================
# Discord Bot
# ==========================================
intents = discord.Intents.default()
intents.message_content = True
intents.members = True


class MainBot(commands.Bot):
    async def setup_hook(self):
        # 起動時に1回だけ登録する
        sub.setup_points_commands(self)
        await self.add_cog(sub.Modmail(self))
        await self.add_cog(sub.Messenger(self))
        await self.add_cog(sub.PointsAdmin(self))
        await self.add_cog(airline.Airline(self))
        self.add_view(sub.SupportClaimView())  # 再起動後も「担当する」ボタンを有効にする
        self.tree.on_error = sub.handle_app_error
        try:
            synced = await self.tree.sync()
            print(f"{len(synced)} 個のコマンドを同期しました。")
        except Exception as e:
            print(f"同期エラー: {e}")

    async def on_ready(self):
        print(f"ログインしました: {self.user.name} (ID: {self.user.id})")

    async def on_command_error(self, ctx: commands.Context, error: Exception):
        # 存在しないコマンドや権限不足では何も返さない
        if isinstance(error, (commands.CommandNotFound, commands.CheckFailure)):
            return
        if isinstance(error, (commands.BadArgument, commands.MissingRequiredArgument)):
            await ctx.send("引数が正しくありません。")
            return
        print(f"コマンドエラー: {error}")


DISCORD_TOKEN = (os.getenv("DISCORD_TOKEN") or os.getenv("DISCORD_BOT_TOKEN") or "").strip()


def run_bot_forever():
    """
    bot.run() は1つの Bot オブジェクトにつき1回しか使えない(終了時に通信セッションを閉じる)。
    そのため、再試行のたびに新しい Bot を作る。
    """
    import traceback

    discord.utils.setup_logging()  # ログ設定は1回だけ(再試行のたびに増えないように)
    retry_wait = 15
    max_retry_wait = 600
    block_wait = 900  # 429 のときの待ち時間(失敗するたびに延ばす。最大2時間)
    attempt = 0

    while True:
        attempt += 1
        bot = MainBot(command_prefix="!", intents=intents, help_command=None)
        try:
            bot.run(DISCORD_TOKEN, log_handler=None)
            print("Bot が正常終了しました。")
            return
        except discord.LoginFailure:
            print("【致命的】トークンが無効です。Render の環境変数 DISCORD_TOKEN を確認してください。")
            print("(Developer Portal > Bot > Reset Token で再発行した値を貼り直す)")
            return
        except discord.PrivilegedIntentsRequired:
            print("【致命的】特権インテントが無効です。Developer Portal > Bot で")
            print("'SERVER MEMBERS INTENT' と 'MESSAGE CONTENT INTENT' を ON にして保存してください。")
            return
        except discord.HTTPException as e:
            print(f"[{attempt}回目] HTTPエラー: status={e.status} {type(e).__name__}: {e}")
            traceback.print_exc()
            if e.status == 429:
                # Render の共有IPがDiscord側でレート制限/ブロックされている状態。短い間隔で再試行すると悪化する
                wait = block_wait
                block_wait = min(block_wait * 2, 7200)
                print(f"429(レート制限/IPブロック)です。{wait // 60}分待ってから再試行します。")
            else:
                wait = retry_wait
                retry_wait = min(retry_wait * 2, max_retry_wait)
            time.sleep(wait)
        except Exception as e:
            print(f"[{attempt}回目] 起動に失敗: {type(e).__name__}: {e}")
            traceback.print_exc()
            print(f"{retry_wait}秒後に再試行します...")
            time.sleep(retry_wait)
            retry_wait = min(retry_wait * 2, max_retry_wait)


if __name__ == "__main__":
    if DISCORD_TOKEN:
        run_bot_forever()
    else:
        print("エラー: 環境変数 'DISCORD_TOKEN' が設定されていないか、見つかりません。")
