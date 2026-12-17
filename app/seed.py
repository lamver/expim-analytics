"""Наборы данных.

task — ровно данные тестового задания (01–07.12), для сверки эталонных цифр.
demo — 24 товара с 01.07 по 07.12 (III квартал + IV до даты), выручка в миллиардах: дозакупки с ростом цен, дефицит, медленный
       остаток, убыточная позиция, сезонный пик (Чёрная пятница). Детерминирован.
"""
import datetime as dt
import random
import sqlite3

YEAR = 2026  # год в задании не указан — принимаем 2026
DATASETS = ("task", "demo")


def rub(x: float) -> int:
    """Рубли -> копейки."""
    return int(round(x * 100))


class Writer:
    def __init__(self, conn: sqlite3.Connection):
        self.c = conn
        conn.executemany("INSERT INTO marketplaces(code, name) VALUES (?, ?)",
                         [("ozon", "Ozon"), ("wb", "Wildberries")])

    def product(self, pid, sku, name, listings):
        self.c.execute("INSERT INTO products(id, sku, name) VALUES (?, ?, ?)", (pid, sku, name))
        self.c.executemany("INSERT INTO marketplace_listings(product_id, marketplace, external_id) VALUES (?, ?, ?)",
                           [(pid, mp, ext) for mp, ext in listings.items()])

    def purchase(self, op_date, pid, qty, unit_cost_kop):
        self.c.execute("INSERT INTO purchases(op_date, product_id, qty, unit_cost) VALUES (?, ?, ?, ?)",
                       (op_date, pid, qty, unit_cost_kop))

    def sale(self, op_date, mp, pid, qty, price_kop, com, log, ads):
        sid = self.c.execute(
            "INSERT INTO sales(op_date, marketplace, product_id, qty, unit_price) VALUES (?, ?, ?, ?, ?)",
            (op_date, mp, pid, qty, price_kop)).lastrowid
        self.c.executemany("INSERT INTO expenses(sale_id, kind, amount) VALUES (?, ?, ?)",
                           [(sid, k, v) for k, v in (("commission", com), ("logistics", log), ("ads", ads)) if v])


def seed_task(conn: sqlite3.Connection) -> None:
    w = Writer(conn)
    d = lambda dd: f"{YEAR}-12-{dd:02d}"
    w.product(1, "A-001", "Товар А", {"ozon": "1458722310", "wb": "145229871"})
    w.product(2, "B-001", "Товар Б", {"ozon": "1458722455"})
    for op_date, pid, qty, cost in [(d(1), 1, 1, 800), (d(3), 1, 3, 1000), (d(4), 2, 5, 600)]:
        w.purchase(op_date, pid, qty, rub(cost))
    for op_date, mp, pid, qty, price, (com, log, ads) in [
        (d(5), "ozon", 1, 2, 1500, (300, 100, 150)),
        (d(6), "wb",   1, 1, 1500, (150, 50, 100)),
        (d(7), "ozon", 2, 2, 1200, (240, 120, 80)),
    ]:
        w.sale(op_date, mp, pid, qty, rub(price), rub(com), rub(log), rub(ads))


# sku, название, закупка ₽, цена ₽, спрос шт./день, доля Ozon, реклама (мин, макс доля выручки),
# логистика ₽/шт., срок поставки дней, особенность
CATALOG = [
    ("TK-450",  "Термокружка 450 мл",            312.40,  899.00, 18, .55, (.03, .07),  62, 5, ""),
    ("KB-ORG",  "Органайзер для кабелей",          96.80,  349.00, 30, .60, (.02, .05),  45, 5, ""),
    ("YM-6",    "Коврик для йоги 6 мм",           640.00, 1590.00,  9, .50, (.04, .08),  98, 14, "дефицит: долгая поставка"),
    ("LMP-LED", "Настольная лампа LED",          1180.50, 2790.00,  6, .45, (.03, .06), 125, 6, ""),
    ("CNT-5",   "Набор контейнеров, 5 шт.",       420.00, 1090.00, 14, .55, (.03, .06),  88, 5, ""),
    ("NB-14",   "Чехол для ноутбука 14\"",        515.30, 1290.00,  7, .50, (.04, .08),  70, 6, ""),
    ("BTL-750", "Бутылка спортивная 750 мл",      188.00,  549.00, 22, .60, (.03, .07),  55, 5, ""),
    ("RL-33",   "Массажный ролик",                355.00,  990.00,  8, .50, (.03, .06),  76, 6, ""),
    ("PH-ST",   "Подставка для телефона",          74.90,  299.00, 35, .65, (.12, .18),  45, 5, "низкая маржа: дорогая реклама"),
    ("BP-20",   "Рюкзак городской 20 л",         1490.00, 3490.00,  5, .45, (.03, .06), 140, 7, ""),
    ("HM-12",   "Увлажнитель воздуха",           1890.00, 3990.00,  2, .50, (.05, .09), 150, 7, "залежавшийся остаток"),
    ("LB-RGB",  "Светодиодная лента 5 м",         410.00,  790.00, 16, .55, (.14, .20),  95, 5, "убыток: реклама и логистика"),
    ("CH-OFF",  "Кресло офисное",                4850.00, 10990.00, 3, .45, (.03, .06), 690, 10, ""),
    ("SC-AIR",  "Самокат складной",              5200.00, 11490.00, 2, .50, (.04, .07), 520, 12, ""),
    ("VC-RB",   "Робот-пылесос",                 8900.00, 18990.00, 3, .55, (.04, .08), 410, 8, ""),
    ("KT-EL",   "Электрочайник стеклянный",       890.00,  2190.00, 10, .55, (.03, .06), 160, 6, ""),
    ("PN-SET",  "Набор сковород, 3 шт.",         2150.00,  4890.00, 4, .50, (.03, .06), 260, 7, ""),
    ("TW-BT",   "Наушники беспроводные",         1290.00,  2990.00, 12, .60, (.05, .09), 60, 6, ""),
    ("PB-20K",  "Внешний аккумулятор 20000 мАч",  980.00,  2290.00, 11, .60, (.04, .08), 70, 6, ""),
    ("SW-FIT",  "Фитнес-браслет",                1420.00,  3290.00, 8, .55, (.05, .09), 60, 6, ""),
    ("BL-HD",   "Блендер погружной",             1650.00,  3790.00, 5, .50, (.03, .07), 180, 7, ""),
    ("DS-STD",  "Стол для ноутбука складной",    1980.00,  4290.00, 3, .45, (.04, .07), 340, 9, ""),
    ("PL-MEM",  "Подушка ортопедическая",        1120.00,  2690.00, 7, .50, (.04, .08), 190, 7, ""),
    ("GR-SET",  "Набор для гриля",               1340.00,  2590.00, 2, .50, (.08, .14), 210, 8, "сезонный: продажи падают к зиме"),
]
SCALE = 25  # множитель спроса: выручка за квартал ~ 1+ млрд ₽
COMMISSION = {"ozon": 0.19, "wb": 0.17}


def seed_demo(conn: sqlite3.Connection) -> None:
    rng = random.Random(2026)
    w = Writer(conn)
    start, end = dt.date(YEAR, 7, 1), dt.date(YEAR, 12, 7)
    black_friday = dt.date(YEAR, 11, 27)

    for pid, (sku, name, cost, price, demand, oz_share, ads_rng, logi, lead, note) in enumerate(CATALOG, 1):
        demand *= SCALE
        w.product(pid, sku, name, {"ozon": str(1460000000 + pid * 137), "wb": str(150000000 + pid * 7919)})
        stock = 0
        pending: tuple[dt.date, int] | None = None
        unit_cost = rub(cost)

        def buy(day, qty):
            nonlocal stock, unit_cost
            unit_cost = round(unit_cost * rng.uniform(1.0, 1.035))  # закупка дорожает
            w.purchase(day.isoformat(), pid, qty, unit_cost)
            stock += qty

        buy(start, 400 * SCALE if sku == "HM-12" else demand * 30)
        day = start
        while day <= end:
            if pending and pending[0] == day:
                buy(day, pending[1]); pending = None
            # спрос: шум, выходные, рост к декабрю, Чёрная пятница
            k = 1.15 if day.weekday() >= 5 else 1.0
            k *= 1 + (day - start).days / 400
            if sku == "GR-SET":  # сезонный товар: лето -> зима
                k *= max(0.15, 1.6 - (day - start).days / 90)
            if black_friday <= day <= black_friday + dt.timedelta(days=3):
                k *= 2.4
            want = max(0, round(rng.gauss(demand * k, demand * 0.35)))
            sold = min(want, stock)
            oz = round(sold * rng.uniform(oz_share - .1, oz_share + .1))
            for mp, q in (("ozon", oz), ("wb", sold - oz)):
                if q <= 0:
                    continue
                p = rub(price * rng.uniform(.96, 1.04) * (1 if mp == "ozon" else .98))
                rev = p * q
                w.sale(day.isoformat(), mp, pid, q, p, round(rev * COMMISSION[mp]), rub(logi) * q,
                       round(rev * rng.uniform(*ads_rng)))
            stock -= sold
            # дозаказ, когда остатка осталось на срок поставки + неделю
            if sku != "HM-12" and not pending and stock <= demand * (lead + 7):
                pending = (day + dt.timedelta(days=lead), int(round(demand * 30, -1)))
            day += dt.timedelta(days=1)


def seed(conn: sqlite3.Connection, dataset: str) -> None:
    (seed_demo if dataset == "demo" else seed_task)(conn)
