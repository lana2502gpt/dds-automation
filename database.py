"""
database.py — Работа с локальной базой данных SQLite

SQLite — это простая база данных, которая хранится в одном файле (data/dds.db).
Она работает без установки дополнительных программ и не требует сервера.

Этот модуль умеет:
- Создавать базу данных и таблицы (если их ещё нет)
- Сохранять транзакции из Google Sheets
- Загружать данные для дашборда
- Сообщать, когда были последний раз обновлены данные
"""

import sqlite3
import pandas as pd
from datetime import datetime
import os
import logging

from config import DATABASE_PATH

# Настройка логов (сообщения о работе программы)
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)


def _ensure_data_dir():
    """Создаёт папку data/ если её нет."""
    data_dir = os.path.dirname(DATABASE_PATH)
    if data_dir and not os.path.exists(data_dir):
        os.makedirs(data_dir)
        logger.info(f"Создана папка: {data_dir}")


def get_connection():
    """
    Открывает соединение с базой данных.
    Возвращает объект соединения SQLite.
    """
    _ensure_data_dir()
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row  # Чтобы обращаться к колонкам по имени
    return conn


def init_db():
    """
    Создаёт структуру базы данных (таблицы) если их ещё нет.
    Безопасно вызывать несколько раз — не затирает существующие данные.
    """
    _ensure_data_dir()
    conn = get_connection()
    cursor = conn.cursor()

    # Таблица с транзакциями (все операции из всех листов Google Sheets)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            date           DATE,
            amount         REAL,
            type           TEXT,          -- Приход / Расход (из знака суммы)
            article        TEXT,          -- Статья ДДС
            counterparty   TEXT,          -- Контрагент
            comment        TEXT,          -- Примечание / назначение платежа
            wallet         TEXT,          -- Кошелек (только для наличных листов)
            branch         TEXT,          -- Филиал (только для наличных листов)
            analytics_dt   TEXT,          -- Аналитика Дт (только для банковских листов)
            source_sheet   TEXT,          -- Название листа-источника
            source_type    TEXT,          -- Наличные / Расчётный счёт
            updated_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Таблица для хранения времени последнего обновления
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS metadata (
            key   TEXT PRIMARY KEY,
            value TEXT
        )
    """)

    conn.commit()
    conn.close()
    logger.info(f"База данных инициализирована: {DATABASE_PATH}")


def save_transactions(df: pd.DataFrame):
    """
    Сохраняет DataFrame с транзакциями в базу данных.
    Перед сохранением полностью очищает старые данные (полная перезапись).

    Параметры:
        df: pandas DataFrame с колонками из COLUMN_MAPPING + source_sheet, source_type
    """
    if df.empty:
        logger.warning("Нет данных для сохранения.")
        return

    init_db()
    conn = get_connection()
    cursor = conn.cursor()

    try:
        # Очищаем старые данные
        cursor.execute("DELETE FROM transactions")
        logger.info("Старые данные очищены.")

        # Подготавливаем данные для вставки
        now = datetime.now().isoformat()

        rows = []
        for _, row in df.iterrows():
            rows.append((
                _safe_get(row, "date"),
                _safe_float(row, "amount"),
                _safe_get(row, "type"),
                _safe_get(row, "article"),
                _safe_get(row, "counterparty"),
                _safe_get(row, "comment"),
                _safe_get(row, "wallet"),
                _safe_get(row, "branch"),
                _safe_get(row, "analytics_dt"),
                _safe_get(row, "source_sheet"),
                _safe_get(row, "source_type"),
                now,
            ))

        cursor.executemany("""
            INSERT INTO transactions
                (date, amount, type, article, counterparty, comment,
                 wallet, branch, analytics_dt,
                 source_sheet, source_type, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, rows)

        # Сохраняем время обновления
        cursor.execute("""
            INSERT OR REPLACE INTO metadata (key, value)
            VALUES ('last_update', ?)
        """, (now,))

        conn.commit()
        logger.info(f"Сохранено {len(rows)} транзакций в базу данных.")

    except Exception as e:
        conn.rollback()
        logger.error(f"Ошибка при сохранении данных: {e}")
        raise
    finally:
        conn.close()


def load_transactions(
    date_from=None,
    date_to=None,
    types=None,
    articles=None,
    counterparties=None,
    source_types=None,
    branches=None,
    wallets=None,
) -> pd.DataFrame:
    """
    Загружает транзакции из базы данных с опциональной фильтрацией.

    Параметры:
        date_from: начальная дата (str "YYYY-MM-DD" или None)
        date_to: конечная дата (str "YYYY-MM-DD" или None)
        types: список типов ["Приход", "Расход"] или None (все)
        articles: список статей ДДС или None (все)
        counterparties: список контрагентов или None (все)
        source_types: список источников ["Наличные", "Расчётный счёт"] или None
        branches: список филиалов или None (все)
        wallets: список кошельков или None (все)

    Возвращает:
        pandas DataFrame с данными
    """
    if not os.path.exists(DATABASE_PATH):
        logger.warning("База данных не найдена. Нужно сначала загрузить данные.")
        return pd.DataFrame()

    conn = get_connection()

    query = "SELECT * FROM transactions WHERE 1=1"
    params = []

    if date_from:
        query += " AND date >= ?"
        params.append(date_from)

    if date_to:
        query += " AND date <= ?"
        params.append(date_to)

    if types:
        placeholders = ",".join(["?" for _ in types])
        query += f" AND type IN ({placeholders})"
        params.extend(types)

    if articles:
        placeholders = ",".join(["?" for _ in articles])
        query += f" AND article IN ({placeholders})"
        params.extend(articles)

    if counterparties:
        placeholders = ",".join(["?" for _ in counterparties])
        query += f" AND counterparty IN ({placeholders})"
        params.extend(counterparties)

    if source_types:
        placeholders = ",".join(["?" for _ in source_types])
        query += f" AND source_type IN ({placeholders})"
        params.extend(source_types)

    if branches:
        placeholders = ",".join(["?" for _ in branches])
        query += f" AND branch IN ({placeholders})"
        params.extend(branches)

    if wallets:
        placeholders = ",".join(["?" for _ in wallets])
        query += f" AND wallet IN ({placeholders})"
        params.extend(wallets)

    query += " ORDER BY date"

    df = pd.read_sql_query(query, conn, params=params)
    conn.close()

    if not df.empty:
        df["date"] = pd.to_datetime(df["date"], errors="coerce")
        df["amount"] = pd.to_numeric(df["amount"], errors="coerce").fillna(0)

    return df


def load_all_transactions() -> pd.DataFrame:
    """Загружает ВСЕ транзакции из базы данных без фильтров."""
    return load_transactions()


def get_last_update() -> str | None:
    """
    Возвращает дату и время последнего обновления данных из Google Sheets.
    Возвращает None если данных ещё нет.
    """
    if not os.path.exists(DATABASE_PATH):
        return None

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT value FROM metadata WHERE key = 'last_update'")
    row = cursor.fetchone()
    conn.close()

    if row:
        try:
            dt = datetime.fromisoformat(row["value"])
            return dt.strftime("%d.%m.%Y %H:%M")
        except Exception:
            return row["value"]
    return None


def get_unique_values(column: str) -> list:
    """
    Возвращает список уникальных значений для заданной колонки.
    Используется для заполнения фильтров в дашборде.

    Параметры:
        column: имя колонки ("category", "article", "counterparty" и т.д.)
    """
    if not os.path.exists(DATABASE_PATH):
        return []

    valid_columns = {"type", "article", "counterparty", "wallet", "branch", "source_type", "source_sheet"}
    if column not in valid_columns:
        return []

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(f"SELECT DISTINCT {column} FROM transactions WHERE {column} IS NOT NULL AND {column} != '' ORDER BY {column}")
    rows = cursor.fetchall()
    conn.close()

    return [row[0] for row in rows]


def get_db_stats() -> dict:
    """Возвращает статистику по базе данных (количество записей и т.д.)."""
    if not os.path.exists(DATABASE_PATH):
        return {"total": 0, "date_min": None, "date_max": None}

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT
            COUNT(*) as total,
            MIN(date) as date_min,
            MAX(date) as date_max
        FROM transactions
    """)
    row = cursor.fetchone()
    conn.close()

    return {
        "total": row["total"],
        "date_min": row["date_min"],
        "date_max": row["date_max"],
    }


# ---------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------

def _safe_get(row, key: str) -> str | None:
    """Безопасно извлекает строковое значение из строки DataFrame."""
    val = row.get(key) if hasattr(row, "get") else getattr(row, key, None)
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    return str(val).strip() or None


def _safe_float(row, key: str) -> float | None:
    """Безопасно извлекает числовое значение из строки DataFrame."""
    val = row.get(key) if hasattr(row, "get") else getattr(row, key, None)
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    try:
        # Убираем пробелы и заменяем запятую на точку (русский формат чисел)
        cleaned = str(val).replace(" ", "").replace("\xa0", "").replace(",", ".")
        return float(cleaned)
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------
# Запуск напрямую: python database.py — тест инициализации
# ---------------------------------------------------------------
if __name__ == "__main__":
    print("Инициализация базы данных...")
    init_db()
    stats = get_db_stats()
    last_update = get_last_update()
    print(f"База данных создана: {DATABASE_PATH}")
    print(f"Записей в базе: {stats['total']}")
    if last_update:
        print(f"Последнее обновление: {last_update}")
    else:
        print("Данных пока нет. Запусти python data_loader.py для загрузки.")
