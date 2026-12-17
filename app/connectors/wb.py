"""Wildberries Statistics API: GET /api/v5/supplier/reportDetailByPeriod (отчёт о реализации).

Одна продажа в отчёте — несколько строк с общим srid: «Продажа» и отдельно «Логистика».
Строка логистики может прийти в другом отчёте позже продажи — тогда она дописывается к уже загруженной продаже.
"""
from collections import defaultdict

from .base import Expense, Report, Sale, kop, load_fixture, store_raw

SOURCE = "wb.reportDetail"


def fetch(dataset: str) -> list:
    """Имитация GET reportDetailByPeriod. Боевой вариант: httpx.get(..., headers=Authorization, params=dateFrom/dateTo/rrdid)."""
    return load_fixture(dataset, "wb_report.json")


def parse(response: list, conn, rep: Report) -> list:
    by_srid = defaultdict(list)
    for row in response:
        rep.received += 1
        store_raw(conn, SOURCE, str(row["rrd_id"]), row, rep)
        by_srid[row["srid"]].append(row)

    out = []
    for srid, rows in by_srid.items():
        sale = next((r for r in rows if r["supplier_oper_name"] == "Продажа"), None)
        logistics = [r for r in rows if r["supplier_oper_name"] == "Логистика"]
        for r in rows:
            if r["supplier_oper_name"] not in ("Продажа", "Логистика"):
                reason = "возврат: в прототипе возвраты не учитываются" if r["supplier_oper_name"] == "Возврат" \
                    else f"операция «{r['supplier_oper_name']}» не обрабатывается"
                rep.skipped.append({"id": str(r["rrd_id"]), "reason": reason})
        if sale:
            revenue = kop(sale["retail_price_withdisc_rub"])
            out.append(Sale(external_id=srid, date=sale["sale_dt"][:10], listing_id=str(sale["nm_id"]),
                            qty=sale["quantity"], revenue=revenue,
                            # всё, что WB удержал из цены продажи (комиссия с эквайрингом): цена − к перечислению
                            expenses={"commission": revenue - kop(sale["ppvz_for_pay"]),
                                      "logistics": sum(kop(r["delivery_rub"]) for r in logistics)},
                            source_ids=[str(r["rrd_id"]) for r in [sale, *logistics]]))
        elif logistics:
            out.append(Expense(srid, "logistics", sum(kop(r["delivery_rub"]) for r in logistics),
                               [str(r["rrd_id"]) for r in logistics]))
    return out
