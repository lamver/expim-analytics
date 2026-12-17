"""EXPIM — прототип модуля управленческой аналитики."""
import datetime as dt
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db
from .api_docs import (DASHBOARD_EXAMPLE, DESCRIPTION, ERR_404, ERR_409, SALES_EXAMPLE, SWAGGER_UI, TAGS,
                       OZON_EXAMPLES, WB_EXAMPLES, Created, ImportReport, Ok, Product, Purchase, SaleSort, example)
from .connectors import CONNECTORS
from .connectors.base import Report, upsert
from .fifo import StockShortage, recalc_fifo

conn = db.connect()


@asynccontextmanager
async def lifespan(_app):
    db.ensure_db(conn)
    yield


app = FastAPI(title="EXPIM Analytics API", version="1.0.0", description=DESCRIPTION, openapi_tags=TAGS,
              swagger_ui_parameters=SWAGGER_UI, lifespan=lifespan)
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def no_stale_frontend(request, call_next):
    """Страница и статика всегда сверяются с сервером (ETag), чтобы после деплоя не висела старая версия."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response

K = 100  # копеек в рубле


def r(kop) -> float:
    return round((kop or 0) / K, 2)


def period(date_from: str | None, date_to: str | None) -> tuple[str, str]:
    lo, hi = conn.execute(
        "SELECT MIN(d), MAX(d) FROM (SELECT op_date d FROM purchases UNION ALL SELECT op_date FROM sales)"
    ).fetchone()
    return date_from or lo or "1970-01-01", date_to or hi or "2999-12-31"


# ---------- справочники ----------

@app.get("/api/meta", tags=["Аналитика"], summary="Справочники и границы данных")
def meta():
    """Товары, площадки, карточки товаров на площадках, первая и последняя дата операций, текущий набор данных."""
    lo, hi = period(None, None)
    return {
        "products": [dict(x) for x in conn.execute("SELECT id, sku, name FROM products ORDER BY name")],
        "marketplaces": [dict(x) for x in conn.execute("SELECT code, name FROM marketplaces")],
        "listings": [dict(x) for x in conn.execute(
            "SELECT product_id, marketplace, external_id FROM marketplace_listings")],
        "date_min": lo, "date_max": hi, "dataset": db.current_dataset(conn),
    }


# ---------- дашборд ----------

@app.get("/api/dashboard", tags=["Аналитика"], summary="Показатели за период", responses=example(DASHBOARD_EXAMPLE))
def dashboard(date_from: str | None = Query(None, description="Начало периода включительно, ГГГГ-ММ-ДД", examples=["2026-12-01"]),
              date_to: str | None = Query(None, description="Конец периода включительно, ГГГГ-ММ-ДД", examples=["2026-12-07"])):
    """KPI (выручка, себестоимость, расходы, маржа, остатки), расходы по видам, динамика по дням и площадкам,
    P&L по связкам товар × площадка (`rows`) и остатки по партиям на конец периода. Запрос `pnl_by_product_marketplace`
    из `app/reports.sql`."""
    df, dt_ = period(date_from, date_to)
    rows = [dict(x) for x in conn.execute(db.QUERIES["pnl_by_product_marketplace"],
                                          {"date_from": df, "date_to": dt_})]
    stock = [dict(x) for x in conn.execute(db.QUERIES["stock_at_date"], {"date_to": dt_})]

    def tot(key):
        return sum(x[key] for x in rows)

    expenses = {k: tot(k) for k in ("commission", "logistics", "ads", "other")}
    revenue, cogs, profit = tot("revenue"), tot("cogs"), tot("profit")
    stock_value = sum(s["qty_left"] * s["unit_cost"] for s in stock)

    stock_by_product: dict[int, dict] = {}
    for s in stock:
        if s["qty_left"] <= 0:
            continue
        p = stock_by_product.setdefault(s["product_id"], {
            "product_id": s["product_id"], "product": s["product"], "qty": 0, "value": 0, "batches": []})
        p["qty"] += s["qty_left"]
        p["value"] += s["qty_left"] * s["unit_cost"]
        p["batches"].append({"purchase_id": s["purchase_id"], "date": s["op_date"],
                             "qty": s["qty_left"], "unit_cost": r(s["unit_cost"]),
                             "value": r(s["qty_left"] * s["unit_cost"])})

    by_day = {}
    for x in conn.execute(db.QUERIES["daily_pnl"], {"date_from": df, "date_to": dt_}):
        by_day.setdefault(x["day"], {})[x["marketplace"]] = x
    mps = [m["code"] for m in conn.execute("SELECT code FROM marketplaces ORDER BY rowid")]
    daily = []
    d, end = dt.date.fromisoformat(df), dt.date.fromisoformat(dt_)
    while d <= end and len(daily) < 400:  # непрерывная ось: дни без продаж = 0
        per_mp = by_day.get(d.isoformat(), {})
        day = {k: sum(x[k] for x in per_mp.values()) for k in ("revenue", "cogs", "expenses")}
        daily.append({"date": d.isoformat(), "revenue": r(day["revenue"]), "cogs": r(day["cogs"]),
                      "expenses": r(day["expenses"]),
                      "profit": r(day["revenue"] - day["cogs"] - day["expenses"]),
                      "by_mp": {m: {"revenue": r(per_mp[m]["revenue"]) if m in per_mp else 0,
                                    "profit": r(per_mp[m]["revenue"] - per_mp[m]["cogs"] - per_mp[m]["expenses"]) if m in per_mp else 0}
                                for m in mps}})
        d += dt.timedelta(days=1)

    money = ("revenue", "cogs", "commission", "logistics", "ads", "other", "profit")
    return {
        "daily": daily,
        "period": {"from": df, "to": dt_},
        "kpi": {
            "revenue": r(revenue), "cogs": r(cogs), "expenses": r(sum(expenses.values())),
            "profit": r(profit), "margin": round(profit / revenue * 100, 1) if revenue else None,
            "qty": tot("qty"),
            "stock_value": r(stock_value), "stock_qty": sum(max(s["qty_left"], 0) for s in stock),
        },
        "expenses_by_kind": {k: r(v) for k, v in expenses.items()},
        "rows": [{**{k: (r(v) if k in money else v) for k, v in x.items()},
                  "margin": round(x["profit"] / x["revenue"] * 100, 1) if x["revenue"] else None}
                 for x in rows],
        "stock": [{**p, "value": r(p["value"])} for p in stock_by_product.values()],
    }


# ---------- операции и детализация ----------

SALE_SORT = {  # сортировка детализации: по дате или по вкладу в выбранный показатель
    "date": "op_date DESC, id DESC", "revenue": "revenue DESC", "profit": "profit DESC",
    "cogs": "cogs DESC", "mpexp": "exp_total DESC", "commission": "commission DESC",
    "logistics": "logistics DESC", "ads": "ads DESC",
}


@app.get("/api/sales", tags=["Операции"], summary="Продажи с расчётом маржи", responses=example(SALES_EXAMPLE))
def list_sales(date_from: str | None = Query(None, description="Начало периода включительно, ГГГГ-ММ-ДД", examples=["2026-12-01"]),
               date_to: str | None = Query(None, description="Конец периода включительно, ГГГГ-ММ-ДД", examples=["2026-12-07"]),
               product_id: int | None = Query(None, description="Только этот товар"),
               marketplace: Literal["ozon", "wb"] | None = Query(None, description="Только эта площадка"),
               sort: SaleSort = Query("date", description="date — новые сверху; остальное — по убыванию показателя (mpexp — все расходы площадки)"),
               limit: int = Query(50, ge=1, le=500, description="Размер страницы"),
               offset: int = Query(0, ge=0, description="Сколько записей пропустить")):
    """Продажи с расчётом по каждой: постранично, с итогами по всей выборке.
    Без N+1: агрегаты одним запросом, партии FIFO — одним запросом для страницы."""
    df, dt_ = period(date_from, date_to)
    where, args = ["s.op_date BETWEEN ? AND ?"], [df, dt_]
    if product_id:
        where.append("s.product_id = ?"); args.append(product_id)
    if marketplace:
        where.append("s.marketplace = ?"); args.append(marketplace)
    base = f"""
        WITH x AS (
          SELECT s.id, s.op_date, s.marketplace, s.external_id, s.product_id, p.name AS product, s.qty, s.unit_price,
                 s.qty * s.unit_price AS revenue,
                 COALESCE((SELECT SUM(a.qty * a.unit_cost) FROM fifo_allocations a WHERE a.sale_id = s.id), 0) AS cogs,
                 COALESCE((SELECT SUM(amount) FROM expenses e WHERE e.sale_id = s.id AND kind = 'commission'), 0) AS commission,
                 COALESCE((SELECT SUM(amount) FROM expenses e WHERE e.sale_id = s.id AND kind = 'logistics'), 0) AS logistics,
                 COALESCE((SELECT SUM(amount) FROM expenses e WHERE e.sale_id = s.id AND kind = 'ads'), 0) AS ads,
                 COALESCE((SELECT SUM(amount) FROM expenses e WHERE e.sale_id = s.id AND kind = 'other'), 0) AS other
          FROM sales s JOIN products p ON p.id = s.product_id
          WHERE {" AND ".join(where)}
        ), y AS (
          SELECT x.*, commission + logistics + ads + other AS exp_total,
                 revenue - cogs - commission - logistics - ads - other AS profit FROM x
        )"""
    total = conn.execute(base + """ SELECT COUNT(*) n, COALESCE(SUM(qty),0) qty, COALESCE(SUM(revenue),0) revenue,
        COALESCE(SUM(cogs),0) cogs, COALESCE(SUM(exp_total),0) exp_total, COALESCE(SUM(profit),0) profit FROM y""", args).fetchone()
    order = SALE_SORT.get(sort, SALE_SORT["date"])
    page = [dict(x) for x in conn.execute(base + f" SELECT * FROM y ORDER BY {order} LIMIT ? OFFSET ?", args + [limit, offset])]

    fifo: dict[int, list] = {}
    if page:
        ids = [x["id"] for x in page]
        for a in conn.execute(
                f"""SELECT a.sale_id, a.purchase_id, pu.op_date AS purchase_date, a.qty, a.unit_cost
                    FROM fifo_allocations a JOIN purchases pu ON pu.id = a.purchase_id
                    WHERE a.sale_id IN ({",".join("?" * len(ids))}) ORDER BY pu.op_date, pu.id""", ids):
            fifo.setdefault(a["sale_id"], []).append(
                {"purchase_id": a["purchase_id"], "purchase_date": a["purchase_date"], "qty": a["qty"],
                 "unit_cost": r(a["unit_cost"]), "amount": r(a["qty"] * a["unit_cost"])})
    return {
        "total": {"count": total["n"], "qty": total["qty"], "revenue": r(total["revenue"]), "cogs": r(total["cogs"]),
                  "expenses": r(total["exp_total"]), "profit": r(total["profit"])},
        "items": [{
            "id": x["id"], "date": x["op_date"], "marketplace": x["marketplace"], "external_id": x["external_id"],
            "product_id": x["product_id"],
            "product": x["product"], "qty": x["qty"], "unit_price": r(x["unit_price"]), "revenue": r(x["revenue"]),
            "cogs": r(x["cogs"]), "expenses": {k: r(x[k]) for k in ("commission", "logistics", "ads", "other") if x[k]},
            "expenses_total": r(x["exp_total"]), "profit": r(x["profit"]), "fifo": fifo.get(x["id"], []),
        } for x in page],
    }


@app.get("/api/purchases", tags=["Операции"], summary="Поступления (партии)", response_model=list[Purchase])
def list_purchases(date_from: str | None = Query(None, description="Начало периода включительно, ГГГГ-ММ-ДД", examples=["2026-12-01"]),
                   date_to: str | None = Query(None, description="Конец периода включительно, ГГГГ-ММ-ДД", examples=["2026-12-07"])):
    """Партии за период по дате поступления, с остатком непроданного по каждой."""
    df, dt_ = period(date_from, date_to)
    rows = conn.execute(
        """SELECT pu.*, p.name AS product,
                  pu.qty - COALESCE((SELECT SUM(qty) FROM fifo_allocations WHERE purchase_id = pu.id), 0) AS qty_left
           FROM purchases pu JOIN products p ON p.id = pu.product_id
           WHERE pu.op_date BETWEEN ? AND ? ORDER BY pu.op_date, pu.id""", (df, dt_)).fetchall()
    return [{"id": x["id"], "date": x["op_date"], "product_id": x["product_id"], "product": x["product"],
             "qty": x["qty"], "unit_cost": r(x["unit_cost"]), "amount": r(x["qty"] * x["unit_cost"]),
             "qty_left": x["qty_left"]} for x in rows]


class ProductIn(BaseModel):
    sku: str = Field(min_length=1, max_length=64, description="Артикул продавца, уникальный", examples=["TH-1000"])
    name: str = Field(min_length=1, max_length=200, examples=["Термос 1 л"])
    ozon_sku: str | None = Field(None, pattern=r"^\d{1,20}$", description="SKU товара на Ozon")
    wb_nm_id: str | None = Field(None, pattern=r"^\d{1,20}$", description="nmID карточки на Wildberries")


class PurchaseIn(BaseModel):
    date: dt.date = Field(description="Дата поступления", examples=["2026-12-08"])
    product_id: int = Field(examples=[1])
    qty: int = Field(gt=0, description="Количество, шт.", examples=[10])
    unit_cost: float = Field(ge=0, description="Цена закупки за единицу, ₽", examples=[950.50])


class SaleIn(BaseModel):
    date: dt.date = Field(description="Дата продажи", examples=["2026-12-08"])
    marketplace: Literal["ozon", "wb"] = Field(examples=["ozon"])
    product_id: int = Field(examples=[2])
    qty: int = Field(gt=0, description="Количество, шт.", examples=[1])
    unit_price: float = Field(ge=0, description="Цена продажи за единицу, ₽", examples=[1250])
    commission: float = Field(0, ge=0, description="Комиссия площадки за всю продажу, ₽", examples=[237.5])
    logistics: float = Field(0, ge=0, description="Логистика, ₽", examples=[95])
    ads: float = Field(0, ge=0, description="Реклама, отнесённая на продажу, ₽", examples=[0])


def write_and_recalc(fn):
    """Изменение + пересчёт FIFO в одной транзакции. Если остатка не хватает — откат."""
    try:
        result = fn()
        recalc_fifo(conn)
        conn.commit()
        return result
    except StockShortage as e:
        conn.rollback()
        raise HTTPException(409, str(e))
    except Exception:
        conn.rollback()
        raise


def check_product(pid: int):
    if not conn.execute("SELECT 1 FROM products WHERE id = ?", (pid,)).fetchone():
        raise HTTPException(404, "Товар не найден")


def save_product(p: ProductIn, pid: int | None = None) -> int:
    """Создание или изменение товара вместе с карточками на площадках. Идентификаторы не должны пересекаться."""
    sku, name = p.sku.strip(), p.name.strip()
    if conn.execute("SELECT 1 FROM products WHERE sku = ? AND id IS NOT ?", (sku, pid)).fetchone():
        raise HTTPException(409, f"Артикул {sku} уже есть в справочнике")
    listings = {"ozon": p.ozon_sku, "wb": p.wb_nm_id}
    for mp, ext in listings.items():
        if not ext:
            continue
        row = conn.execute("SELECT p.name FROM marketplace_listings l JOIN products p ON p.id = l.product_id "
                           "WHERE l.marketplace = ? AND l.external_id = ? AND l.product_id IS NOT ?", (mp, ext, pid)).fetchone()
        if row:
            raise HTTPException(409, f"{'SKU Ozon' if mp == 'ozon' else 'nmID WB'} {ext} уже привязан к товару «{row[0]}»")
    try:
        if pid is None:
            pid = conn.execute("INSERT INTO products(sku, name) VALUES (?, ?)", (sku, name)).lastrowid
        else:
            conn.execute("UPDATE products SET sku = ?, name = ? WHERE id = ?", (sku, name, pid))
            conn.execute("DELETE FROM marketplace_listings WHERE product_id = ?", (pid,))
        conn.executemany("INSERT INTO marketplace_listings(product_id, marketplace, external_id) VALUES (?, ?, ?)",
                         [(pid, mp, ext) for mp, ext in listings.items() if ext])
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return pid


@app.get("/api/products", tags=["Товары"], summary="Справочник товаров", response_model=list[Product])
def list_products():
    """Справочник товаров: карточки на площадках, число операций и текущий остаток."""
    rows = conn.execute("""
        SELECT p.id, p.sku, p.name,
               (SELECT external_id FROM marketplace_listings WHERE product_id = p.id AND marketplace = 'ozon') AS ozon_sku,
               (SELECT external_id FROM marketplace_listings WHERE product_id = p.id AND marketplace = 'wb') AS wb_nm_id,
               (SELECT COUNT(*) FROM purchases WHERE product_id = p.id) AS purchases,
               (SELECT COUNT(*) FROM sales WHERE product_id = p.id) AS sales,
               COALESCE((SELECT SUM(qty) FROM purchases WHERE product_id = p.id), 0)
             - COALESCE((SELECT SUM(qty) FROM sales WHERE product_id = p.id), 0) AS stock_qty
        FROM products p ORDER BY p.name""")
    return [dict(x) for x in rows]


@app.post("/api/products", status_code=201, tags=["Товары"], summary="Добавить товар", response_model=Created, responses=ERR_409)
def add_product(p: ProductIn):
    """Новый товар и его карточки на площадках (по ним коннекторы сопоставляют операции из API)."""
    return {"id": save_product(p)}


@app.put("/api/products/{product_id}", tags=["Товары"], summary="Изменить товар", response_model=Created, responses={**ERR_404, **ERR_409})
def update_product(product_id: int, p: ProductIn):
    """Изменение названия, артикула и карточек. Операции остаются за товаром, новые импорты идут по новым карточкам."""
    check_product(product_id)
    return {"id": save_product(p, product_id)}


@app.delete("/api/products/{product_id}", status_code=204, tags=["Товары"], summary="Удалить товар без операций", responses={**ERR_404, **ERR_409})
def delete_product(product_id: int):
    """Удалить можно только товар без операций: иначе потерялась бы история продаж и себестоимость."""
    check_product(product_id)
    n_p, n_s = conn.execute("SELECT (SELECT COUNT(*) FROM purchases WHERE product_id = ?), "
                            "(SELECT COUNT(*) FROM sales WHERE product_id = ?)", (product_id, product_id)).fetchone()
    if n_p or n_s:
        raise HTTPException(409, f"У товара есть операции (поступлений: {n_p}, продаж: {n_s}). "
                                 "Удалите их сначала — история продаж и себестоимость не должны пропадать молча")
    conn.execute("DELETE FROM marketplace_listings WHERE product_id = ?", (product_id,))
    conn.execute("DELETE FROM products WHERE id = ?", (product_id,))
    conn.commit()


@app.post("/api/purchases", status_code=201, tags=["Операции"], summary="Добавить поступление", response_model=Created, responses={**ERR_404, **ERR_409})
def add_purchase(p: PurchaseIn):
    """Новая партия встаёт в очередь FIFO по дате, в том числе задним числом: себестоимость более поздних продаж пересчитается."""
    check_product(p.product_id)
    return write_and_recalc(lambda: {"id": conn.execute(
        "INSERT INTO purchases(op_date, product_id, qty, unit_cost) VALUES (?, ?, ?, ?)",
        (p.date.isoformat(), p.product_id, p.qty, db.rub(p.unit_cost))).lastrowid})


@app.post("/api/sales", status_code=201, tags=["Операции"], summary="Добавить продажу", response_model=Created, responses={**ERR_404, **ERR_409})
def add_sale(s: SaleIn):
    """Себестоимость списывается по FIFO. Продажа сверх остатка на её дату отклоняется с 409."""
    check_product(s.product_id)

    def go():
        sid = conn.execute(
            "INSERT INTO sales(op_date, marketplace, product_id, qty, unit_price) VALUES (?, ?, ?, ?, ?)",
            (s.date.isoformat(), s.marketplace, s.product_id, s.qty, db.rub(s.unit_price))).lastrowid
        conn.executemany("INSERT INTO expenses(sale_id, kind, amount) VALUES (?, ?, ?)",
                         [(sid, k, db.rub(v)) for k, v in
                          (("commission", s.commission), ("logistics", s.logistics), ("ads", s.ads)) if v])
        return {"id": sid}
    return write_and_recalc(go)


@app.put("/api/sales/{sale_id}", tags=["Операции"], summary="Изменить продажу", response_model=Created, responses={**ERR_404, **ERR_409})
def update_sale(sale_id: int, s: SaleIn):
    """Правка продажи: FIFO пересчитывается целиком, поэтому меняются и её себестоимость, и соседние продажи.
    Если после правки остатка не хватает — 409 и откат."""
    if not conn.execute("SELECT 1 FROM sales WHERE id = ?", (sale_id,)).fetchone():
        raise HTTPException(404, "Продажа не найдена")
    check_product(s.product_id)

    def go():
        conn.execute("UPDATE sales SET op_date = ?, marketplace = ?, product_id = ?, qty = ?, unit_price = ? WHERE id = ?",
                     (s.date.isoformat(), s.marketplace, s.product_id, s.qty, db.rub(s.unit_price), sale_id))
        # прочие расходы (например, услуги Ozon из импорта) форма не показывает — их не трогаем
        conn.execute("DELETE FROM expenses WHERE sale_id = ? AND kind IN ('commission', 'logistics', 'ads')", (sale_id,))
        conn.executemany("INSERT INTO expenses(sale_id, kind, amount) VALUES (?, ?, ?)",
                         [(sale_id, k, db.rub(v)) for k, v in
                          (("commission", s.commission), ("logistics", s.logistics), ("ads", s.ads)) if v])
        return {"id": sale_id}
    return write_and_recalc(go)


@app.put("/api/purchases/{purchase_id}", tags=["Операции"], summary="Изменить поступление", response_model=Created, responses={**ERR_404, **ERR_409})
def update_purchase(purchase_id: int, p: PurchaseIn):
    """Правка партии (дата, товар, количество, цена). Себестоимость всех продаж из неё пересчитывается по FIFO;
    если партию уменьшили ниже уже проданного — 409 и откат."""
    if not conn.execute("SELECT 1 FROM purchases WHERE id = ?", (purchase_id,)).fetchone():
        raise HTTPException(404, "Поступление не найдено")
    check_product(p.product_id)
    return write_and_recalc(lambda: (conn.execute(
        "UPDATE purchases SET op_date = ?, product_id = ?, qty = ?, unit_cost = ? WHERE id = ?",
        (p.date.isoformat(), p.product_id, p.qty, db.rub(p.unit_cost), purchase_id)), {"id": purchase_id})[1])


@app.delete("/api/sales/{sale_id}", status_code=204, tags=["Операции"], summary="Удалить продажу")
def delete_sale(sale_id: int):
    """Удаляет продажу вместе с её расходами, FIFO пересчитывается."""
    write_and_recalc(lambda: conn.execute("DELETE FROM sales WHERE id = ?", (sale_id,)))


@app.delete("/api/purchases/{purchase_id}", status_code=204, tags=["Операции"], summary="Удалить поступление", responses=ERR_409)
def delete_purchase(purchase_id: int):
    """Если из партии уже продавали и другого остатка не хватает — 409 и откат."""
    # Удаление партии может оставить уже проданный товар без себестоимости -> 409 и откат
    write_and_recalc(lambda: conn.execute("DELETE FROM purchases WHERE id = ?", (purchase_id,)))


def run_import(mp: str, payload):
    """Общий путь импорта: сырой ответ -> raw_events -> нормализация -> идемпотентная запись -> пересчёт FIFO."""
    c = CONNECTORS[mp]
    response = payload if payload is not None else c.fetch(db.current_dataset(conn))
    rep = Report()

    def go():
        try:
            items = c.parse(response, conn, rep)
        except (KeyError, TypeError) as e:
            raise HTTPException(422, f"Ответ не в формате {mp}: нет поля {e}")
        upsert(conn, mp, c.SOURCE, items, rep)
        return rep.as_dict()
    return write_and_recalc(go)


IMPORT_ERRORS = {**ERR_409, 422: {"description": "Тело не в формате площадки"}}
IMPORT_NOTE = ("Без тела берётся имитация ответа площадки для текущего набора данных (`fixtures/`). "
               "Повторный вызов ничего не дублирует, изменённые операции обновляются. Возвраты и реклама "
               "без привязки к продаже пропускаются с причиной, неизвестные артикулы — в `errors`.")


@app.post("/api/import/ozon", tags=["Интеграции"], summary="Загрузить операции Ozon", response_model=ImportReport,
          responses=IMPORT_ERRORS, description="Формат Ozon Seller API `POST /v3/finance/transaction/list`. " + IMPORT_NOTE)
def import_ozon(payload: dict | None = Body(None, openapi_examples=OZON_EXAMPLES,
                                            description="Ответ Ozon `{result: {operations: [...]}}`. Можно не передавать.")):
    return run_import("ozon", payload)


@app.post("/api/import/wb", tags=["Интеграции"], summary="Загрузить операции Wildberries", response_model=ImportReport,
          responses=IMPORT_ERRORS, description="Формат WB Statistics API `GET /api/v5/supplier/reportDetailByPeriod`: "
                                               "строки «Продажа» и «Логистика» склеиваются по `srid`. " + IMPORT_NOTE)
def import_wb(payload: list[dict] | None = Body(None, openapi_examples=WB_EXAMPLES,
                                                description="Массив строк отчёта о реализации. Можно не передавать.")):
    return run_import("wb", payload)


@app.get("/mock/ozon/v3/finance/transaction/list", include_in_schema=False)  # чтобы открыть ответ в браузере
@app.post("/mock/ozon/v3/finance/transaction/list", tags=["Имитация API площадок"],
          summary="Ozon: POST /v3/finance/transaction/list")
def mock_ozon():
    """Имитация ответа Ozon Seller API для текущего набора данных."""
    return CONNECTORS["ozon"].fetch(db.current_dataset(conn))


@app.get("/mock/wb/api/v5/supplier/reportDetailByPeriod", tags=["Имитация API площадок"],
         summary="WB: GET /api/v5/supplier/reportDetailByPeriod")
def mock_wb():
    """Имитация ответа Wildberries Statistics API для текущего набора данных."""
    return CONNECTORS["wb"].fetch(db.current_dataset(conn))


@app.post("/api/reset", tags=["Служебное"], summary="Пересоздать данные", response_model=Ok)
def reset(dataset: Literal["task", "demo"] | None = Query(None, description="task — данные задания, demo — большой набор; без параметра — текущий")):
    """Пересоздать базу: task — данные задания, demo — большой демо-набор."""
    db.reset(conn, dataset)
    return {"ok": True}


@app.get("/healthz", tags=["Служебное"], summary="Проверка состояния", response_model=Ok)
def healthz():
    """Для health check Render: отвечает, если база доступна."""
    conn.execute("SELECT 1").fetchone()
    return {"ok": True}


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")
