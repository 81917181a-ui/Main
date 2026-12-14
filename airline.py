# ==========================================
# airline.py (航空会社経営ゲーム)
# ==========================================
import asyncio
import math
import time
import traceback
from collections import defaultdict

import discord
from discord import app_commands
from discord.ext import commands, tasks

import db

COLOR = discord.Color.from_rgb(255, 87, 34)

# ------------------------------------------
# ゲーム設定（バランス調整はここ）
# ------------------------------------------
COMPANY_COST = 500          # 会社設立コスト（個人ポイント）
HUB_COST = 2500             # ハブ（拠点空港）追加コスト（個人ポイント）
MAX_HUBS = 5                # ハブの最大数
TAX_RATE = 0.20             # 運賃収入に対する税率
LOAN_LIMIT = 30000          # 借入上限（元本）
LOAN_INTEREST = 0.10        # 借入時に上乗せされる利息
LOAN_DAYS = 14              # 返済期限（現実の日数）
SELL_RATE = 0.70            # 機体売却・差し押さえ時の売却率
TURNAROUND_H = 1.0          # 折り返しの地上時間
FARE_BASE = 0.1             # 運賃の基本額（pt）
FARE_PER_KM = 0.0008        # 距離あたり運賃（pt/km）
DEMAND_PER_SIZE = 150       # 片道1日あたり需要 = これ x 両空港の規模の積
MAX_CATCHUP = 7 * 86400     # 停止中に遡って集計する最大秒数
MAX_ROUTES = 24
MAX_PLANES = 25
SETTLE_MINUTES = 10         # 運航収入の集計間隔
START_MODEL = "ATR 72-600"
A380_MODEL = "Airbus A380-800"


class GameError(Exception):
    """ゲーム内の入力エラー（ユーザーに表示する）"""


# ------------------------------------------
# 機材 (座席数, 航続距離km, 巡航速度km/h, 価格pt, 必要滑走路m)
# ------------------------------------------
PLANES = {
    "ATR 72-600":       {"seats": 70,  "range": 1500,  "speed": 510, "price": 1000,  "runway": 1200},
    "Boeing 737-800":   {"seats": 165, "range": 5400,  "speed": 840, "price": 7500, "runway": 2000},
    "Boeing 767-300ER": {"seats": 270, "range": 11000, "speed": 850, "price": 22750, "runway": 2300},
    "Boeing 787-8":     {"seats": 240, "range": 13600, "speed": 900, "price": 32500, "runway": 2400},
    "Boeing 787-9":     {"seats": 290, "range": 14000, "speed": 900, "price": 40300, "runway": 2500},
    "Airbus A350-900":  {"seats": 300, "range": 15000, "speed": 910, "price": 47450, "runway": 2500},
    "Boeing 777-300ER": {"seats": 370, "range": 13600, "speed": 900, "price": 52000, "runway": 2800},
    "Airbus A350-1000": {"seats": 350, "range": 16000, "speed": 910, "price": 59800, "runway": 2800},
    "Airbus A380-800":  {"seats": 520, "range": 15000, "speed": 900, "price": 100000, "runway": 3000},
}

# A380 は空港設備（駐機場・誘導路・搭乗橋など）の都合で、次の空港にのみ就航できる
A380_AIRPORTS = {"HND", "NRT", "CTS", "FUK", "OKA", "SDJ"}

# ------------------------------------------
# 日本の民間空港 (名称, 緯度, 経度, 規模1-5)
# 追加したい空港は AIRPORTS と RUNWAY に1行ずつ足すだけで使えます
# ------------------------------------------
AIRPORTS = {
    "HND": ("東京(羽田)", 35.549, 139.780, 5),
    "NRT": ("成田", 35.772, 140.393, 5),
    "ITM": ("大阪(伊丹)", 34.785, 135.438, 4),
    "KIX": ("関西", 34.427, 135.244, 5),
    "UKB": ("神戸", 34.633, 135.224, 2),
    "NGO": ("中部", 34.858, 136.805, 5),
    "CTS": ("新千歳", 42.775, 141.692, 5),
    "OKD": ("札幌(丘珠)", 43.117, 141.381, 1),
    "FUK": ("福岡", 33.586, 130.451, 5),
    "OKA": ("那覇", 26.196, 127.646, 5),
    "SDJ": ("仙台", 38.140, 140.917, 3),
    "HIJ": ("広島", 34.436, 132.919, 3),
    "OKJ": ("岡山", 34.757, 133.855, 2),
    "TAK": ("高松", 34.214, 134.016, 2),
    "MYJ": ("松山", 33.827, 132.700, 3),
    "KCZ": ("高知", 33.546, 133.669, 2),
    "TKS": ("徳島", 34.133, 134.607, 1),
    "KMJ": ("熊本", 32.837, 130.855, 3),
    "NGS": ("長崎", 32.917, 129.914, 3),
    "KOJ": ("鹿児島", 31.803, 130.719, 3),
    "OIT": ("大分", 33.479, 131.737, 2),
    "KMI": ("宮崎", 31.877, 131.449, 3),
    "KKJ": ("北九州", 33.846, 131.035, 2),
    "HSG": ("佐賀", 33.150, 130.302, 1),
    "UBJ": ("山口宇部", 33.930, 131.279, 2),
    "IWK": ("岩国錦帯橋", 34.144, 132.236, 1),
    "TTJ": ("鳥取", 35.530, 134.167, 1),
    "YGJ": ("米子", 35.492, 133.236, 2),
    "IZO": ("出雲", 35.413, 132.890, 2),
    "OKI": ("隠岐", 36.181, 133.325, 1),
    "KMQ": ("小松", 36.394, 136.407, 2),
    "TOY": ("富山", 36.648, 137.188, 2),
    "NTQ": ("能登", 37.293, 136.962, 1),
    "KIJ": ("新潟", 37.956, 139.121, 2),
    "FSZ": ("静岡", 34.796, 138.188, 2),
    "MMJ": ("松本", 36.167, 137.923, 1),
    "NKM": ("名古屋(県営)", 35.255, 136.924, 1),
    "SHM": ("南紀白浜", 33.662, 135.364, 1),
    "TJH": ("但馬", 35.513, 134.787, 1),
    "IBR": ("茨城", 36.181, 140.415, 1),
    "FKS": ("福島", 37.227, 140.431, 1),
    "GAJ": ("山形", 38.411, 140.371, 1),
    "SYO": ("庄内", 38.812, 139.787, 1),
    "AXT": ("秋田", 39.616, 140.219, 2),
    "ONJ": ("大館能代", 40.192, 140.371, 1),
    "AOJ": ("青森", 40.735, 140.691, 2),
    "HNA": ("花巻", 39.429, 141.135, 1),
    "HKD": ("函館", 41.770, 140.822, 3),
    "OIR": ("奥尻", 42.072, 139.433, 1),
    "AKJ": ("旭川", 43.671, 142.448, 2),
    "KUH": ("釧路", 43.041, 144.193, 2),
    "MMB": ("女満別", 43.880, 144.164, 2),
    "OBO": ("帯広", 42.733, 143.217, 1),
    "SHB": ("中標津", 43.578, 144.960, 1),
    "MBE": ("紋別", 44.304, 143.404, 1),
    "WKJ": ("稚内", 45.404, 141.801, 1),
    "RIS": ("利尻", 45.242, 141.186, 1),
    "RBJ": ("礼文", 45.455, 141.039, 1),
    "OIM": ("大島", 34.782, 139.360, 1),
    "MYE": ("三宅島", 34.074, 139.560, 1),
    "HAC": ("八丈島", 33.115, 139.786, 1),
    "TSJ": ("対馬", 34.285, 129.331, 1),
    "IKI": ("壱岐", 33.749, 129.785, 1),
    "FUJ": ("福江", 32.667, 128.833, 1),
    "TNE": ("種子島", 30.605, 130.991, 1),
    "KUM": ("屋久島", 30.386, 130.659, 1),
    "ASJ": ("奄美", 28.431, 129.713, 2),
    "KKX": ("喜界", 28.321, 129.928, 1),
    "TKN": ("徳之島", 27.836, 128.881, 1),
    "RNJ": ("与論", 27.044, 128.402, 1),
    "UEO": ("久米島", 26.364, 126.714, 1),
    "KJP": ("慶良間", 26.168, 127.293, 1),
    "MMD": ("南大東", 25.846, 131.263, 1),
    "KTD": ("北大東", 25.944, 131.327, 1),
    "MMY": ("宮古", 24.783, 125.295, 2),
    "SHI": ("下地島", 24.827, 125.145, 1),
    "ISG": ("石垣", 24.345, 124.187, 3),
    "OGN": ("与那国", 24.467, 122.978, 1),
}

# 各空港の最長滑走路 (m) ※おおよその値
RUNWAY = {
    "HND": 3360, "NRT": 4000, "ITM": 3000, "KIX": 4000, "UKB": 2500, "NGO": 3500,
    "CTS": 3000, "OKD": 1500, "FUK": 2800, "OKA": 3000, "SDJ": 3000, "HIJ": 3000,
    "OKJ": 3000, "TAK": 2500, "MYJ": 2500, "KCZ": 2000, "TKS": 2500, "KMJ": 3000,
    "NGS": 3000, "KOJ": 3000, "OIT": 3000, "KMI": 2500, "KKJ": 2500, "HSG": 2000,
    "UBJ": 2500, "IWK": 2440, "TTJ": 2000, "YGJ": 2500, "IZO": 2000, "OKI": 2000,
    "KMQ": 2700, "TOY": 2000, "NTQ": 2000, "KIJ": 2500, "FSZ": 2500, "MMJ": 2000,
    "NKM": 1740, "SHM": 2000, "TJH": 1200, "IBR": 2700, "FKS": 1200, "GAJ": 2000,
    "SYO": 2500, "AXT": 2500, "ONJ": 2000, "AOJ": 3000, "HNA": 2500, "HKD": 3000,
    "OIR": 1500, "AKJ": 2500, "KUH": 2500, "MMB": 2500, "OBO": 2500, "SHB": 2000,
    "MBE": 2000, "WKJ": 2200, "RIS": 1800, "RBJ": 800,  "OIM": 1800, "MYE": 1200,
    "HAC": 2000, "TSJ": 1900, "IKI": 1200, "FUJ": 2000, "TNE": 2000, "KUM": 1500,
    "ASJ": 2000, "KKX": 1200, "TKN": 2000, "RNJ": 1400, "UEO": 2000, "KJP": 800,
    "MMD": 1500, "KTD": 1500, "MMY": 2000, "SHI": 3000, "ISG": 2000, "OGN": 2000,
}


# ------------------------------------------
# 計算ロジック
# ------------------------------------------
def fmt(n) -> str:
    return f"{int(n):,}"


def distance_km(a: str, b: str) -> float:
    _, lat1, lon1, _ = AIRPORTS[a]
    _, lat2, lon2, _ = AIRPORTS[b]
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dl = math.radians(lon2 - lon1)
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def route_key(a: str, b: str) -> str:
    """路線の市場キー（向きに依存しない）"""
    return "-".join(sorted([a, b]))


def split_route(route: str):
    a, b = route.split("-")
    return a, b


def route_dist(route: str) -> float:
    a, b = split_route(route)
    return distance_km(a, b)


def cycle_hours(model: str, dist: float) -> float:
    return 2 * dist / PLANES[model]["speed"] + TURNAROUND_H


def fare(dist: float) -> float:
    return FARE_BASE + dist * FARE_PER_KM


def market_demand(a: str, b: str) -> float:
    """片道1日あたりの旅客需要"""
    return DEMAND_PER_SIZE * AIRPORTS[a][3] * AIRPORTS[b][3]


def normalize_code(text: str):
    code = (text or "").strip().upper()
    if len(code) == 3 and code.isalpha() and code in AIRPORTS:
        return code
    return None


def can_land(model: str, code: str) -> bool:
    """その空港で、その機材が離着陸できるか"""
    if model == A380_MODEL:
        return code in A380_AIRPORTS
    return RUNWAY[code] >= PLANES[model]["runway"]


def fly_check(model: str, route: str):
    """その機材がその路線を飛べない場合は理由を返す（飛べるなら None）"""
    a, b = split_route(route)
    for code in (a, b):
        if not can_land(model, code):
            return f"{code} は滑走路の都合で {model} が離着陸できません。"
    d = distance_km(a, b)
    if PLANES[model]["range"] < d:
        return f"航続距離が不足しています（路線 {round(d)}km / 航続 {fmt(PLANES[model]['range'])}km）。"
    return None


def fill_rate(model: str, demand: float, a380_supply: float, other_supply: float) -> float:
    """搭乗率。A380 は同じ路線の他機材より優先して旅客を獲得する（他機材は A380 が取った残りを分け合う）"""
    if model == A380_MODEL:
        return min(0.95, max(0.05, demand / max(a380_supply, 1)))
    remaining = demand - min(demand, 0.95 * a380_supply)
    return min(0.95, max(0.05, remaining / max(other_supply, 1)))


def new_company(owner: int, name: str, hub: str) -> dict:
    now = int(time.time())
    return {
        "owner": owner,
        "name": name,
        "hubs": [hub],
        "routes": [],
        "planes": [{"id": 1, "model": START_MODEL, "route": None, "last_settled": now}],
        "next_plane": 2,
        "loan": None,
        "total_revenue": 0,
        "total_tax": 0,
        "total_profit": 0,
        "last_tax": 0,
        "last_profit": 0,
        "last_settle": now,
        "created": now,
    }


def compute_supply(companies: list) -> dict:
    """路線ごとの全社合計座席数(片道1日あたり)を [A380, それ以外] で求める"""
    supply = defaultdict(lambda: [0.0, 0.0])
    for c in companies:
        for p in c["planes"]:
            route = p.get("route")
            if not route:
                continue
            d = route_dist(route)
            trips_per_day = 24 / cycle_hours(p["model"], d)
            idx = 0 if p["model"] == A380_MODEL else 1
            supply[route_key(*split_route(route))][idx] += PLANES[p["model"]]["seats"] * trips_per_day
    return supply


def settle_company(c: dict, supply: dict, now: int) -> dict:
    """運航収入と税金の集計を行う（cを直接書き換える）。税引後の収入(net)は個人ポイントへ加算される"""
    events = {"revenue": 0, "tax": 0, "net": 0}
    revenue = 0

    for p in c["planes"]:
        route = p.get("route")
        if not route:
            p["last_settled"] = now
            continue
        spec = PLANES[p["model"]]
        a, b = split_route(route)
        d = distance_km(a, b)
        cycle = cycle_hours(p["model"], d) * 3600
        last = p.get("last_settled", now)
        if now - last > MAX_CATCHUP:
            last = now - MAX_CATCHUP
        trips = int((now - last) // cycle)
        if trips > 0:
            sa, so = supply.get(route_key(a, b), (0.0, 0.0))
            fill = fill_rate(p["model"], market_demand(a, b), sa, so)
            revenue += int(trips * 2 * spec["seats"] * fill * fare(d))
            last += trips * cycle
        p["last_settled"] = int(last)

    tax = int(revenue * TAX_RATE)
    net = revenue - tax
    if revenue > 0:
        c["total_revenue"] += revenue
        c["total_tax"] += tax
        c["total_profit"] += net
        c["last_tax"] = tax
        c["last_profit"] = net
    events.update(revenue=revenue, tax=tax, net=net)
    c["last_settle"] = now
    return events


def op_seize(pay: int, now: int):
    """返済期限切れの処理。pay は所持ポイントから既に引き落とした額。
    残りは保有機体を高い順に売却して充当する。余剰は refund として返す。"""
    def fn(c):
        result = {"seized": [], "refund": 0, "paid": pay}
        loan = c.get("loan")
        if not loan or now <= loan["due"]:
            result["not_due"] = True
            return result
        loan["debt"] -= pay
        while loan["debt"] > 0 and c["planes"]:
            p = max(c["planes"], key=lambda x: PLANES[x["model"]]["price"])
            c["planes"].remove(p)
            value = int(PLANES[p["model"]]["price"] * SELL_RATE)
            used = min(value, loan["debt"])
            loan["debt"] -= used
            result["refund"] += value - used
            result["seized"].append(f"#{p['id']} {p['model']}")
        if loan["debt"] <= 0:
            c["loan"] = None
        else:
            loan["due"] = now + LOAN_DAYS * 86400
        return result
    return fn


# ------------------------------------------
# 旧形式データの変換（ハブ1つ・路線が就航先コードだけの形式 -> 現行形式）
# ------------------------------------------
def normalize_company(c):
    if not c:
        return c
    if "hubs" not in c:
        c["hubs"] = [c["hub"]] if c.get("hub") else []
    c.pop("hub", None)
    main = c["hubs"][0] if c["hubs"] else None

    def fix(route):
        if route and "-" not in route and main:
            return f"{main}-{route}"
        return route

    c["routes"] = [fix(r) for r in c.get("routes", [])]
    for p in c.get("planes", []):
        p["route"] = fix(p.get("route"))
    return c


# ------------------------------------------
# Firestore 読み書き
# ------------------------------------------
def _col():
    return db.get_db().collection(db.AIRLINE_COLLECTION)


def _get_company(uid: str):
    snap = _col().document(uid).get()
    return normalize_company(snap.to_dict()) if snap.exists else None


def _top_companies(limit: int) -> list:
    query = _col().order_by("total_profit", direction=db.firestore.Query.DESCENDING).limit(limit)
    return [normalize_company(d.to_dict()) for d in query.stream()]


def _all_companies() -> list:
    return [normalize_company(d.to_dict()) for d in _col().stream()]


def _update_company(uid: str, fn):
    database = db.get_db()
    ref = _col().document(uid)

    @db.firestore.transactional
    def run(transaction):
        snap = ref.get(transaction=transaction)
        if not snap.exists:
            raise GameError("航空会社がありません。")
        data = normalize_company(snap.to_dict())
        result = fn(data)
        transaction.set(ref, data)
        return result

    return run(database.transaction())


def _delete_company(uid: str):
    database = db.get_db()
    ref = _col().document(uid)

    @db.firestore.transactional
    def run(transaction):
        snap = ref.get(transaction=transaction)
        if not snap.exists:
            raise GameError("航空会社がありません。")
        if snap.to_dict().get("loan"):
            raise GameError("借入を返済してから削除してください。")
        transaction.delete(ref)

    run(database.transaction())


async def get_company(uid):
    return await asyncio.to_thread(_get_company, str(uid))


async def update_company(uid, fn):
    return await asyncio.to_thread(_update_company, str(uid), fn)


async def create_company(user_id: int, name: str, hub: str):
    uid = str(user_id)
    if await get_company(uid):
        raise GameError("既に航空会社を所有しています。")
    new_points = await db.change_points(uid, -COMPANY_COST, "航空会社設立", min_balance=0)
    if new_points is None:
        raise GameError(f"ポイントが足りません。設立には {COMPANY_COST} pt 必要です。")
    company = new_company(user_id, name, hub)
    try:
        await asyncio.to_thread(lambda: _col().document(uid).create(company))
    except Exception:
        await db.change_points(uid, COMPANY_COST, "航空会社設立の取消")
        raise GameError("設立に失敗しました。ポイントは返却されました。")


async def delete_company(uid):
    await asyncio.to_thread(_delete_company, str(uid))


# ------------------------------------------
# 会社データの操作（update_company に渡す関数）
# ------------------------------------------
def find_plane(c: dict, plane_id: int):
    for p in c["planes"]:
        if p["id"] == plane_id:
            return p
    raise GameError("機体が見つかりません。")


def op_add_route(origin: str, dest: str):
    def fn(c):
        if origin not in c["hubs"]:
            raise GameError("出発地は自社のハブ空港を指定してください。")
        if dest == origin:
            raise GameError("出発地と同じ空港は指定できません。")
        key = route_key(origin, dest)
        if any(route_key(*split_route(r)) == key for r in c["routes"]):
            raise GameError("その路線は既に就航しています。")
        if len(c["routes"]) >= MAX_ROUTES:
            raise GameError(f"路線は最大 {MAX_ROUTES} 本までです。")
        route = f"{origin}-{dest}"
        c["routes"].append(route)
        # 初めての路線なら、飛べる機体を自動で割り当てる
        if not any(p.get("route") for p in c["planes"]):
            for p in c["planes"]:
                if fly_check(p["model"], route) is None:
                    p["route"] = route
                    p["last_settled"] = int(time.time())
                    return f"{route} を追加し、機体 #{p['id']} を割り当てました。"
        return f"{route} を追加しました。"
    return fn


def op_remove_route(route: str):
    def fn(c):
        if route not in c["routes"]:
            raise GameError("その路線はありません。")
        c["routes"].remove(route)
        for p in c["planes"]:
            if p.get("route") == route:
                p["route"] = None
        return f"{route} を削除しました。"
    return fn


def op_assign(plane_id: int, route):
    def fn(c):
        p = find_plane(c, plane_id)
        if route is None:
            p["route"] = None
            p["last_settled"] = int(time.time())
            return f"#{p['id']} {p['model']} を未割当にしました。"
        if route not in c["routes"]:
            raise GameError("その路線はありません。")
        reason = fly_check(p["model"], route)
        if reason:
            raise GameError(reason)
        p["route"] = route
        p["last_settled"] = int(time.time())
        return f"#{p['id']} {p['model']} を {route} に割り当てました。"
    return fn


def op_add_hub(code: str):
    def fn(c):
        if code in c["hubs"]:
            raise GameError("その空港は既にハブです。")
        if len(c["hubs"]) >= MAX_HUBS:
            raise GameError(f"ハブは最大 {MAX_HUBS} か所までです。")
        c["hubs"].append(code)
        return code
    return fn


def op_add_plane(model: str):
    def fn(c):
        if len(c["planes"]) >= MAX_PLANES:
            raise GameError(f"機体は最大 {MAX_PLANES} 機までです。")
        pid = c["next_plane"]
        c["next_plane"] = pid + 1
        c["planes"].append({"id": pid, "model": model, "route": None, "last_settled": int(time.time())})
        return pid
    return fn


def op_remove_plane(plane_id: int):
    def fn(c):
        p = find_plane(c, plane_id)
        c["planes"].remove(p)
        return p
    return fn


def op_set_loan(amount: int):
    def fn(c):
        if c.get("loan"):
            raise GameError("既に借入があります。返済してから再度借りてください。")
        if amount < 1000:
            raise GameError("借入は 1,000 pt 以上で指定してください。")
        if amount > LOAN_LIMIT:
            raise GameError(f"借入上限は {fmt(LOAN_LIMIT)} pt です。")
        debt = math.ceil(amount * (1 + LOAN_INTEREST))
        due = int(time.time()) + LOAN_DAYS * 86400
        c["loan"] = {"debt": debt, "borrowed": amount, "due": due}
        return debt, due
    return fn


def op_reduce_debt(pay: int):
    def fn(c):
        loan = c.get("loan")
        if not loan:
            raise GameError("借入はありません。")
        loan["debt"] -= pay
        if loan["debt"] <= 0:
            c["loan"] = None
            return 0
        return loan["debt"]
    return fn


# ------------------------------------------
# 個人ポイントが絡む操作（会社データとポイントの両方を更新）
# ------------------------------------------
async def add_hub(uid, code: str) -> str:
    c = await get_company(uid)
    if c is None:
        raise GameError("航空会社がありません。")
    if code in c["hubs"]:
        raise GameError("その空港は既にハブです。")
    if len(c["hubs"]) >= MAX_HUBS:
        raise GameError(f"ハブは最大 {MAX_HUBS} か所までです。")
    if not can_land(START_MODEL, code):
        raise GameError(f"{code} は滑走路が短く、ハブにできません。")
    new = await db.change_points(uid, -HUB_COST, f"ハブ追加: {code}", min_balance=0)
    if new is None:
        have = (await db.get_points(uid))["points"]
        raise GameError(f"ポイントが足りません（必要 {fmt(HUB_COST)} pt / 所持 {fmt(have)} pt）。")
    try:
        await update_company(uid, op_add_hub(code))
    except Exception:
        await db.change_points(uid, HUB_COST, f"ハブ追加の取消: {code}")
        raise
    return f"{code} ({AIRPORTS[code][0]}) をハブに追加しました（{fmt(HUB_COST)} pt）。残高 {fmt(new)} pt"


async def buy_plane(uid, model: str) -> str:
    spec = PLANES[model]
    c = await get_company(uid)
    if c is None:
        raise GameError("航空会社がありません。")
    if len(c["planes"]) >= MAX_PLANES:
        raise GameError(f"機体は最大 {MAX_PLANES} 機までです。")
    if not any(can_land(model, h) for h in c["hubs"]):
        raise GameError("ハブ空港の滑走路では、この機材は運用できません。")
    new = await db.change_points(uid, -spec["price"], f"機体購入: {model}", min_balance=0)
    if new is None:
        have = (await db.get_points(uid))["points"]
        raise GameError(f"ポイントが足りません（必要 {fmt(spec['price'])} pt / 所持 {fmt(have)} pt）。")
    try:
        pid = await update_company(uid, op_add_plane(model))
    except Exception:
        await db.change_points(uid, spec["price"], f"機体購入の取消: {model}")
        raise
    return f"{model} を購入しました（#{pid} / {fmt(spec['price'])} pt）。残高 {fmt(new)} pt"


async def sell_plane(uid, plane_id: int) -> str:
    p = await update_company(uid, op_remove_plane(plane_id))
    value = int(PLANES[p["model"]]["price"] * SELL_RATE)
    new = await db.change_points(uid, value, f"機体売却: {p['model']}")
    return f"#{p['id']} {p['model']} を {fmt(value)} pt で売却しました。残高 {fmt(new)} pt"


async def borrow(uid, amount: int) -> str:
    debt, due = await update_company(uid, op_set_loan(amount))
    new = await db.change_points(uid, amount, "借入")
    return f"{fmt(amount)} pt を借り入れました。返済額 {fmt(debt)} pt / 期限 <t:{due}:F>\n残高 {fmt(new)} pt"


async def repay(uid, amount: int) -> str:
    c = await get_company(uid)
    if c is None or not c.get("loan"):
        raise GameError("借入はありません。")
    if amount < 1:
        raise GameError("1以上の金額を指定してください。")
    pay = min(amount, c["loan"]["debt"])
    new = await db.change_points(uid, -pay, "借入返済", min_balance=0)
    if new is None:
        have = (await db.get_points(uid))["points"]
        raise GameError(f"ポイントが足りません（所持 {fmt(have)} pt）。")
    try:
        left = await update_company(uid, op_reduce_debt(pay))
    except Exception:
        await db.change_points(uid, pay, "借入返済の取消")
        raise
    if left <= 0:
        return f"{fmt(pay)} pt を返済し、完済しました。残高 {fmt(new)} pt"
    return f"{fmt(pay)} pt を返済しました。残り {fmt(left)} pt / 残高 {fmt(new)} pt"


async def enforce_loan(uid, now: int) -> list:
    """返済期限を過ぎていれば、所持ポイント -> 機体売却の順で自動返済する。売却した機体名を返す"""
    c = await get_company(uid)
    loan = c.get("loan") if c else None
    if not loan or now <= loan["due"]:
        return []
    balance = (await db.get_points(uid))["points"]
    pay = min(max(balance, 0), loan["debt"])
    if pay > 0:
        if await db.change_points(uid, -pay, "借入返済(期限超過・自動)", min_balance=0) is None:
            pay = 0
    result = await update_company(uid, op_seize(pay, now))
    if result.get("not_due"):
        if pay > 0:
            await db.change_points(uid, pay, "借入返済の取消")
        return []
    if result["refund"] > 0:
        await db.change_points(uid, result["refund"], "機体売却(差し押さえ・余剰)")
    return result["seized"]


# ------------------------------------------
# 表示
# ------------------------------------------
def ap_name(code: str) -> str:
    return f"{code} ({AIRPORTS[code][0]})"


def estimate_daily_net(c: dict, p: dict) -> int:
    """この機体の1日あたり税引後収入の目安（他社の競合がない場合）"""
    route = p.get("route")
    if not route:
        return 0
    a, b = split_route(route)
    spec = PLANES[p["model"]]
    d = distance_km(a, b)
    trips = 24 / cycle_hours(p["model"], d)
    sa = so = 0.0
    for q in c["planes"]:
        if q.get("route") == route:
            seats = PLANES[q["model"]]["seats"] * 24 / cycle_hours(q["model"], d)
            if q["model"] == A380_MODEL:
                sa += seats
            else:
                so += seats
    fill = fill_rate(p["model"], market_demand(a, b), sa, so)
    return int(trips * 2 * spec["seats"] * fill * fare(d) * (1 - TAX_RATE))


def build_embed(c: dict, category: str, balance=None) -> discord.Embed:
    titles = {"overview": "概要", "routes": "路線", "fleet": "機材", "finance": "財務", "loan": "借入"}
    e = discord.Embed(title=f"{c['name']} - {titles[category]}", color=COLOR)
    loan = c.get("loan")
    balance_line = [f"所持ポイント: {fmt(balance)} pt"] if balance is not None else []

    if category == "overview":
        e.description = "\n".join(balance_line + [
            "ハブ空港: " + ", ".join(ap_name(h) for h in c["hubs"]),
            f"保有機体: {len(c['planes'])} 機",
            f"就航路線: {len(c['routes'])} 路線",
            f"借入残高: {fmt(loan['debt']) if loan else 0} pt",
            f"累計純利益: {fmt(c['total_profit'])} pt",
        ])

    elif category == "routes":
        if not c["routes"]:
            e.description = "就航路線はありません。「路線追加」から空港コードを指定してください。"
        else:
            lines = []
            for route in c["routes"]:
                a, b = split_route(route)
                n = sum(1 for p in c["planes"] if p.get("route") == route)
                lines.append(
                    f"{route} ({AIRPORTS[a][0]} - {AIRPORTS[b][0]})  {round(distance_km(a, b))}km  "
                    f"運賃 {fare(distance_km(a, b)):.1f} pt  需要 {fmt(market_demand(a, b))}/日  割当 {n} 機"
                )
            e.description = "\n".join(lines)

    elif category == "fleet":
        lines = []
        for p in c["planes"]:
            spec = PLANES[p["model"]]
            if p.get("route"):
                lines.append(
                    f"#{p['id']} {p['model']}  {spec['seats']}席  {p['route']}  "
                    f"日収目安 {fmt(estimate_daily_net(c, p))} pt"
                )
            else:
                lines.append(f"#{p['id']} {p['model']}  {spec['seats']}席  未割当")
        e.description = "\n".join(lines) if lines else "保有機体はありません。"

    elif category == "finance":
        daily = sum(estimate_daily_net(c, p) for p in c["planes"])
        e.description = "\n".join(balance_line + [
            f"日収目安(税引後・競合なし): {fmt(daily)} pt",
            f"税率: {int(TAX_RATE * 100)}%",
            f"直近の集計: 税額 {fmt(c['last_tax'])} pt / 純利益 {fmt(c['last_profit'])} pt",
            f"累計運賃収入: {fmt(c['total_revenue'])} pt",
            f"累計納税額: {fmt(c['total_tax'])} pt",
            f"累計純利益: {fmt(c['total_profit'])} pt",
            f"最終集計: <t:{int(c['last_settle'])}:R>（{SETTLE_MINUTES}分ごとに自動集計）",
        ])

    elif category == "loan":
        if loan:
            e.description = "\n".join([
                f"返済残高: {fmt(loan['debt'])} pt",
                f"返済期限: <t:{loan['due']}:F> (<t:{loan['due']}:R>)",
                "期限を過ぎると、所持ポイントと保有機体から自動的に返済されます。",
            ])
        else:
            e.description = "\n".join([
                "借入はありません。",
                f"借入上限: {fmt(LOAN_LIMIT)} pt / 利息 {int(LOAN_INTEREST * 100)}% / 期限 {LOAN_DAYS}日",
            ])
    return e


# ------------------------------------------
# UI 共通部品
# ------------------------------------------
async def reply(interaction: discord.Interaction, text: str):
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


class OwnerView(discord.ui.View):
    def __init__(self, owner_id: int, timeout: float = 300):
        super().__init__(timeout=timeout)
        self.owner_id = owner_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("この操作はできません。", ephemeral=True)
            return False
        return True

    async def on_error(self, interaction, error, item):
        original = getattr(error, "original", error)
        if isinstance(original, GameError):
            await reply(interaction, str(original))
        elif isinstance(original, db.DatabaseError):
            await reply(interaction, "データベースに接続できません。")
        else:
            traceback.print_exception(type(original), original, original.__traceback__)
            await reply(interaction, "エラーが発生しました。")


class ConfirmView(OwnerView):
    """確認ボタン。action は結果テキストを返す非同期関数"""

    def __init__(self, owner_id: int, action, after=None):
        super().__init__(owner_id)
        self.action = action
        self.after = after

    @discord.ui.button(label="実行", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        try:
            text = await self.action()
            ok = True
        except GameError as e:
            text, ok = str(e), False
        self.stop()
        await interaction.edit_original_response(content=text, embed=None, view=None)
        if ok and self.after:
            await self.after()

    @discord.ui.button(label="キャンセル", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.stop()
        await interaction.response.edit_message(content="キャンセルしました。", embed=None, view=None)


class PickView(OwnerView):
    """選択メニュー。callback(value) は結果テキスト、または (テキスト, 次のView) を返す"""

    def __init__(self, owner_id: int, placeholder: str, options: list, callback, after=None):
        super().__init__(owner_id)
        self.cb = callback
        self.after = after
        self.select = discord.ui.Select(placeholder=placeholder, options=options)
        self.select.callback = self._on_select
        self.add_item(self.select)

    async def _on_select(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            result = await self.cb(self.select.values[0])
            ok = True
        except GameError as e:
            result, ok = str(e), False
        self.stop()
        if isinstance(result, tuple):
            text, view = result
            await interaction.edit_original_response(content=text, view=view)
            return
        await interaction.edit_original_response(content=result, view=None)
        if ok and self.after:
            await self.after()


# ------------------------------------------
# モーダル
# ------------------------------------------
BAD_CODE = "その空港コードは登録されていません。日本の民間空港の3桁コードを指定してください。"


class CreateModal(discord.ui.Modal, title="航空会社の設立"):
    name = discord.ui.TextInput(label="会社名", max_length=30)
    hub = discord.ui.TextInput(label="拠点空港（3桁コード）", min_length=3, max_length=3)

    def __init__(self, origin: discord.Interaction):
        super().__init__()
        self.origin = origin

    async def on_submit(self, interaction: discord.Interaction):
        hub = normalize_code(self.hub.value)
        if not hub:
            await reply(interaction, BAD_CODE)
            return
        if not can_land(START_MODEL, hub):
            await reply(interaction, f"{hub} は滑走路が短く、初期機体 {START_MODEL} も運用できないため拠点にできません。")
            return
        await interaction.response.defer(ephemeral=True)
        try:
            await create_company(interaction.user.id, self.name.value.strip(), hub)
        except GameError as e:
            await interaction.followup.send(str(e), ephemeral=True)
            return
        await interaction.followup.send(
            f"{self.name.value.strip()} を設立しました（拠点 {hub}）。初期機体として {START_MODEL} を1機保有しています。",
            ephemeral=True,
        )
        panel = AirlinePanel(interaction.user.id, self.origin)
        await panel.refresh()


class AddRouteModal(discord.ui.Modal, title="路線追加"):
    origin = discord.ui.TextInput(label="出発ハブ（3桁コード）", min_length=3, max_length=3)
    dest = discord.ui.TextInput(label="就航先（3桁コード）", min_length=3, max_length=3)

    def __init__(self, panel, default_hub: str):
        super().__init__()
        self.panel = panel
        self.origin.default = default_hub

    async def on_submit(self, interaction: discord.Interaction):
        origin = normalize_code(self.origin.value)
        dest = normalize_code(self.dest.value)
        if not origin or not dest:
            await reply(interaction, BAD_CODE)
            return
        await interaction.response.defer(ephemeral=True)
        try:
            text = await update_company(interaction.user.id, op_add_route(origin, dest))
        except GameError as e:
            text = str(e)
        await interaction.followup.send(text, ephemeral=True)
        await self.panel.refresh()


class AddHubModal(discord.ui.Modal):
    code = discord.ui.TextInput(label="ハブにする空港（3桁コード）", min_length=3, max_length=3)

    def __init__(self, panel):
        super().__init__(title=f"ハブ追加（{fmt(HUB_COST)} pt）")
        self.panel = panel

    async def on_submit(self, interaction: discord.Interaction):
        code = normalize_code(self.code.value)
        if not code:
            await reply(interaction, BAD_CODE)
            return
        await interaction.response.defer(ephemeral=True)
        try:
            text = await add_hub(interaction.user.id, code)
        except GameError as e:
            text = str(e)
        await interaction.followup.send(text, ephemeral=True)
        await self.panel.refresh()


class AmountModal(discord.ui.Modal):
    amount = discord.ui.TextInput(label="金額 (pt)", max_length=12)

    def __init__(self, panel, title: str, handler):
        super().__init__(title=title)
        self.panel = panel
        self.handler = handler

    async def on_submit(self, interaction: discord.Interaction):
        raw = self.amount.value.replace(",", "").strip()
        if not raw.isdigit():
            await reply(interaction, "数字で入力してください。")
            return
        await interaction.response.defer(ephemeral=True)
        try:
            text = await self.handler(interaction.user.id, int(raw))
        except GameError as e:
            text = str(e)
        await interaction.followup.send(text, ephemeral=True)
        await self.panel.refresh()


# ------------------------------------------
# /airline パネル
# ------------------------------------------
async def open_sell_menu(interaction: discord.Interaction, owner_id: int, after=None):
    """機体売却メニュー（選択 -> 確認 -> 売却）。/airline と /planes の両方から使う"""
    c = await get_company(owner_id)
    if c is None or not c["planes"]:
        await reply(interaction, "保有機体がありません。")
        return
    options = [
        discord.SelectOption(
            label=f"#{p['id']} {p['model']}",
            description=f"売却額 {fmt(PLANES[p['model']]['price'] * SELL_RATE)} pt / {p['route'] or '未割当'}",
            value=str(p["id"]),
        )
        for p in c["planes"]
    ]

    async def pick(value):
        plane_id = int(value)
        plane = find_plane(await get_company(owner_id), plane_id)
        sale = int(PLANES[plane["model"]]["price"] * SELL_RATE)

        async def action():
            return await sell_plane(owner_id, plane_id)

        return (
            f"#{plane_id} {plane['model']} を {fmt(sale)} pt で売却します。よろしいですか。",
            ConfirmView(owner_id, action, after=after),
        )

    await interaction.response.send_message(
        f"売却する機体を選択してください（購入価格の {int(SELL_RATE * 100)}% で売却）。",
        view=PickView(owner_id, "機体を選択", options, pick), ephemeral=True,
    )


class CreateView(OwnerView):
    def __init__(self, owner_id: int, origin: discord.Interaction):
        super().__init__(owner_id, timeout=600)
        self.origin = origin

    @discord.ui.button(label="会社を設立する", style=discord.ButtonStyle.success)
    async def create(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(CreateModal(self.origin))


class AirlinePanel(OwnerView):
    CATEGORIES = [("overview", "概要"), ("routes", "路線"), ("fleet", "機材"), ("finance", "財務"), ("loan", "借入")]

    def __init__(self, owner_id: int, origin: discord.Interaction, category: str = "overview"):
        super().__init__(owner_id, timeout=840)
        self.origin = origin
        self.category = category
        self.company = None
        self._build()

    def _actions(self):
        if self.category == "overview":
            return [("会社削除", discord.ButtonStyle.danger, self.act_delete)]
        if self.category == "routes":
            return [
                ("路線追加", discord.ButtonStyle.success, self.act_add_route),
                ("路線削除", discord.ButtonStyle.secondary, self.act_remove_route),
                ("機体割当", discord.ButtonStyle.secondary, self.act_assign),
                ("ハブ追加", discord.ButtonStyle.primary, self.act_add_hub),
            ]
        if self.category == "fleet":
            return [("機体売却", discord.ButtonStyle.danger, self.act_sell)]
        if self.category == "loan":
            return [
                ("借入", discord.ButtonStyle.success, self.act_borrow),
                ("返済", discord.ButtonStyle.secondary, self.act_repay),
            ]
        return []

    def _build(self):
        self.clear_items()
        for key, label in self.CATEGORIES:
            btn = discord.ui.Button(
                label=label,
                style=discord.ButtonStyle.primary if key == self.category else discord.ButtonStyle.secondary,
                row=0,
            )
            btn.callback = self._category_cb(key)
            self.add_item(btn)
        for label, style, handler in self._actions():
            btn = discord.ui.Button(label=label, style=style, row=1)
            btn.callback = handler
            self.add_item(btn)

    def _category_cb(self, key: str):
        async def callback(interaction: discord.Interaction):
            await interaction.response.defer()
            self.category = key
            c = await get_company(self.owner_id)
            if c is None:
                await interaction.edit_original_response(content="航空会社がありません。", embed=None, view=None)
                return
            self.company = c
            self._build()
            balance = (await db.get_points(self.owner_id))["points"]
            await interaction.edit_original_response(embed=build_embed(c, key, balance), view=self)
        return callback

    async def refresh(self):
        c = await get_company(self.owner_id)
        if c is None:
            await self.origin.edit_original_response(content="航空会社がありません。", embed=None, view=None)
            return
        self.company = c
        self._build()
        balance = (await db.get_points(self.owner_id))["points"]
        await self.origin.edit_original_response(content=None, embed=build_embed(c, self.category, balance), view=self)

    # ---- 各操作 ----
    async def _fresh(self):
        c = await get_company(self.owner_id)
        if c is None:
            raise GameError("航空会社がありません。")
        return c

    async def act_delete(self, interaction: discord.Interaction):
        async def action():
            await delete_company(self.owner_id)
            return "航空会社を削除しました。"
        await interaction.response.send_message(
            "航空会社を削除します。機体・路線・ハブはすべて失われ、設立費用は戻りません。よろしいですか。",
            view=ConfirmView(self.owner_id, action, after=self.refresh), ephemeral=True,
        )

    async def act_add_route(self, interaction: discord.Interaction):
        c = await self._fresh()
        await interaction.response.send_modal(AddRouteModal(self, c["hubs"][0]))

    async def act_add_hub(self, interaction: discord.Interaction):
        await interaction.response.send_modal(AddHubModal(self))

    async def act_remove_route(self, interaction: discord.Interaction):
        c = await self._fresh()
        if not c["routes"]:
            await reply(interaction, "就航路線がありません。")
            return
        options = []
        for r in c["routes"]:
            a, b = split_route(r)
            options.append(discord.SelectOption(label=r, description=f"{AIRPORTS[a][0]} - {AIRPORTS[b][0]}", value=r))

        async def callback(value):
            return await update_company(self.owner_id, op_remove_route(value))

        await interaction.response.send_message(
            "削除する路線を選択してください。",
            view=PickView(self.owner_id, "路線を選択", options, callback, after=self.refresh), ephemeral=True,
        )

    async def act_assign(self, interaction: discord.Interaction):
        c = await self._fresh()
        if not c["planes"] or not c["routes"]:
            await reply(interaction, "機体と路線の両方が必要です。")
            return
        options = [
            discord.SelectOption(
                label=f"#{p['id']} {p['model']}",
                description=f"現在: {p['route'] if p.get('route') else '未割当'}",
                value=str(p["id"]),
            )
            for p in c["planes"]
        ]

        async def step1(value):
            fresh = await self._fresh()
            plane = find_plane(fresh, int(value))
            route_opts = [
                discord.SelectOption(label=r, description=f"{round(route_dist(r))}km", value=r)
                for r in fresh["routes"] if fly_check(plane["model"], r) is None
            ]
            route_opts.append(discord.SelectOption(label="未割当にする", value="none"))

            async def step2(route_value):
                return await update_company(
                    self.owner_id, op_assign(plane["id"], None if route_value == "none" else route_value)
                )

            return (
                f"#{plane['id']} {plane['model']} の路線を選択してください（飛べない路線は表示されません）。",
                PickView(self.owner_id, "路線を選択", route_opts, step2, after=self.refresh),
            )

        await interaction.response.send_message(
            "路線を割り当てる機体を選択してください。",
            view=PickView(self.owner_id, "機体を選択", options, step1), ephemeral=True,
        )

    async def act_sell(self, interaction: discord.Interaction):
        await open_sell_menu(interaction, self.owner_id, after=self.refresh)

    async def act_borrow(self, interaction: discord.Interaction):
        await interaction.response.send_modal(AmountModal(self, "借入", borrow))

    async def act_repay(self, interaction: discord.Interaction):
        await interaction.response.send_modal(AmountModal(self, "返済", repay))


# ------------------------------------------
# /planes
# ------------------------------------------
class BuyView(OwnerView):
    def __init__(self, owner_id: int):
        super().__init__(owner_id, timeout=600)
        options = [
            discord.SelectOption(
                label=name,
                description=f"{fmt(spec['price'])} pt / {spec['seats']}席 / 航続{fmt(spec['range'])}km",
                value=name,
            )
            for name, spec in PLANES.items()
        ]
        self.select = discord.ui.Select(placeholder="購入する機材を選択", options=options)
        self.select.callback = self._on_select
        self.add_item(self.select)

    async def _on_select(self, interaction: discord.Interaction):
        model = self.select.values[0]
        spec = PLANES[model]

        async def action():
            return await buy_plane(self.owner_id, model)

        await interaction.response.send_message(
            f"{model} を {fmt(spec['price'])} pt で購入します。よろしいですか。",
            view=ConfirmView(self.owner_id, action), ephemeral=True,
        )


def planes_embed(c: dict, balance: int) -> discord.Embed:
    owned = defaultdict(int)
    for p in c["planes"]:
        owned[p["model"]] += 1
    owned_lines = [f"{m} x{n}" for m, n in owned.items()] or ["なし"]
    a380_names = "・".join(AIRPORTS[code][0] for code in ("HND", "NRT", "CTS", "FUK", "OKA", "SDJ"))
    shop_lines = []
    for name, s in PLANES.items():
        limit = f"就航可: {a380_names}のみ（同路線で他機材より旅客を優先）" if name == A380_MODEL else f"必要滑走路 {fmt(s['runway'])}m"
        shop_lines.append(
            f"{name}  {fmt(s['price'])} pt  {s['seats']}席  航続{fmt(s['range'])}km  {limit}"
        )
    e = discord.Embed(title="機材", color=COLOR)
    e.add_field(name=f"保有機体（所持ポイント {fmt(balance)} pt）", value="\n".join(owned_lines), inline=False)
    e.add_field(name="購入可能機材", value="\n".join(shop_lines), inline=False)
    return e


# ------------------------------------------
# Cog
# ------------------------------------------
class Airline(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        self.settle_loop.start()

    async def cog_unload(self):
        self.settle_loop.cancel()

    @tasks.loop(minutes=SETTLE_MINUTES)
    async def settle_loop(self):
        try:
            await self._settle_all()
        except Exception:
            traceback.print_exc()

    async def _settle_all(self):
        try:
            companies = await asyncio.to_thread(_all_companies)
        except Exception as e:
            print(f"[Airline] 会社データの取得に失敗しました: {e}")
            return
        valid = []
        for c in companies:
            try:
                compute_supply([c])
                valid.append(c)
            except Exception as e:
                print(f"[Airline] 不正な会社データをスキップしました ({c.get('owner')}): {e}")
        supply = compute_supply(valid)
        now = int(time.time())
        for c in valid:
            uid = str(c["owner"])
            try:
                events = await update_company(uid, lambda data: settle_company(data, supply, now))
                if events["net"] > 0:
                    await db.change_points(uid, events["net"], "運航収益", log=False)
                seized = await enforce_loan(uid, now)
            except Exception as e:
                print(f"[Airline] 集計に失敗しました ({uid}): {e}")
                continue
            if seized:
                try:
                    user = await self.bot.fetch_user(int(uid))
                    await user.send(
                        "借入の返済期限を過ぎたため、次の機体を売却して返済に充当しました。\n" + "\n".join(seized)
                    )
                except Exception:
                    pass

    @settle_loop.before_loop
    async def before_settle(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="airline", description="-")
    async def airline(self, interaction: discord.Interaction, user: discord.User = None):
        target = user or interaction.user
        c = await get_company(target.id)

        # 他のユーザーの会社は概要を表示するだけ
        if target.id != interaction.user.id:
            if c is None:
                await interaction.response.send_message("そのユーザーは航空会社を持っていません。", ephemeral=True)
                return
            await interaction.response.send_message(embed=build_embed(c, "overview"))
            return

        if c is None:
            await interaction.response.send_message(
                f"航空会社を持っていません。設立には {COMPANY_COST} pt が必要です。",
                view=CreateView(interaction.user.id, interaction),
                ephemeral=True,
            )
            return

        # 管理パネルは全員に見える形で表示（操作できるのは本人のみ）
        await interaction.response.defer()
        panel = AirlinePanel(interaction.user.id, interaction)
        panel.company = c
        balance = (await db.get_points(interaction.user.id))["points"]
        await interaction.followup.send(embed=build_embed(c, "overview", balance), view=panel)

    @app_commands.command(name="planes", description="-")
    async def planes(self, interaction: discord.Interaction):
        c = await get_company(interaction.user.id)
        if c is None:
            await interaction.response.send_message("先に /airline で航空会社を設立してください。", ephemeral=True)
            return
        balance = (await db.get_points(interaction.user.id))["points"]
        await interaction.response.send_message(
            embed=planes_embed(c, balance), view=BuyView(interaction.user.id), ephemeral=True
        )


    @app_commands.command(name="ranking", description="-")
    @app_commands.rename(kind="type")
    @app_commands.choices(kind=[
        app_commands.Choice(name="ポイント数", value="points"),
        app_commands.Choice(name="航空会社", value="airline"),
    ])
    async def ranking(self, interaction: discord.Interaction, kind: app_commands.Choice[str]):
        await interaction.response.defer()

        if kind.value == "points":
            rows = [(uid, pts) for uid, pts in await db.top_points(10) if pts >= 1]
            if not rows:
                await interaction.followup.send(embed=discord.Embed(
                    title="ポイントランキング", description="1ポイント以上の所持者はいません。", color=COLOR))
                return
            lines = []
            for rank, (uid, pts) in enumerate(rows, start=1):
                lines.append(f"{rank}. {await self._user_label(uid)}: {fmt(pts)} pt")
            await interaction.followup.send(embed=discord.Embed(
                title="ポイントランキング", description="\n".join(lines), color=COLOR))
            return

        companies = await asyncio.to_thread(_top_companies, 10)
        if not companies:
            await interaction.followup.send(embed=discord.Embed(
                title="航空会社ランキング", description="航空会社がありません。", color=COLOR))
            return
        lines = []
        for rank, c in enumerate(companies, start=1):
            owner = await self._user_label(c["owner"])
            lines.append(
                f"{rank}. {c['name']} ({owner}): 累計純利益 {fmt(c['total_profit'])} pt"
                f"  機体 {len(c['planes'])} 機  路線 {len(c['routes'])} 本"
            )
        await interaction.followup.send(embed=discord.Embed(
            title="航空会社ランキング", description="\n".join(lines), color=COLOR))

    async def _user_label(self, uid) -> str:
        try:
            user = self.bot.get_user(int(uid)) or await self.bot.fetch_user(int(uid))
            return discord.utils.escape_markdown(user.display_name)
        except Exception:
            return f"ユーザー({uid})"
