"""Расчёт себестоимости по FIFO.

Решение: таблица fifo_allocations — производная, она полностью пересчитывается
из поступлений и продаж при любом изменении. Поэтому вставка операции задним
числом (новая партия 02.12 или продажа 04.12) автоматически даёт корректное
распределение. На объёмах одной компании полный пересчёт по товару занимает
миллисекунды; для продакшена — пересчёт только затронутого товара начиная
с даты изменения (см. docs/ANSWERS.md).

Правило порядка: в один день поступление считается раньше продажи.
"""
import sqlite3
from collections import deque


class StockShortage(Exception):
    def __init__(self, product: str, sale_date: str, need: int, available: int):
        self.product, self.sale_date, self.need, self.available = product, sale_date, need, available
        super().__init__(
            f"Недостаточно остатка «{product}» на {'.'.join(reversed(sale_date.split('-')))}: "
            f"нужно {need} шт., доступно {available} шт.")


def allocate(purchases: list[dict], sales: list[dict]) -> list[tuple[int, int, int, int]]:
    """Чистая функция FIFO по одному товару.

    purchases: [{id, op_date, qty, unit_cost}], sales: [{id, op_date, qty}]
    Возвращает [(sale_id, purchase_id, qty, unit_cost)].
    """
    events = [(p["op_date"], 0, p["id"], p) for p in purchases] + \
             [(s["op_date"], 1, s["id"], s) for s in sales]
    events.sort(key=lambda e: (e[0], e[1], e[2]))

    batches: deque[list] = deque()  # [purchase_id, qty_left, unit_cost]
    result = []
    for op_date, kind, _id, ev in events:
        if kind == 0:
            batches.append([ev["id"], ev["qty"], ev["unit_cost"]])
            continue
        need = ev["qty"]
        available = sum(b[1] for b in batches)
        if need > available:
            raise StockShortage(ev.get("product", f"#{ev.get('product_id')}"), op_date, need, available)
        while need:
            b = batches[0]
            take = min(need, b[1])
            result.append((ev["id"], b[0], take, b[2]))
            b[1] -= take
            need -= take
            if b[1] == 0:
                batches.popleft()
    return result


def recalc_fifo(conn: sqlite3.Connection) -> None:
    """Пересчитать fifo_allocations по всем товарам. Вызывать внутри транзакции:
    при StockShortage вызывающий делает rollback."""
    conn.execute("DELETE FROM fifo_allocations")
    products = conn.execute("SELECT id, name FROM products").fetchall()
    for prod in products:
        purchases = [dict(r) for r in conn.execute(
            "SELECT id, op_date, qty, unit_cost FROM purchases WHERE product_id = ?", (prod["id"],))]
        sales = [dict(r) | {"product": prod["name"]} for r in conn.execute(
            "SELECT id, op_date, qty FROM sales WHERE product_id = ?", (prod["id"],))]
        rows = allocate(purchases, sales)
        conn.executemany(
            "INSERT INTO fifo_allocations(sale_id, purchase_id, qty, unit_cost) VALUES (?, ?, ?, ?)", rows)
