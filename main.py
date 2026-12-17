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
    ログインは起動時に1回だけ試す。失敗しても再試行しない(429の悪化を防ぐ)。
    失敗後もプロセスは終了させず待機する(終了すると Render が自動再起動して、再びログインを叩くため)。
    やり直すときは Render で手動デプロイ/再起動する。
    ※ 接続後の切断・再接続は discord.py が内部で自動的に行う。
    """
    import traceback

    discord.utils.setup_logging()
    bot = MainBot(command_prefix="!", intents=intents, help_command=None)
    try:
        bot.run(DISCORD_TOKEN, log_handler=None)
        print("Bot が終了しました。")
    except discord.LoginFailure:
        print("【失敗】トークンが無効です。環境変数 DISCORD_TOKEN を確認してください。")
    except discord.PrivilegedIntentsRequired:
        print("【失敗】特権インテントが無効です。Developer Portal > Bot で")
        print("'SERVER MEMBERS INTENT' と 'MESSAGE CONTENT INTENT' を ON にしてください。")
    except discord.HTTPException as e:
        print(f"【失敗】HTTPエラー status={e.status}: {e}")
        if e.status == 429:
            print("429: Discord 側にIPが制限されています。自動再試行はしません。")
            print("時間を置くかIPを変えてから、手動で再デプロイしてください。")
        traceback.print_exc()
    except Exception as e:
        print(f"【失敗】起動に失敗: {type(e).__name__}: {e}")
        traceback.print_exc()

    print("ログインの再試行は行いません。このまま待機します。")
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    if DISCORD_TOKEN:
        run_bot_forever()
    else:
        print("エラー: 環境変数 'DISCORD_TOKEN' が設定されていないか、見つかりません。")
