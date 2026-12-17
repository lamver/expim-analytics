"""Импорт из API площадок (имитация ответов): сопоставление, идемпотентность, правки задним числом."""
import copy

import pytest

IMPORT_DAY = {"date_from": "2026-12-08", "date_to": "2026-12-08"}


def sales_on(client, mp, params=IMPORT_DAY):
    return client.get("/api/sales", params={**params, "marketplace": mp}).json()["items"]


def wb_response(client):
    return client.get("/mock/wb/api/v5/supplier/reportDetailByPeriod").json()


def test_ozon_operations_are_mapped_and_explained(client):
    r = client.post("/api/import/ozon").json()
    assert (r["received"], r["added"]) == (4, 1)
    assert sorted(x["reason"].split(":")[0] for x in r["skipped"]) == ["возврат", "реклама по кампании"]
    assert r["errors"] == [{"id": "31790011317", "reason": "артикул 1458799999 не сопоставлен с товаром"}]
    [s] = sales_on(client, "ozon")
    assert (s["product"], s["qty"], s["revenue"]) == ("Товар Б", 1, 1250)
    assert s["expenses"] == {"commission": 237.5, "logistics": 95}
    assert s["cogs"] == 600 and s["profit"] == 317.5          # партия Б по 600 ₽ — по FIFO


def test_wb_sale_and_logistics_rows_are_merged_by_srid(client):
    r = client.post("/api/import/wb").json()
    assert (r["received"], r["added"], len(r["skipped"])) == (3, 1, 1)
    [s] = sales_on(client, "wb")
    # комиссия WB = цена продажи − к перечислению продавцу; логистика — отдельной строкой отчёта
    assert s["expenses"] == {"commission": 223.5, "logistics": 48}
    assert s["profit"] == 1490 - 1000 - 223.5 - 48


def test_repeated_import_does_not_duplicate(client):
    for mp in ("ozon", "wb"):
        client.post(f"/api/import/{mp}")
    before = client.get("/api/sales", params={"limit": 1}).json()["total"]
    for mp in ("ozon", "wb"):
        r = client.post(f"/api/import/{mp}").json()
        assert (r["raw_new"], r["raw_changed"], r["added"], r["updated"]) == (0, 0, 0, 0)
    assert client.get("/api/sales", params={"limit": 1}).json()["total"] == before


def test_changed_operation_updates_sale_and_profit(client):
    resp = wb_response(client)
    client.post("/api/import/wb", json=resp)
    changed = copy.deepcopy(resp)
    changed[0]["retail_price_withdisc_rub"] = 1590.00            # площадка пересчитала цену задним числом
    changed[0]["ppvz_for_pay"] = 1350.00
    r = client.post("/api/import/wb", json=changed).json()
    assert (r["raw_changed"], r["updated"], r["added"]) == (1, 1, 0)
    [s] = sales_on(client, "wb")
    assert (s["revenue"], s["expenses"]["commission"]) == (1590, 240)
    assert s["profit"] == 1590 - 1000 - 240 - 48


def test_logistics_arriving_in_later_report(client):
    resp = wb_response(client)
    sale_row, logistics_row = resp[0], resp[1]
    client.post("/api/import/wb", json=[sale_row])
    assert "logistics" not in sales_on(client, "wb")[0]["expenses"]
    r = client.post("/api/import/wb", json=[logistics_row]).json()
    assert r["updated"] == 1
    assert sales_on(client, "wb")[0]["expenses"]["logistics"] == 48
    orphan = {**logistics_row, "rrd_id": 1, "srid": "unknown-srid"}
    r = client.post("/api/import/wb", json=[orphan]).json()
    assert r["errors"] and "ещё не загружена" in r["errors"][0]["reason"]


def test_import_that_oversells_is_rolled_back(client):
    resp = client.post("/mock/ozon/v3/finance/transaction/list").json()
    big = copy.deepcopy(resp)
    sale = big["result"]["operations"][0]
    sale["items"] = sale["items"] * 5                               # 5 шт. Товара Б при остатке 3
    r = client.post("/api/import/ozon", json=big)
    assert r.status_code == 409
    assert sales_on(client, "ozon") == []
    assert client.post("/api/import/ozon").json()["raw_new"] == 4  # сырые данные тоже откатились


@pytest.mark.parametrize("mp", ["ozon", "wb"])
def test_demo_fixtures_match_demo_catalog(client, mp):
    client.post("/api/reset?dataset=demo")
    r = client.post(f"/api/import/{mp}").json()
    assert r["added"] == 2
    assert len(r["errors"]) == (1 if mp == "ozon" else 0)        # один SKU нарочно не из справочника


def test_wrong_format_is_rejected(client):
    assert client.post("/api/import/ozon", json={"items": []}).status_code == 422
