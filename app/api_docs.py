"""Описание API для OpenAPI / Swagger UI (/docs) и ReDoc (/redoc): тексты, группы, модели ответов."""
from typing import Literal

from pydantic import BaseModel, Field

DESCRIPTION = """
Прототип модуля управленческой аналитики для продавца на Ozon и Wildberries:
себестоимость по **FIFO**, выручка, расходы площадок, маржа и остатки.

**Деньги.** В базе хранятся в копейках (целые числа), в API передаются в рублях с копейками.

**Период.** `date_from` / `date_to` в формате `ГГГГ-ММ-ДД`, обе даты включительно. Если не заданы, берётся весь
диапазон данных. Период фильтрует только продажи. Себестоимость всегда считается по FIFO на всей истории партий.

**Пересчёт.** Любая запись (поступление, продажа, правка, удаление, импорт) идёт в одной транзакции
с полным пересчётом FIFO. Если после изменения товара не хватает (продажа сверх остатка, партия меньше
уже проданного), изменение откатывается и возвращается **409**.

**Коды ответов:** `404` — объект не найден, `409` — конфликт (нехватка остатка, занятый артикул,
у товара есть операции), `422` — неверные входные данные.

**Наборы данных:** `task` — ровно данные тестового задания, `demo` — 24 товара с 01.07, выручка в миллиардах.
Переключаются через `POST /api/reset?dataset=…`.

[Интерфейс](/) · [ReDoc](/redoc) · [openapi.json](/openapi.json)
"""

TAGS = [
    {"name": "Аналитика", "description": "Показатели, динамика, юнит-экономика и остатки за период."},
    {"name": "Операции", "description": "Поступления (партии FIFO) и продажи с расходами площадок. Любое изменение пересчитывает FIFO."},
    {"name": "Товары", "description": "Справочник товаров и их карточек на площадках (SKU Ozon, nmID WB)."},
    {"name": "Интеграции", "description": "Загрузка операций из API площадок: сырой ответ → `raw_events` → продажи и расходы. Идемпотентно."},
    {"name": "Имитация API площадок", "description": "Сохранённые ответы в формате Ozon Seller API и WB Statistics API — источник для импорта в прототипе."},
    {"name": "Служебное", "description": "Пересоздание данных и проверка состояния."},
]

SWAGGER_UI = {"docExpansion": "list", "defaultModelsExpandDepth": 0, "displayRequestDuration": True,
              "filter": True, "tryItOutEnabled": True, "persistAuthorization": False}

SaleSort = Literal["date", "revenue", "profit", "cogs", "mpexp", "commission", "logistics", "ads"]

ERR_404 = {404: {"description": "Объект не найден"}}
ERR_409 = {409: {"description": "Изменение откатилось: не хватает остатка для FIFO или конфликт идентификаторов",
                 "content": {"application/json": {"example": {
                     "detail": "Не хватает товара «Товар Б» на 08.12.2026: нужно 5 шт., в наличии 3 шт."}}}}}


class Created(BaseModel):
    id: int = Field(description="Идентификатор созданной или изменённой записи", examples=[42])


class Ok(BaseModel):
    ok: bool = True


class Product(BaseModel):
    id: int
    sku: str = Field(description="Артикул продавца", examples=["A-001"])
    name: str = Field(examples=["Товар А"])
    ozon_sku: str | None = Field(description="SKU на Ozon", examples=["1458722310"])
    wb_nm_id: str | None = Field(description="nmID на Wildberries", examples=["145229871"])
    purchases: int = Field(description="Число поступлений")
    sales: int = Field(description="Число продаж")
    stock_qty: int = Field(description="Текущий остаток, шт.")


class Purchase(BaseModel):
    id: int
    date: str = Field(examples=["2026-12-03"])
    product_id: int
    product: str = Field(examples=["Товар А"])
    qty: int = Field(examples=[3])
    unit_cost: float = Field(description="Цена закупки за единицу, ₽", examples=[1000])
    amount: float = Field(description="Сумма партии, ₽", examples=[3000])
    qty_left: int = Field(description="Не продано из партии на сегодня, шт.", examples=[1])


class ImportIssue(BaseModel):
    id: str = Field(description="Идентификатор записи у площадки (operation_id Ozon, rrd_id / srid WB)")
    reason: str


class ImportReport(BaseModel):
    received: int = Field(description="Записей в ответе API")
    raw_new: int = Field(description="Новых сырых записей в raw_events")
    raw_changed: int = Field(description="Сырых записей, изменившихся с прошлой загрузки")
    added: int = Field(description="Добавлено продаж")
    updated: int = Field(description="Обновлено продаж или расходов")
    unchanged: int = Field(description="Уже были загружены без изменений")
    skipped: list[ImportIssue] = Field(description="Осознанно не загружено (возвраты, реклама без привязки к продаже)")
    errors: list[ImportIssue] = Field(description="Требует внимания: не сопоставлено с товаром или продажей")

    model_config = {"json_schema_extra": {"example": {
        "received": 4, "raw_new": 4, "raw_changed": 0, "added": 1, "updated": 0, "unchanged": 0,
        "skipped": [{"id": "31790011290", "reason": "возврат: в прототипе возвраты не учитываются"}],
        "errors": [{"id": "31790011317", "reason": "артикул 1458799999 не сопоставлен с товаром"}]}}}


DASHBOARD_EXAMPLE = {
    "period": {"from": "2026-12-01", "to": "2026-12-07"},
    "kpi": {"revenue": 6900, "cogs": 4000, "expenses": 1290, "profit": 1610, "margin": 23.3, "qty": 5,
            "stock_value": 2800, "stock_qty": 4},
    "expenses_by_kind": {"commission": 690, "logistics": 270, "ads": 330, "other": 0},
    "daily": [{"date": "2026-12-05", "revenue": 3000, "cogs": 1800, "expenses": 550, "profit": 650,
               "by_mp": {"ozon": {"revenue": 3000, "profit": 650}, "wb": {"revenue": 0, "profit": 0}}}],
    "rows": [{"product_id": 1, "product": "Товар А", "marketplace": "ozon", "qty": 2, "revenue": 3000, "cogs": 1800,
              "commission": 300, "logistics": 100, "ads": 150, "other": 0, "profit": 650}],
    "stock": [{"product_id": 2, "product": "Товар Б", "qty": 3, "value": 1800,
               "batches": [{"purchase_id": 3, "date": "2026-12-04", "qty": 3, "unit_cost": 600, "value": 1800}]}],
}

SALES_EXAMPLE = {
    "total": {"count": 3, "qty": 5, "revenue": 6900, "cogs": 4000, "expenses": 1290, "profit": 1610},
    "items": [{"id": 1, "date": "2026-12-05", "marketplace": "ozon", "external_id": None, "product_id": 1,
               "product": "Товар А", "qty": 2, "unit_price": 1500, "revenue": 3000, "cogs": 1800,
               "expenses": {"commission": 300, "logistics": 100, "ads": 150}, "expenses_total": 550, "profit": 650,
               "fifo": [{"purchase_id": 1, "purchase_date": "2026-12-01", "qty": 1, "unit_cost": 800, "amount": 800},
                        {"purchase_id": 2, "purchase_date": "2026-12-03", "qty": 1, "unit_cost": 1000, "amount": 1000}]}],
}


def example(body) -> dict:
    return {200: {"content": {"application/json": {"example": body}}}}


def _fixture(name):
    import json
    from pathlib import Path
    return json.loads((Path(__file__).resolve().parents[1] / "fixtures" / "task" / name).read_text(encoding="utf-8"))


_oz = _fixture("ozon_transactions.json")
OZON_EXAMPLES = {
    "ozon": {"summary": "Ответ Ozon: продажа, реклама, возврат, чужой SKU",
             "value": {"result": {"operations": _oz["result"]["operations"], "page_count": 1, "row_count": 4}}},
}
WB_EXAMPLES = {
    "wb": {"summary": "Отчёт WB: продажа + логистика по srid, возврат", "value": _fixture("wb_report.json")},
}
