# ==========================================
# db.py (Firebase / Firestore 共通処理 + ポイント保存)
# ==========================================
import asyncio
import json
import logging
import os
from datetime import datetime, timedelta, timezone

try:
    import firebase_admin
    from firebase_admin import credentials, firestore
except ImportError:
    firebase_admin = None
    credentials = None
    firestore = None

logger = logging.getLogger(__name__)

JST = timezone(timedelta(hours=9))

POINTS_COLLECTION = "points"
AIRLINE_COLLECTION = "airlines"
COOLDOWN_COLLECTION = "cooldowns"
LOG_LIMIT = 100  # 1ユーザーあたり保存する履歴の最大件数
FIREBASE_CREDENTIAL_PATH = "serviceAccountKey.json"


class DatabaseError(Exception):
    """Firebaseに接続できないときの例外"""


_db = None


def init_firebase():
    """Firebaseを初期化する。
    1) 環境変数 FIREBASE_CREDENTIALS_JSON (サービスアカウントのJSON文字列)
    2) ローカルファイル (環境変数 FIREBASE_CREDENTIALS_PATH、未設定時は serviceAccountKey.json)
    のどちらかがあれば接続する。"""
    global _db
    if firebase_admin is None:
        logger.warning("firebase-admin がインストールされていません。")
        _db = None
        return

    try:
        try:
            firebase_admin.get_app()
            _db = firestore.client()
            return
        except ValueError:
            pass

        env_json = os.getenv("FIREBASE_CREDENTIALS_JSON")
        if env_json:
            cred = credentials.Certificate(json.loads(env_json))
            firebase_admin.initialize_app(cred)
            _db = firestore.client()
            logger.info("Firebase: 環境変数から初期化しました。")
            return

        path = os.getenv("FIREBASE_CREDENTIALS_PATH", FIREBASE_CREDENTIAL_PATH)
        if os.path.exists(path):
            firebase_admin.initialize_app(credentials.Certificate(path))
            _db = firestore.client()
            logger.info("Firebase: ローカルファイルから初期化しました。")
            return

        logger.warning("Firebase: 認証情報が見つかりません。")
        _db = None
    except Exception as e:
        logger.error(f"Firebaseの初期化に失敗しました: {e}")
        _db = None


init_firebase()


def get_db():
    global _db
    if _db is None:
        init_firebase()
    if _db is None:
        raise DatabaseError("データベースに接続できません。")
    return _db


# ==========================================
# ポイント (同期関数。asyncio.to_thread 経由で呼ぶ)
# ==========================================
def _now_str() -> str:
    return datetime.now(JST).strftime("%Y-%m-%d %H:%M")


def _get_points(uid: str) -> dict:
    snap = get_db().collection(POINTS_COLLECTION).document(uid).get()
    if snap.exists:
        d = snap.to_dict() or {}
        return {"points": int(d.get("points", 0)), "logs": list(d.get("logs", []))}
    return {"points": 0, "logs": []}


def _change_points(uid: str, delta: int, reason: str, min_balance=None, log: bool = True):
    """ポイントを増減して新しい残高を返す。min_balance を下回る場合は変更せず None を返す。"""
    database = get_db()
    ref = database.collection(POINTS_COLLECTION).document(uid)

    @firestore.transactional
    def run(transaction):
        snap = ref.get(transaction=transaction)
        d = (snap.to_dict() or {}) if snap.exists else {}
        new = int(d.get("points", 0)) + delta
        if min_balance is not None and new < min_balance:
            return None
        logs = list(d.get("logs", []))
        if log:
            sign = "+" if delta >= 0 else ""
            logs = logs[-(LOG_LIMIT - 1):]
            logs.append(f"[{_now_str()}] {sign}{delta} pt ({reason})")
        transaction.set(ref, {"points": new, "logs": logs})
        return new

    return run(database.transaction())


def _reserve_cooldown(uid: str, key: str, seconds: int) -> int:
    """クールタイム中なら残り秒数を返す。使用可能なら今の時刻を記録して 0 を返す（再起動しても保持される）"""
    import time
    database = get_db()
    ref = database.collection(COOLDOWN_COLLECTION).document(uid)

    @firestore.transactional
    def run(transaction):
        snap = ref.get(transaction=transaction)
        data = (snap.to_dict() or {}) if snap.exists else {}
        now = int(time.time())
        last = int(data.get(key, 0))
        if now - last < seconds:
            return seconds - (now - last)
        transaction.set(ref, {key: now}, merge=True)
        return 0

    return run(database.transaction())


def _top_points(limit: int) -> list:
    query = (
        get_db().collection(POINTS_COLLECTION)
        .order_by("points", direction=firestore.Query.DESCENDING)
        .limit(limit)
    )
    return [(doc.id, int((doc.to_dict() or {}).get("points", 0))) for doc in query.stream()]


def _points_exist() -> bool:
    return len(list(get_db().collection(POINTS_COLLECTION).limit(1).stream())) > 0


def _bulk_set_points(users: dict) -> int:
    database = get_db()
    items = list(users.items())
    for i in range(0, len(items), 400):
        batch = database.batch()
        for uid, data in items[i:i + 400]:
            data = {"points": data["points"], "logs": data["logs"][-LOG_LIMIT:]}
            batch.set(database.collection(POINTS_COLLECTION).document(uid), data)
        batch.commit()
    return len(items)


# ==========================================
# 非同期ラッパー
# ==========================================
async def get_points(uid) -> dict:
    return await asyncio.to_thread(_get_points, str(uid))


async def change_points(uid, delta: int, reason: str, min_balance=None, log: bool = True):
    return await asyncio.to_thread(_change_points, str(uid), delta, reason, min_balance, log)


async def top_points(limit: int = 10) -> list:
    return await asyncio.to_thread(_top_points, limit)


async def points_exist() -> bool:
    return await asyncio.to_thread(_points_exist)


async def bulk_set_points(users: dict) -> int:
    return await asyncio.to_thread(_bulk_set_points, users)


async def reserve_cooldown(uid, key: str, seconds: int) -> int:
    return await asyncio.to_thread(_reserve_cooldown, str(uid), key, seconds)
