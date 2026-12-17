"""Ozon Seller API: POST /v3/finance/transaction/list (финансовые операции)."""
from .base import Report, Sale, kop, load_fixture, store_raw

SOURCE = "ozon.finance"
SALE_TYPE = "OperationAgentDeliveredToCustomer"
LOGISTICS = {"MarketplaceServiceItemDirectFlowLogistic", "MarketplaceServiceItemDelivToCustomer",
             "MarketplaceServiceItemDropoffPVZ", "MarketplaceServiceItemFulfillment"}
SKIP = {
    "ClientReturnAgentOperation": "возврат: в прототипе возвраты не учитываются",
    "MarketplaceMarketingActionCostOperation": "реклама по кампании: не привязана к конкретной продаже",
}


def fetch(dataset: str) -> dict:
    """Имитация POST /v3/finance/transaction/list. Боевой вариант: httpx.post(..., headers=Client-Id/Api-Key)."""
    return load_fixture(dataset, "ozon_transactions.json")


def parse(response: dict, conn, rep: Report) -> list:
    out = []
    for op in response["result"]["operations"]:
        op_id = str(op["operation_id"])
        rep.received += 1
        store_raw(conn, SOURCE, op_id, op, rep)
        if op["operation_type"] != SALE_TYPE:
            rep.skipped.append({"id": op_id, "reason": SKIP.get(op["operation_type"], f"тип {op['operation_type']} не обрабатывается")})
            continue
        skus = {str(i["sku"]) for i in op["items"]}
        if len(skus) != 1:
            rep.errors.append({"id": op_id, "reason": "в операции несколько разных SKU"})
            continue
        logistics = -sum(kop(s["price"]) for s in op["services"] if s["name"] in LOGISTICS)
        other = -sum(kop(s["price"]) for s in op["services"] if s["name"] not in LOGISTICS)
        out.append(Sale(external_id=op_id, date=op["operation_date"][:10], listing_id=skus.pop(),
                        qty=len(op["items"]),                       # в финансовом отчёте Ozon товар = одна строка items
                        revenue=kop(op["accruals_for_sale"]),
                        expenses={"commission": -kop(op["sale_commission"]), "logistics": logistics, "other": other},
                        source_ids=[op_id]))
    return out
