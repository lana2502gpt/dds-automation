"""
data_loader.py — Загрузка данных из Google Sheets

Этот модуль:
1. Подключается к Google Sheets через Service Account (credentials.json)
2. Читает все 6 листов с движением денег
3. Объединяет их в одну таблицу
4. Сохраняет в локальную базу данных SQLite

Запуск напрямую:
    python data_loader.py

Или используй кнопку в дашборде.
"""

import os
import logging
import pandas as pd
import gspread
from google.oauth2.service_account import Credentials
from datetime import datetime

from config import (
    SPREADSHEET_ID,
    CREDENTIALS_PATH,
    CASH_SHEETS,
    BANK_SHEETS,
    COLUMN_MAPPING,
    SOURCE_TYPE_CASH,
    SOURCE_TYPE_BANK,
    HEADER_ROW,
    MIN_COLUMNS,
)
from database import init_db, save_transactions

# Настройка логов
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

# Права доступа к Google API (только чтение)
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]


def connect_to_sheets() -> gspread.Spreadsheet:
    """
    Подключается к Google Sheets и возвращает объект таблицы.

    Возвращает:
        gspread.Spreadsheet — объект таблицы для чтения листов

    Вызывает:
        FileNotFoundError — если credentials.json не найден
        Exception — если нет доступа к таблице
    """
    if not os.path.exists(CREDENTIALS_PATH):
        raise FileNotFoundError(
            f"Файл с ключом не найден: {CREDENTIALS_PATH}\n"
            "Положи credentials.json в папку credentials/\n"
            "Смотри инструкцию в CLAUDE.md → раздел 'Настройка Google API'"
        )

    logger.info("Подключение к Google Sheets...")
    creds = Credentials.from_service_account_file(CREDENTIALS_PATH, scopes=SCOPES)
    client = gspread.authorize(creds)

    try:
        spreadsheet = client.open_by_key(SPREADSHEET_ID)
        logger.info(f"Подключено к таблице: {spreadsheet.title}")
        return spreadsheet
    except gspread.SpreadsheetNotFound:
        raise Exception(
            f"Таблица не найдена (ID: {SPREADSHEET_ID})\n"
            "Проверь:\n"
            "1. SPREADSHEET_ID в config.py — правильный?\n"
            "2. Email из credentials.json добавлен в доступ к таблице?\n"
            "   (Смотри CLAUDE.md → Настройка Google API → шаг 5)"
        )
    except gspread.exceptions.APIError as e:
        if "403" in str(e):
            raise Exception(
                "Нет доступа к таблице (ошибка 403).\n"
                "Проверь:\n"
                "1. Включены ли Google Sheets API и Google Drive API?\n"
                "2. Email из credentials.json добавлен в доступ к таблице?\n"
                "   (Смотри CLAUDE.md → Настройка Google API)"
            )
        raise


def load_sheet(
    spreadsheet: gspread.Spreadsheet,
    sheet_name: str,
    source_type: str,
) -> pd.DataFrame:
    """
    Читает один лист Google Таблицы и возвращает DataFrame.

    Параметры:
        spreadsheet: объект таблицы от connect_to_sheets()
        sheet_name: название листа (как в config.py)
        source_type: "Наличные" или "Расчётный счёт"

    Возвращает:
        pandas DataFrame или пустой DataFrame если лист не найден/пустой
    """
    try:
        logger.info(f"  Читаю лист: '{sheet_name}'...")
        worksheet = spreadsheet.worksheet(sheet_name)
        all_values = worksheet.get_all_values()

        if len(all_values) < HEADER_ROW + 1:
            logger.warning(f"  Лист '{sheet_name}' пустой или содержит только заголовок.")
            return pd.DataFrame()

        # Первая строка — заголовки, остальные — данные
        headers = all_values[HEADER_ROW - 1]
        data_rows = all_values[HEADER_ROW:]

        # Убираем полностью пустые строки
        data_rows = [row for row in data_rows if any(cell.strip() for cell in row)]

        if not data_rows:
            logger.warning(f"  Лист '{sheet_name}': данных нет.")
            return pd.DataFrame()

        # Создаём DataFrame
        df = pd.DataFrame(data_rows, columns=headers)

        # Переименовываем колонки согласно COLUMN_MAPPING
        rename_map = {}
        for orig_name, new_name in COLUMN_MAPPING.items():
            if orig_name in df.columns:
                rename_map[orig_name] = new_name
            else:
                logger.warning(
                    f"  Лист '{sheet_name}': столбец '{orig_name}' не найден. "
                    f"Проверь COLUMN_MAPPING в config.py"
                )

        df = df.rename(columns=rename_map)

        # Добавляем служебные колонки
        df["source_sheet"] = sheet_name
        df["source_type"] = source_type

        # Обрабатываем даты
        if "date" in df.columns:
            df["date"] = df["date"].apply(_parse_date)

        # Обрабатываем суммы
        if "amount" in df.columns:
            df["amount"] = df["amount"].apply(_parse_amount)

        # Убираем строки без даты и суммы
        before_count = len(df)
        df = df.dropna(subset=["date"] if "date" in df.columns else [])
        after_count = len(df)

        if before_count != after_count:
            logger.info(f"  Убрано {before_count - after_count} строк без даты.")

        # Убираем строки с количеством непустых значений меньше минимума
        df = df[df.apply(lambda row: row.astype(str).str.strip().str.len().gt(0).sum() >= MIN_COLUMNS, axis=1)]

        logger.info(f"  Лист '{sheet_name}': загружено {len(df)} строк.")
        return df

    except gspread.WorksheetNotFound:
        logger.error(
            f"  Лист '{sheet_name}' не найден в таблице!\n"
            f"  Проверь название в config.py (CASH_SHEETS или BANK_SHEETS).\n"
            f"  Нужно указать точное название как на вкладке в Google Таблице."
        )
        return pd.DataFrame()
    except Exception as e:
        logger.error(f"  Ошибка при чтении листа '{sheet_name}': {e}")
        return pd.DataFrame()


def load_all_transactions() -> pd.DataFrame:
    """
    Читает все 6 листов из Google Sheets и объединяет в один DataFrame.

    Возвращает:
        pandas DataFrame со всеми транзакциями
    """
    spreadsheet = connect_to_sheets()
    all_dfs = []

    logger.info("Загрузка листов с НАЛИЧНЫМИ...")
    for sheet_name in CASH_SHEETS:
        df = load_sheet(spreadsheet, sheet_name, SOURCE_TYPE_CASH)
        if not df.empty:
            all_dfs.append(df)

    logger.info("Загрузка листов с РАСЧЁТНЫМИ СЧЕТАМИ...")
    for sheet_name in BANK_SHEETS:
        df = load_sheet(spreadsheet, sheet_name, SOURCE_TYPE_BANK)
        if not df.empty:
            all_dfs.append(df)

    if not all_dfs:
        logger.error("Не удалось загрузить данные ни с одного листа.")
        return pd.DataFrame()

    # Объединяем все листы
    combined = pd.concat(all_dfs, ignore_index=True)
    logger.info(f"Всего загружено: {len(combined)} транзакций из {len(all_dfs)} листов.")

    return combined


def run_full_update() -> dict:
    """
    Полная синхронизация данных:
    1. Загружает все транзакции из Google Sheets
    2. Сохраняет в базу данных SQLite

    Возвращает:
        dict с результатами: {"success": bool, "count": int, "message": str}
    """
    logger.info("=" * 50)
    logger.info("НАЧАЛО ОБНОВЛЕНИЯ ДАННЫХ")
    logger.info("=" * 50)
    start_time = datetime.now()

    try:
        init_db()
        df = load_all_transactions()

        if df.empty:
            return {
                "success": False,
                "count": 0,
                "message": (
                    "Не удалось загрузить данные. Проверь:\n"
                    "1. Правильные ли названия листов в config.py?\n"
                    "2. Есть ли данные в таблице?\n"
                    "3. Файл credentials.json на месте?"
                ),
            }

        save_transactions(df)
        elapsed = (datetime.now() - start_time).seconds
        message = f"Загружено {len(df)} транзакций за {elapsed} сек."
        logger.info(message)
        logger.info("=" * 50)

        return {"success": True, "count": len(df), "message": message}

    except FileNotFoundError as e:
        logger.error(str(e))
        return {"success": False, "count": 0, "message": str(e)}
    except Exception as e:
        logger.error(f"Ошибка при обновлении: {e}")
        return {"success": False, "count": 0, "message": f"Ошибка: {e}"}


# ---------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------

def _parse_date(value) -> pd.Timestamp | None:
    """
    Парсит дату из строки. Поддерживает форматы:
    - DD.MM.YYYY (01.01.2024)
    - YYYY-MM-DD (2024-01-01)
    - DD/MM/YYYY (01/01/2024)
    """
    if not value or str(value).strip() == "":
        return None

    value = str(value).strip()

    # Форматы для попытки парсинга
    date_formats = [
        "%d.%m.%Y",    # 01.01.2024
        "%d.%m.%y",    # 01.01.24
        "%Y-%m-%d",    # 2024-01-01
        "%d/%m/%Y",    # 01/01/2024
        "%d/%m/%y",    # 01/01/24
        "%m/%d/%Y",    # 01/12/2024 (американский)
    ]

    for fmt in date_formats:
        try:
            return pd.to_datetime(value, format=fmt)
        except (ValueError, TypeError):
            continue

    # Последняя попытка — автоопределение
    try:
        return pd.to_datetime(value, dayfirst=True)
    except (ValueError, TypeError):
        return None


def _parse_amount(value) -> float | None:
    """
    Парсит сумму из строки.
    Поддерживает русский формат: 1 234 567,89 → 1234567.89
    """
    if not value or str(value).strip() == "":
        return None

    try:
        cleaned = (
            str(value)
            .strip()
            .replace("\xa0", "")   # неразрывный пробел
            .replace(" ", "")      # обычный пробел
            .replace(",", ".")     # запятая → точка
        )
        # Убираем символы валюты
        cleaned = "".join(c for c in cleaned if c.isdigit() or c in ".+-")
        return float(cleaned) if cleaned else None
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------
# Запуск напрямую: python data_loader.py
# ---------------------------------------------------------------
if __name__ == "__main__":
    print("\n" + "=" * 50)
    print("ЗАГРУЗКА ДАННЫХ ИЗ GOOGLE SHEETS")
    print("=" * 50 + "\n")

    result = run_full_update()

    if result["success"]:
        print(f"\n✓ Успешно! {result['message']}")
        print("Теперь можешь запустить дашборд: streamlit run app.py")
    else:
        print(f"\n✗ Ошибка!")
        print(result["message"])
        print("\nПодробная инструкция: CLAUDE.md → 'Если что-то пошло не так'")
