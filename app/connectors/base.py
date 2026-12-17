"""Общая часть импорта: хранение сырых ответов, идемпотентная запись, отчёт об импорте."""
import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


def load_fixture(dataset: str, name: str):
    """Имитация ответа API: заранее сохранённый JSON в формате площадки."""
    return json.loads((FIXTURES / dataset / name).read_text(encoding="utf-8"))


def kop(x) -> int:
    return int(round(float(x) * 100))


@dataclass
class Sale:
    """Нормализованная продажа. expenses: kind -> копейки."""
    external_id: str
    date: str
    listing_id: str
    qty: int
    revenue: int                       # копейки за всю строку
    expenses: dict[str, int] = field(default_factory=dict)
    source_ids: list[str] = field(default_factory=list)


@dataclass
class Expense:
    """Расход, пришедший отдельной строкой к уже известной продаже (например, логистика WB)."""
    sale_external_id: str
    kind: str
    amount: int
    source_ids: list[str]


@dataclass
class Report:
    received: int = 0                  # записей в ответе API
    raw_new: int = 0
    raw_changed: int = 0
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: list[dict] = field(default_factory=list)   # осознанно не загружаем, с причиной
    errors: list[dict] = field(default_factory=list)    # не смогли сопоставить, ждут исправления справочника

    def as_dict(self):
        return self.__dict__


def store_raw(conn: sqlite3.Connection, source: str, external_id: str, payload: dict, rep: Report) -> None:
    """Сырой ответ храним как есть. Повтор с тем же содержимым ничего не меняет, изменённый — обновляется."""
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    h = hashlib.sha256(body.encode()).hexdigest()
    row = conn.execute("SELECT payload_hash FROM raw_events WHERE source = ? AND external_id = ?",
                       (source, external_id)).fetchone()
    if row is None:
        conn.execute("INSERT INTO raw_events(source, external_id, payload, payload_hash) VALUES (?, ?, ?, ?)",
                     (source, external_id, body, h))
        rep.raw_new += 1
    elif row[0] != h:
        conn.execute("UPDATE raw_events SET payload = ?, payload_hash = ?, fetched_at = CURRENT_TIMESTAMP, "
                     "processed_at = NULL WHERE source = ? AND external_id = ?", (body, h, source, external_id))
        rep.raw_changed += 1


def mark_processed(conn: sqlite3.Connection, source: str, ids: list[str]) -> None:
    conn.executemany("UPDATE raw_events SET processed_at = CURRENT_TIMESTAMP WHERE source = ? AND external_id = ?",
                     [(source, i) for i in ids])


def _set_expenses(conn, sale_id: int, expenses: dict[str, int]) -> None:
    conn.execute("DELETE FROM expenses WHERE sale_id = ?", (sale_id,))
    conn.executemany("INSERT INTO expenses(sale_id, kind, amount) VALUES (?, ?, ?)",
                     [(sale_id, k, v) for k, v in expenses.items() if v])


def upsert(conn: sqlite3.Connection, mp: str, source: str, items: list, rep: Report) -> None:
    """Записывает нормализованные операции. Ключ идемпотентности — (площадка, id операции на площадке)."""
    listings = dict(conn.execute("SELECT external_id, product_id FROM marketplace_listings WHERE marketplace = ?", (mp,)))
    for it in items:
        if isinstance(it, Expense):
            row = conn.execute("SELECT id FROM sales WHERE marketplace = ? AND external_id = ?",
                               (mp, it.sale_external_id)).fetchone()
            if row is None:
                rep.errors.append({"id": ", ".join(it.source_ids), "reason": f"{it.kind}: продажа {it.sale_external_id} ещё не загружена"})
                continue
            cur = conn.execute("SELECT amount FROM expenses WHERE sale_id = ? AND kind = ?", (row[0], it.kind)).fetchone()
            if cur and cur[0] == it.amount:
                rep.unchanged += 1
            else:
                conn.execute("INSERT INTO expenses(sale_id, kind, amount) VALUES (?, ?, ?) "
                             "ON CONFLICT(sale_id, kind) DO UPDATE SET amount = excluded.amount", (row[0], it.kind, it.amount))
                rep.updated += 1
            mark_processed(conn, source, it.source_ids)
            continue

        pid = listings.get(it.listing_id)
        if pid is None:
            rep.errors.append({"id": it.external_id, "reason": f"артикул {it.listing_id} не сопоставлен с товаром"})
            continue
        unit_price = round(it.revenue / it.qty)
        row = conn.execute("SELECT id, op_date, product_id, qty, unit_price FROM sales "
                           "WHERE marketplace = ? AND external_id = ?", (mp, it.external_id)).fetchone()
        if row is None:
            sid = conn.execute("INSERT INTO sales(op_date, marketplace, product_id, qty, unit_price, external_id) "
                               "VALUES (?, ?, ?, ?, ?, ?)", (it.date, mp, pid, it.qty, unit_price, it.external_id)).lastrowid
            _set_expenses(conn, sid, it.expenses)
            rep.added += 1
        else:
            sid = row[0]
            old_exp = dict(conn.execute("SELECT kind, amount FROM expenses WHERE sale_id = ?", (sid,)))
            if tuple(row[1:]) == (it.date, pid, it.qty, unit_price) and old_exp == {k: v for k, v in it.expenses.items() if v}:
                rep.unchanged += 1
            else:
                conn.execute("UPDATE sales SET op_date = ?, product_id = ?, qty = ?, unit_price = ? WHERE id = ?",
                             (it.date, pid, it.qty, unit_price, sid))
                _set_expenses(conn, sid, it.expenses)
                rep.updated += 1
        mark_processed(conn, source, it.source_ids)
