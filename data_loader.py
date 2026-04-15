"""
data_loader.py — Загрузка данных из Google Sheets

Особенности структуры таблицы:
- Листы "Журнал ...": заголовок в строке 2, строка 1 — служебная
- Листы "1С ...": заголовок в строке 1
- Тип операции (Приход/Расход) определяется знаком суммы во всех листах

Запуск напрямую:
    python data_loader.py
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
    CASH_COLUMN_MAPPING,
    CASH_COLUMN_ALIASES,
    BANK_COLUMN_MAPPING,
    BANK_COLUMN_ALIASES,
    CASH_HEADER_ROW,
    BANK_HEADER_ROW,
    SOURCE_TYPE_CASH,
    SOURCE_TYPE_BANK,
    INCOME_VALUE,
    EXPENSE_VALUE,
    RETURN_TYPE,
    RETURN_ARTICLE_PATTERNS,
    EXPENSE_RETURN_ARTICLES,
    MIN_COLUMNS,
)
from database import init_db, save_transactions

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]


def connect_to_sheets() -> gspread.Spreadsheet:
    """Подключается к Google Sheets и возвращает объект таблицы."""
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
            "2. Email из credentials.json добавлен в доступ к таблице?"
        )
    except gspread.exceptions.APIError as e:
        if "403" in str(e):
            raise Exception(
                "Нет доступа к таблице (ошибка 403).\n"
                "Проверь: включены ли Google Sheets API и Google Drive API?"
            )
        raise


def _resolve_columns(headers: list, column_mapping: dict, aliases: dict) -> dict:
    """
    Сопоставляет заголовки листа с нужными именами полей.

    Сначала пробует точное совпадение из column_mapping,
    затем альтернативные варианты из aliases.
    Регистр и лишние пробелы игнорируются.

    Возвращает словарь: {индекс_столбца: имя_поля}
    """
    # Нормализуем заголовки для сравнения
    normalized = {i: h.strip().replace("\n", " ").replace("  ", " ") for i, h in enumerate(headers)}

    result = {}  # {col_index: field_name}

    # Объединяем основной маппинг и алиасы
    combined_mapping = {**column_mapping, **aliases}

    for col_idx, header in normalized.items():
        # Точное совпадение
        if header in combined_mapping:
            field = combined_mapping[header]
            if field not in result.values():  # не дублируем поля
                result[col_idx] = field
            continue

        # Нечувствительное к регистру совпадение
        header_lower = header.lower()
        for pattern, field in combined_mapping.items():
            if pattern.lower() == header_lower and field not in result.values():
                result[col_idx] = field
                break

    # Логируем найденные и пропущенные поля
    found_fields = set(result.values())
    for field in set(column_mapping.values()):
        if field not in found_fields and field not in ("analytics_dt",):  # необязательные
            logger.warning(f"  Поле '{field}' не найдено в заголовках листа.")

    return result


def load_sheet(
    spreadsheet: gspread.Spreadsheet,
    sheet_name: str,
    source_type: str,
    header_row: int,
    column_mapping: dict,
    column_aliases: dict,
) -> pd.DataFrame:
    """
    Читает один лист Google Таблицы и возвращает DataFrame.

    Параметры:
        spreadsheet: объект таблицы
        sheet_name: название листа
        source_type: "Наличные" или "Расчётный счёт"
        header_row: номер строки с заголовками (1-based)
        column_mapping: основное соответствие столбцов
        column_aliases: дополнительные варианты названий
    """
    try:
        logger.info(f"  Читаю лист: '{sheet_name}' (заголовок в строке {header_row})...")
        worksheet = spreadsheet.worksheet(sheet_name)
        all_values = worksheet.get_all_values()

        if len(all_values) < header_row:
            logger.warning(f"  Лист '{sheet_name}' слишком короткий или пустой.")
            return pd.DataFrame()

        # Заголовки и данные
        headers = all_values[header_row - 1]
        data_rows = all_values[header_row:]  # всё после строки с заголовком

        if not data_rows:
            logger.warning(f"  Лист '{sheet_name}': нет данных после заголовка.")
            return pd.DataFrame()

        # Убираем полностью пустые строки
        data_rows = [row for row in data_rows if any(cell.strip() for cell in row)]
        if not data_rows:
            return pd.DataFrame()

        # Создаём DataFrame
        # Выравниваем длину строк под количество заголовков
        n_cols = len(headers)
        data_rows = [row[:n_cols] + [""] * max(0, n_cols - len(row)) for row in data_rows]
        df = pd.DataFrame(data_rows, columns=headers)

        # Определяем соответствие столбцов
        col_map = _resolve_columns(headers, column_mapping, column_aliases)

        if not col_map:
            logger.error(
                f"  Лист '{sheet_name}': не удалось сопоставить ни одного столбца!\n"
                f"  Заголовки в таблице: {headers[:10]}\n"
                f"  Проверь CASH_COLUMN_MAPPING / BANK_COLUMN_MAPPING в config.py"
            )
            return pd.DataFrame()

        # Строим новый DataFrame только с нужными столбцами
        new_df = pd.DataFrame()
        for col_idx, field_name in col_map.items():
            if col_idx < len(df.columns):
                new_df[field_name] = df.iloc[:, col_idx]

        # Служебные колонки
        new_df["source_sheet"] = sheet_name
        new_df["source_type"] = source_type

        # --- Обработка дат ---
        if "date" in new_df.columns:
            new_df["date"] = new_df["date"].apply(_parse_date)

        # --- Обработка сумм и определение типа операции ---
        if "amount" in new_df.columns:
            new_df["amount_raw"] = new_df["amount"].apply(_parse_amount)

            # Тип определяется знаком суммы
            new_df["type"] = new_df["amount_raw"].apply(
                lambda x: INCOME_VALUE if (x is not None and x >= 0) else EXPENSE_VALUE
            )
            # Сохраняем абсолютное значение суммы
            new_df["amount"] = new_df["amount_raw"].apply(
                lambda x: abs(x) if x is not None else None
            )
            new_df = new_df.drop(columns=["amount_raw"])
        else:
            new_df["type"] = None

        # --- Контрагент из аналитик для банковских листов ---
        if source_type == SOURCE_TYPE_BANK:
            has_dt = "analytics_dt" in new_df.columns
            has_kt = "analytics_kt" in new_df.columns
            if has_dt or has_kt:
                def _assign_bank_counterparty(row):
                    # При расходе (−) → Аналитика Дт; при доходе (+) → Аналитика Кт
                    if row.get("type") == EXPENSE_VALUE:
                        return _extract_first_line(row.get("analytics_dt") if has_dt else "")
                    else:
                        return _extract_first_line(row.get("analytics_kt") if has_kt else "")
                new_df["counterparty"] = new_df.apply(_assign_bank_counterparty, axis=1)

        # --- Пометка возвратов ---
        # Строки с "возврат" в названии статьи и типом "Приход" → тип "Возврат"
        if "article" in new_df.columns and RETURN_ARTICLE_PATTERNS:
            pattern = "|".join(RETURN_ARTICLE_PATTERNS)
            return_mask = (
                new_df["article"].str.lower().str.contains(pattern, na=False, regex=True)
                & (new_df["type"] == INCOME_VALUE)
            )
            new_df.loc[return_mask, "type"] = RETURN_TYPE

        # Расходные статьи, которые должны отражаться как Возврат
        if "article" in new_df.columns and EXPENSE_RETURN_ARTICLES:
            normalized_articles = [a.strip().lower() for a in EXPENSE_RETURN_ARTICLES]
            expense_return_mask = (
                new_df["article"].str.strip().str.lower().isin(normalized_articles)
                & (new_df["type"] == EXPENSE_VALUE)
            )
            new_df.loc[expense_return_mask, "type"] = RETURN_TYPE

        # Убираем строки без даты
        before = len(new_df)
        if "date" in new_df.columns:
            new_df = new_df[new_df["date"].notna()]
        after = len(new_df)
        if before != after:
            logger.info(f"  Пропущено {before - after} строк без даты.")

        # Убираем строки с нулевой суммой (часто это итоговые/служебные строки)
        if "amount" in new_df.columns:
            new_df = new_df[new_df["amount"].notna() & (new_df["amount"] != 0)]

        logger.info(f"  Лист '{sheet_name}': загружено {len(new_df)} строк.")
        return new_df

    except gspread.WorksheetNotFound:
        logger.error(
            f"  Лист '{sheet_name}' не найден!\n"
            f"  Проверь название в config.py (должно совпадать с вкладкой таблицы)."
        )
        return pd.DataFrame()
    except Exception as e:
        logger.error(f"  Ошибка при чтении листа '{sheet_name}': {e}")
        return pd.DataFrame()


def load_all_transactions() -> pd.DataFrame:
    """Читает все листы и объединяет в один DataFrame."""
    spreadsheet = connect_to_sheets()
    all_dfs = []

    logger.info("Загрузка листов НАЛИЧНЫХ (журналы)...")
    for sheet_name in CASH_SHEETS:
        df = load_sheet(
            spreadsheet, sheet_name,
            source_type=SOURCE_TYPE_CASH,
            header_row=CASH_HEADER_ROW,
            column_mapping=CASH_COLUMN_MAPPING,
            column_aliases=CASH_COLUMN_ALIASES,
        )
        if not df.empty:
            all_dfs.append(df)

    logger.info("Загрузка листов БАНКОВСКИХ СЧЕТОВ (1С)...")
    for sheet_name in BANK_SHEETS:
        df = load_sheet(
            spreadsheet, sheet_name,
            source_type=SOURCE_TYPE_BANK,
            header_row=BANK_HEADER_ROW,
            column_mapping=BANK_COLUMN_MAPPING,
            column_aliases=BANK_COLUMN_ALIASES,
        )
        if not df.empty:
            all_dfs.append(df)

    if not all_dfs:
        logger.error("Не удалось загрузить данные ни с одного листа.")
        return pd.DataFrame()

    combined = pd.concat(all_dfs, ignore_index=True)
    logger.info(f"Всего загружено: {len(combined)} транзакций из {len(all_dfs)} листов.")
    return combined


def run_full_update() -> dict:
    """
    Полная синхронизация: загружает из Google Sheets, сохраняет в SQLite.
    Возвращает {"success": bool, "count": int, "message": str}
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
                    "2. Правильные ли названия столбцов в COLUMN_MAPPING?\n"
                    "3. Файл credentials.json на месте?"
                ),
            }

        save_transactions(df)
        elapsed = (datetime.now() - start_time).seconds
        message = f"Загружено {len(df)} транзакций за {elapsed} сек."
        logger.info(message)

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

def _extract_first_line(text) -> "str | None":
    """
    Берёт только первую строку из многострочного текста.
    Пример:
      'Мегадента ЗАО\n2015-Е00002083 от 01.12.2015\n...' → 'Мегадента ЗАО'
    """
    if not text or not str(text).strip():
        return None
    first = str(text).split("\n")[0].strip()
    return first if first else None


def _parse_date(value) -> "pd.Timestamp | None":
    """Парсит дату в различных форматах: DD.MM.YYYY, YYYY-MM-DD и др."""
    if not value or str(value).strip() == "":
        return None

    value = str(value).strip()

    date_formats = [
        "%d.%m.%Y",
        "%d.%m.%y",
        "%Y-%m-%d",
        "%d/%m/%Y",
        "%d/%m/%y",
        "%d.%m.%Y %H:%M:%S",
        "%d.%m.%Y %H:%M",
    ]

    for fmt in date_formats:
        try:
            return pd.to_datetime(value, format=fmt)
        except (ValueError, TypeError):
            continue

    try:
        return pd.to_datetime(value, dayfirst=True)
    except (ValueError, TypeError):
        return None


def _parse_amount(value) -> "float | None":
    """
    Парсит сумму. Поддерживает:
    - Русский формат: 1 234 567,89
    - Отрицательные: -1 500,00
    - Пустые строки → None
    """
    if not value or str(value).strip() == "":
        return None

    try:
        cleaned = (
            str(value)
            .strip()
            .replace("\xa0", "")
            .replace(" ", "")
            .replace(",", ".")
        )
        # Оставляем только цифры, точку и знак минуса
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
        print("Теперь запусти дашборд: streamlit run app.py")
    else:
        print(f"\n✗ Ошибка!")
        print(result["message"])
        print("\nПодробная инструкция: CLAUDE.md → 'Если что-то пошло не так'")
