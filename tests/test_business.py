"""Тесты ключевой бизнес-логики: FIFO, итоговые показатели, правки задним числом.

Эталон проверяется на наборе «Задание», согласованность — на большом наборе «Демо».
"""
import pytest

from app.fifo import StockShortage, allocate
from conftest import DEC, TASK, kpi


# ---- 1. Чистая функция FIFO ----

def test_fifo_takes_oldest_batches_first():
    purchases = [{"id": 1, "op_date": "2026-12-01", "qty": 1, "unit_cost": 800},
                 {"id": 2, "op_date": "2026-12-03", "qty": 3, "unit_cost": 1000}]
    sales = [{"id": 10, "op_date": "2026-12-05", "qty": 2},
             {"id": 11, "op_date": "2026-12-06", "qty": 1}]
    assert allocate(purchases, sales) == [
        (10, 1, 1, 800), (10, 2, 1, 1000),  # продажа 05.12: 1×800 + 1×1000
        (11, 2, 1, 1000),                   # продажа 06.12: 1×1000
    ]


def test_fifo_rejects_overselling():
    with pytest.raises(StockShortage):
        allocate([{"id": 1, "op_date": "2026-12-01", "qty": 1, "unit_cost": 800}],
                 [{"id": 10, "op_date": "2026-12-02", "qty": 2}])


# ---- 2. Итоги на данных задания (сверены вручную) ----

def test_totals_on_task_data(client):
    d = client.get("/api/dashboard", params=TASK).json()
    k = d["kpi"]
    assert (k["revenue"], k["cogs"], k["expenses"], k["profit"]) == (6900, 4000, 1290, 1610)
    assert k["margin"] == 23.3
    assert k["stock_value"] == 2800  # А: 1×1000, Б: 3×600
    by = {(x["product"], x["marketplace"]): x["profit"] for x in d["rows"]}
    assert by == {("Товар А", "ozon"): 650, ("Товар А", "wb"): 200, ("Товар Б", "ozon"): 760}


def test_demo_dataset_is_consistent(client):
    # Демо: 24 товара, выручка в миллиардах за квартал, FIFO без дефицита
    client.post("/api/reset?dataset=demo")
    q4 = kpi(client, {"date_from": "2026-10-01", "date_to": "2026-12-31"})
    assert q4["revenue"] > 1e9
    total = client.get("/api/sales", params={"limit": 1}).json()["total"]
    d = client.get("/api/dashboard", params={"date_from": "2026-07-01", "date_to": "2026-12-31"}).json()
    # итоги постраничного API совпадают с дашбордом
    assert total["revenue"] == pytest.approx(d["kpi"]["revenue"], abs=0.01)
    assert total["profit"] == pytest.approx(d["kpi"]["profit"], abs=0.01)
    assert total["qty"] == d["kpi"]["qty"]
    assert len(client.get("/api/meta").json()["products"]) == 24


def test_period_filter_does_not_break_fifo(client):
    # Фильтр 06.12–07.12 не должен "сдвигать" партии: WB-продажа А по-прежнему стоит 1000, а не 800
    d = client.get("/api/dashboard", params={"date_from": "2026-12-06", "date_to": "2026-12-07"}).json()
    by = {(x["product"], x["marketplace"]): x["cogs"] for x in d["rows"]}
    assert by == {("Товар А", "wb"): 1000, ("Товар Б", "ozon"): 1200}


# ---- 3. Добавление операций и пересчёт ----

def test_backdated_purchase_recalculates_fifo(client):
    # Партия задним числом 02.12 по 500 ₽: продажа 05.12 теперь берёт 800 + 500
    assert client.post("/api/purchases", json={"date": "2026-12-02", "product_id": 1,
                                               "qty": 1, "unit_cost": 500}).status_code == 201
    k = kpi(client)
    assert k["cogs"] == (800 + 500) + 1000 + 1200  # 05.12: 800+500, 06.12 WB: 1000, Б: 2×600
    assert k["stock_value"] == 2000 + 1800  # у А осталось 2×1000


def test_oversell_is_rejected_and_nothing_changes(client):
    before = kpi(client, {})
    r = client.post("/api/sales", json={"date": "2026-12-08", "marketplace": "wb", "product_id": 1,
                                        "qty": 5, "unit_price": 1500})
    assert r.status_code == 409
    assert kpi(client, {}) == before


def test_new_sale_updates_profit(client):
    r = client.post("/api/sales", json={"date": "2026-12-08", "marketplace": "wb", "product_id": 2,
                                        "qty": 1, "unit_price": 1100, "commission": 100})
    assert r.status_code == 201
    k = kpi(client, DEC)
    assert k["profit"] == 1610 + (1100 - 600 - 100)
    assert k["stock_value"] == 2800 - 600


def test_sales_api_paginates_and_sorts(client):
    r = client.get("/api/sales", params={**TASK, "limit": 2, "sort": "profit"}).json()
    assert r["total"]["count"] == 3 and len(r["items"]) == 2
    assert [x["profit"] for x in r["items"]] == [760, 650]           # крупнейшие по марже
    assert r["items"][1]["fifo"][0]["unit_cost"] == 800               # партии FIFO в ответе


def test_daily_dynamics_split_by_marketplace(client):
    daily = {d["date"]: d for d in client.get("/api/dashboard", params=TASK).json()["daily"]}
    assert daily["2026-12-05"]["by_mp"]["ozon"] == {"revenue": 3000, "profit": 650}
    assert daily["2026-12-06"]["by_mp"] == {"ozon": {"revenue": 0, "profit": 0}, "wb": {"revenue": 1500, "profit": 200}}
    for d in daily.values():  # разрез по площадкам сходится с итогом дня
        assert sum(x["revenue"] for x in d["by_mp"].values()) == pytest.approx(d["revenue"])
        assert sum(x["profit"] for x in d["by_mp"].values()) == pytest.approx(d["profit"])


def test_new_product_can_be_bought_sold_and_imported(client):
    r = client.post("/api/products", json={"sku": "TH-1000", "name": "Термос 1 л", "wb_nm_id": "150190001"})
    assert r.status_code == 201
    pid = r.json()["id"]
    assert {"id": pid, "sku": "TH-1000", "name": "Термос 1 л"} in client.get("/api/meta").json()["products"]
    assert client.post("/api/purchases", json={"date": "2026-12-08", "product_id": pid, "qty": 10, "unit_cost": 700}).status_code == 201
    assert client.post("/api/sales", json={"date": "2026-12-09", "marketplace": "wb", "product_id": pid,
                                           "qty": 4, "unit_price": 1500, "commission": 255}).status_code == 201
    k = kpi(client, {"date_from": "2026-12-09", "date_to": "2026-12-09"})
    assert (k["revenue"], k["cogs"], k["profit"]) == (6000, 2800, 2945)
    # карточка WB сразу работает для импорта: операция по этому nmID сопоставляется с новым товаром
    row = {**client.get("/mock/wb/api/v5/supplier/reportDetailByPeriod").json()[0],
           "nm_id": 150190001, "srid": "new-product-sale", "rrd_id": 777, "sale_dt": "2026-12-10T00:00:00Z"}
    assert client.post("/api/import/wb", json=[row]).json()["added"] == 1


def test_duplicate_product_identifiers_are_rejected(client):
    assert client.post("/api/products", json={"sku": "A-001", "name": "Дубль"}).status_code == 409
    r = client.post("/api/products", json={"sku": "NEW-1", "name": "Новый", "ozon_sku": "1458722310"})
    assert r.status_code == 409 and "Товар А" in r.json()["detail"]
    assert client.post("/api/products", json={"sku": "NEW-2", "name": "Новый", "wb_nm_id": "abc"}).status_code == 422
    assert len(client.get("/api/meta").json()["products"]) == 2


def test_edit_product_keeps_operations_and_moves_marketplace_card(client):
    # Товар А: меняем название и nmID WB — продажи остаются за товаром, импорт идёт по новой карточке
    r = client.put("/api/products/1", json={"sku": "A-001", "name": "Товар А (новое фото)",
                                             "ozon_sku": "1458722310", "wb_nm_id": "145229999"})
    assert r.status_code == 200
    p = next(x for x in client.get("/api/products").json() if x["id"] == 1)
    assert (p["name"], p["wb_nm_id"], p["sales"]) == ("Товар А (новое фото)", "145229999", 2)
    assert kpi(client)["revenue"] == 6900                         # история не изменилась
    old_card = client.post("/api/import/wb").json()                # в имитации — старый nmID 145229871
    assert old_card["added"] == 0 and "145229871" in old_card["errors"][0]["reason"]
    # нельзя забрать артикул или карточку у другого товара
    assert client.put("/api/products/1", json={"sku": "B-001", "name": "x"}).status_code == 409
    assert client.put("/api/products/1", json={"sku": "A-001", "name": "x", "ozon_sku": "1458722455"}).status_code == 409
    assert client.put("/api/products/999", json={"sku": "Z", "name": "z"}).status_code == 404


def test_delete_product_only_without_operations(client):
    r = client.delete("/api/products/2")
    assert r.status_code == 409 and "поступлений: 1, продаж: 1" in r.json()["detail"]
    pid = client.post("/api/products", json={"sku": "TMP-1", "name": "Ошибочно заведён", "ozon_sku": "1460009999"}).json()["id"]
    assert client.delete(f"/api/products/{pid}").status_code == 204
    assert [x["id"] for x in client.get("/api/products").json()] == [1, 2]
    # освободившуюся карточку можно отдать другому товару
    assert client.post("/api/products", json={"sku": "TMP-2", "name": "Новый", "ozon_sku": "1460009999"}).status_code == 201


SALE_1 = {"date": "2026-12-05", "marketplace": "ozon", "product_id": 1, "qty": 2, "unit_price": 1500,
          "commission": 300, "logistics": 100, "ads": 150}       # продажа задания 05.12, Ozon, Товар А


def test_edit_sale_recalculates_fifo_for_following_sales(client):
    # 05.12 продали не 2, а 1 шт.: она берёт партию 800, а продажа WB 06.12 — партию 1000 (было: тоже 1000)
    assert client.put("/api/sales/1", json={**SALE_1, "qty": 1}).status_code == 200
    k = kpi(client)
    assert (k["revenue"], k["cogs"], k["profit"], k["stock_value"]) == (5400, 3000, 1110, 3800)
    s = {x["id"]: x for x in client.get("/api/sales", params=TASK).json()["items"]}
    assert [a["unit_cost"] for a in s[1]["fifo"]] == [800] and [a["unit_cost"] for a in s[2]["fifo"]] == [1000]
    # правка, после которой товара не хватает, отклоняется целиком
    r = client.put("/api/sales/2", json={"date": "2026-12-06", "marketplace": "wb", "product_id": 1, "qty": 5, "unit_price": 1500})
    assert r.status_code == 409
    assert kpi(client)["profit"] == 1110


def test_edit_sale_changes_expenses(client):
    client.put("/api/sales/1", json={**SALE_1, "ads": 0, "commission": 450})
    k = kpi(client)
    assert (k["expenses"], k["profit"]) == (1290 - 150 + 150, 1610)  # реклама −150, комиссия +150
    assert client.get("/api/dashboard", params=TASK).json()["expenses_by_kind"]["ads"] == 180


def test_edit_purchase_recalculates_cost_and_guards_sold_qty(client):
    p1 = {"date": "2026-12-01", "product_id": 1, "qty": 1, "unit_cost": 900}
    assert client.put("/api/purchases/1", json=p1).status_code == 200      # 800 → 900
    assert kpi(client)["profit"] == 1510
    # партию 03.12 нельзя уменьшить до 1 шт.: из неё уже продано 2
    r = client.put("/api/purchases/2", json={"date": "2026-12-03", "product_id": 1, "qty": 1, "unit_cost": 1000})
    assert r.status_code == 409
    assert kpi(client)["profit"] == 1510


def test_edit_missing_operation_is_404(client):
    assert client.put("/api/sales/999", json=SALE_1).status_code == 404
    assert client.put("/api/purchases/999", json={"date": "2026-12-01", "product_id": 1, "qty": 1, "unit_cost": 1}).status_code == 404


def test_api_documentation_is_published(client):
    spec = client.get("/openapi.json").json()
    assert spec["info"]["title"] == "EXPIM Analytics API"
    tags = {t for ops in spec["paths"].values() for op in ops.values() for t in op["tags"]}
    assert tags == {"Аналитика", "Операции", "Товары", "Интеграции", "Имитация API площадок", "Служебное"}
    assert all(op.get("summary") for ops in spec["paths"].values() for op in ops.values())
    assert "/" not in spec["paths"]
    assert client.get("/docs").status_code == 200 and client.get("/redoc").status_code == 200
