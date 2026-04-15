"""
app.py — Главный файл дашборда ДДС

Запуск:
    streamlit run app.py

Дашборд откроется в браузере по адресу http://localhost:8501
"""

import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from datetime import date, timedelta, datetime
import io

from database import (
    load_transactions,
    load_all_transactions,
    get_last_update,
    get_unique_values,
    get_db_stats,
    init_db,
)
from data_loader import run_full_update
from config import INCOME_VALUE, EXPENSE_VALUE, SOURCE_TYPE_CASH, SOURCE_TYPE_BANK

# ---------------------------------------------------------------
# Настройки страницы
# ---------------------------------------------------------------
st.set_page_config(
    page_title="ДДС — Движение Денежных Средств",
    page_icon="💰",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------
# Стили
# ---------------------------------------------------------------
st.markdown("""
<style>
    /* Метрики */
    [data-testid="stMetric"] {
        background-color: #f8f9fa;
        border: 1px solid #e9ecef;
        border-radius: 8px;
        padding: 12px 16px;
    }
    /* Заголовок */
    .main-title {
        font-size: 1.8rem;
        font-weight: 700;
        color: #1a1a2e;
        margin-bottom: 0.2rem;
    }
    /* Положительная сумма */
    .amount-positive { color: #28a745; font-weight: 600; }
    /* Отрицательная сумма */
    .amount-negative { color: #dc3545; font-weight: 600; }
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------

def format_currency(value: float) -> str:
    """Форматирует число как денежную сумму: 1234567.89 → '1 234 568 ₽'"""
    if pd.isna(value):
        return "0 ₽"
    return f"{value:,.0f} ₽".replace(",", " ")


def get_date_range(period: str) -> tuple[date, date]:
    """Возвращает (дата_начала, дата_конца) для выбранного периода."""
    today = date.today()

    if period == "Сегодня":
        return today, today
    elif period == "Текущая неделя":
        start = today - timedelta(days=today.weekday())
        return start, today
    elif period == "Текущий месяц":
        return today.replace(day=1), today
    elif period == "Текущий квартал":
        quarter_start_month = ((today.month - 1) // 3) * 3 + 1
        return today.replace(month=quarter_start_month, day=1), today
    elif period == "Текущий год":
        return today.replace(month=1, day=1), today
    elif period == "С начала года":
        return today.replace(month=1, day=1), today
    elif period == "Прошлый месяц":
        first_day = today.replace(day=1)
        last_day_prev = first_day - timedelta(days=1)
        return last_day_prev.replace(day=1), last_day_prev
    elif period == "Прошлый год":
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    elif period == "Все данные":
        return date(2000, 1, 1), today
    else:
        return today.replace(month=1, day=1), today


@st.cache_data(ttl=300)  # Кэш на 5 минут
def get_cached_data():
    """Загружает все данные из БД (кэшируется на 5 мин)."""
    return load_all_transactions()


def clear_cache():
    """Очищает кэш Streamlit."""
    get_cached_data.clear()


# ---------------------------------------------------------------
# Инициализация
# ---------------------------------------------------------------
init_db()


# ---------------------------------------------------------------
# БОКОВАЯ ПАНЕЛЬ — Фильтры и обновление
# ---------------------------------------------------------------
with st.sidebar:
    st.markdown("## 💰 ДДС Дашборд")
    st.divider()

    # --- Кнопка обновления ---
    st.markdown("### 🔄 Данные")
    last_update = get_last_update()
    if last_update:
        st.caption(f"Обновлено: {last_update}")
    else:
        st.caption("Данных нет — загрузи из Google Sheets")

    if st.button("🔄 Обновить данные", use_container_width=True, type="primary"):
        with st.spinner("Загрузка из Google Sheets..."):
            result = run_full_update()
        if result["success"]:
            clear_cache()
            st.success(f"✓ {result['message']}")
            st.rerun()
        else:
            st.error(result["message"])

    st.divider()

    # --- Период ---
    st.markdown("### 📅 Период")
    period_options = [
        "Текущий месяц",
        "Текущий квартал",
        "Текущий год",
        "С начала года",
        "Сегодня",
        "Текущая неделя",
        "Прошлый месяц",
        "Прошлый год",
        "Все данные",
        "Произвольный",
    ]
    selected_period = st.selectbox("Период", period_options, index=0, label_visibility="collapsed")

    if selected_period == "Произвольный":
        col1, col2 = st.columns(2)
        with col1:
            date_from = st.date_input("С", value=date.today().replace(day=1))
        with col2:
            date_to = st.date_input("По", value=date.today())
    else:
        date_from, date_to = get_date_range(selected_period)
        st.caption(f"{date_from.strftime('%d.%m.%Y')} — {date_to.strftime('%d.%m.%Y')}")

    st.divider()

    # --- Фильтры ---
    st.markdown("### 🔍 Фильтры")

    # Тип операции
    type_filter = st.multiselect(
        "Тип операции",
        options=[INCOME_VALUE, EXPENSE_VALUE],
        default=[],
        placeholder="Все типы",
    )

    # Источник
    source_filter = st.multiselect(
        "Источник",
        options=[SOURCE_TYPE_CASH, SOURCE_TYPE_BANK],
        default=[],
        placeholder="Все источники",
    )

    # Статьи ДДС
    all_articles = get_unique_values("article")
    article_filter = st.multiselect(
        "Статья ДДС",
        options=all_articles,
        default=[],
        placeholder="Все статьи",
    )

    # Контрагенты
    all_counterparties = get_unique_values("counterparty")
    counterparty_filter = st.multiselect(
        "Контрагент",
        options=all_counterparties,
        default=[],
        placeholder="Все контрагенты",
    )

    # Филиал (только для наличных)
    all_branches = get_unique_values("branch")
    branch_filter = st.multiselect(
        "Филиал",
        options=all_branches,
        default=[],
        placeholder="Все филиалы",
    )

    # Кошелёк
    all_wallets = get_unique_values("wallet")
    wallet_filter = st.multiselect(
        "Кошелёк",
        options=all_wallets,
        default=[],
        placeholder="Все кошельки",
    )

    st.divider()
    st.caption("Проект ДДС Автоматизация")


# ---------------------------------------------------------------
# ЗАГРУЗКА И ФИЛЬТРАЦИЯ ДАННЫХ
# ---------------------------------------------------------------
df_all = load_transactions(
    date_from=date_from.strftime("%Y-%m-%d"),
    date_to=date_to.strftime("%Y-%m-%d"),
    types=type_filter if type_filter else None,
    articles=article_filter if article_filter else None,
    counterparties=counterparty_filter if counterparty_filter else None,
    source_types=source_filter if source_filter else None,
    branches=branch_filter if branch_filter else None,
    wallets=wallet_filter if wallet_filter else None,
)

# ---------------------------------------------------------------
# ОСНОВНАЯ ОБЛАСТЬ
# ---------------------------------------------------------------
st.markdown('<p class="main-title">💰 Движение Денежных Средств</p>', unsafe_allow_html=True)

# Проверка наличия данных
stats = get_db_stats()
if stats["total"] == 0:
    st.info(
        "**Данных пока нет.** Нажми кнопку **🔄 Обновить данные** в левой панели, "
        "чтобы загрузить данные из Google Sheets.\n\n"
        "Если возникла ошибка — смотри инструкцию в файле **CLAUDE.md**."
    )
    st.stop()

if df_all.empty:
    st.warning("По выбранным фильтрам данных нет. Попробуй изменить период или убери фильтры.")
    st.stop()


# ---------------------------------------------------------------
# ВКЛАДКИ
# ---------------------------------------------------------------
tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "📊 Обзор",
    "📋 Статьи ДДС",
    "🏢 По филиалам",
    "🤝 Контрагенты",
    "📄 Все операции",
])


# ===============================================================
# ВКЛАДКА 1 — ОБЗОР
# ===============================================================
with tab1:
    # Разделяем приходы и расходы
    df_income = df_all[df_all["type"] == INCOME_VALUE] if "type" in df_all.columns else pd.DataFrame()
    df_expense = df_all[df_all["type"] == EXPENSE_VALUE] if "type" in df_all.columns else pd.DataFrame()

    total_income = df_income["amount"].sum() if not df_income.empty else 0
    total_expense = df_expense["amount"].sum() if not df_expense.empty else 0
    balance = total_income - total_expense
    total_count = len(df_all)

    # --- KPI карточки ---
    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric(
            "💚 Итого приход",
            format_currency(total_income),
            delta=None,
        )
    with col2:
        st.metric(
            "❤️ Итого расход",
            format_currency(total_expense),
        )
    with col3:
        delta_color = "normal" if balance >= 0 else "inverse"
        st.metric(
            "💰 Баланс",
            format_currency(balance),
            delta=f"{'↑' if balance >= 0 else '↓'} {format_currency(abs(balance))}",
            delta_color=delta_color,
        )
    with col4:
        st.metric("📝 Операций", f"{total_count:,}".replace(",", " "))

    st.divider()

    # --- График по периодам ---
    if "date" in df_all.columns and not df_all.empty:
        # Определяем группировку по периоду
        total_days = (date_to - date_from).days
        if total_days <= 31:
            freq = "D"
            freq_label = "день"
        elif total_days <= 93:
            freq = "W"
            freq_label = "неделю"
        elif total_days <= 730:
            freq = "ME"
            freq_label = "месяц"
        else:
            freq = "QE"
            freq_label = "квартал"

        # Группируем данные
        df_plot = df_all.copy()
        df_plot["period"] = df_plot["date"].dt.to_period(freq[0]).astype(str)

        grouped = df_plot.groupby(["period", "type"])["amount"].sum().reset_index()
        grouped_pivot = grouped.pivot(index="period", columns="type", values="amount").fillna(0)

        col_left, col_right = st.columns([2, 1])

        with col_left:
            st.markdown(f"**Приходы и расходы по {freq_label}м**")
            if not grouped_pivot.empty:
                fig_bar = go.Figure()

                if INCOME_VALUE in grouped_pivot.columns:
                    fig_bar.add_trace(go.Bar(
                        name="Приход",
                        x=grouped_pivot.index,
                        y=grouped_pivot[INCOME_VALUE],
                        marker_color="#28a745",
                        opacity=0.85,
                    ))

                if EXPENSE_VALUE in grouped_pivot.columns:
                    fig_bar.add_trace(go.Bar(
                        name="Расход",
                        x=grouped_pivot.index,
                        y=grouped_pivot[EXPENSE_VALUE],
                        marker_color="#dc3545",
                        opacity=0.85,
                    ))

                fig_bar.update_layout(
                    barmode="group",
                    xaxis_title="",
                    yaxis_title="Сумма, ₽",
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                    margin=dict(l=0, r=0, t=30, b=0),
                    height=350,
                    plot_bgcolor="white",
                )
                fig_bar.update_yaxes(tickformat=",.0f", separatethousands=True)
                st.plotly_chart(fig_bar, use_container_width=True)

        with col_right:
            st.markdown("**Структура за период**")
            if total_income > 0 or total_expense > 0:
                fig_pie = go.Figure(data=[go.Pie(
                    labels=["Приход", "Расход"],
                    values=[total_income, total_expense],
                    marker_colors=["#28a745", "#dc3545"],
                    hole=0.4,
                    textinfo="label+percent",
                )])
                fig_pie.update_layout(
                    showlegend=False,
                    margin=dict(l=0, r=0, t=10, b=0),
                    height=350,
                )
                st.plotly_chart(fig_pie, use_container_width=True)

    # --- График баланса нарастающим итогом ---
    st.markdown("**Баланс нарастающим итогом**")
    if "date" in df_all.columns and not df_all.empty:
        df_balance = df_all.copy().sort_values("date")
        df_balance["signed_amount"] = df_balance.apply(
            lambda r: r["amount"] if r.get("type") == INCOME_VALUE else -r["amount"],
            axis=1,
        )
        df_balance["cumulative"] = df_balance["signed_amount"].cumsum()

        fig_line = px.line(
            df_balance,
            x="date",
            y="cumulative",
            color_discrete_sequence=["#007bff"],
        )
        fig_line.add_hline(y=0, line_dash="dash", line_color="gray", opacity=0.5)
        fig_line.update_layout(
            xaxis_title="",
            yaxis_title="Накопленный баланс, ₽",
            margin=dict(l=0, r=0, t=10, b=0),
            height=280,
            plot_bgcolor="white",
        )
        fig_line.update_yaxes(tickformat=",.0f")
        st.plotly_chart(fig_line, use_container_width=True)


# ===============================================================
# ВКЛАДКА 2 — СТАТЬИ ДДС
# ===============================================================
with tab2:
    if "article" not in df_all.columns or df_all["article"].isna().all():
        st.info("Нет данных по статьям ДДС. Проверь названия столбцов в config.py.")
    else:
        df_art = df_all[df_all["article"].notna() & (df_all["article"] != "")].copy()

        if df_art.empty:
            st.warning("Нет данных по статьям.")
        else:
            # Выбор типа для анализа
            analysis_type = st.radio(
                "Анализировать:",
                options=[EXPENSE_VALUE, INCOME_VALUE, "Все"],
                horizontal=True,
            )

            if analysis_type != "Все":
                df_art = df_art[df_art["type"] == analysis_type]

            if df_art.empty:
                st.warning(f"Нет данных типа '{analysis_type}'.")
            else:
                art_summary = (
                    df_art.groupby("article")["amount"]
                    .agg(["sum", "count"])
                    .reset_index()
                    .rename(columns={"article": "Статья", "sum": "Сумма", "count": "Операций"})
                    .sort_values("Сумма", ascending=False)
                )
                art_summary["Доля, %"] = (art_summary["Сумма"] / art_summary["Сумма"].sum() * 100).round(1)
                art_summary["Сумма (руб)"] = art_summary["Сумма"].apply(format_currency)

                col_left, col_right = st.columns([3, 2])

                with col_left:
                    # Горизонтальный бар
                    st.markdown(f"**Топ статей по сумме — {analysis_type}**")
                    fig_hbar = px.bar(
                        art_summary.head(20).sort_values("Сумма"),
                        x="Сумма",
                        y="Статья",
                        orientation="h",
                        text="Сумма (руб)",
                        color="Сумма",
                        color_continuous_scale=["#ffc107", "#dc3545"] if analysis_type == EXPENSE_VALUE else ["#a8d5e2", "#28a745"],
                    )
                    fig_hbar.update_layout(
                        xaxis_title="",
                        yaxis_title="",
                        showlegend=False,
                        coloraxis_showscale=False,
                        margin=dict(l=0, r=120, t=10, b=0),
                        height=max(350, len(art_summary.head(20)) * 35),
                        plot_bgcolor="white",
                    )
                    fig_hbar.update_traces(textposition="outside")
                    st.plotly_chart(fig_hbar, use_container_width=True)

                with col_right:
                    st.markdown("**Сводная таблица по статьям**")
                    st.dataframe(
                        art_summary[["Статья", "Сумма (руб)", "Доля, %", "Операций"]],
                        use_container_width=True,
                        hide_index=True,
                    )

                # Сводная таблица статья × месяц
                st.markdown("**Статья ДДС × Месяц (сводная)**")
                if "date" in df_art.columns:
                    df_art = df_art.copy()
                    df_art["month"] = df_art["date"].dt.to_period("M").astype(str)
                    pivot = (
                        df_art.groupby(["article", "month"])["amount"]
                        .sum()
                        .unstack(fill_value=0)
                    )
                    pivot_display = pivot.map(lambda x: f"{x:,.0f}".replace(",", " ") if x != 0 else "—")
                    pivot_display.index.name = "Статья"
                    st.dataframe(pivot_display, use_container_width=True)


# ===============================================================
# ВКЛАДКА 3 — ПО ФИЛИАЛАМ
# ===============================================================
with tab3:
    if "branch" not in df_all.columns or df_all["branch"].isna().all():
        st.info("Нет данных по филиалам. Присутствует только в листах наличных.")
    else:
        df_br = df_all[df_all["branch"].notna() & (df_all["branch"] != "")].copy()

        if df_br.empty:
            st.warning("Нет данных по филиалам.")
        else:
            br_summary = (
                df_br.groupby(["branch", "type"])["amount"]
                .sum()
                .unstack(fill_value=0)
                .reset_index()
                .rename(columns={"branch": "Филиал"})
            )
            if INCOME_VALUE in br_summary.columns:
                br_summary = br_summary.rename(columns={INCOME_VALUE: "Приход"})
            if EXPENSE_VALUE in br_summary.columns:
                br_summary = br_summary.rename(columns={EXPENSE_VALUE: "Расход"})
            if "Приход" not in br_summary.columns:
                br_summary["Приход"] = 0
            if "Расход" not in br_summary.columns:
                br_summary["Расход"] = 0
            br_summary["Баланс"] = br_summary["Приход"] - br_summary["Расход"]
            br_summary = br_summary.sort_values("Баланс", ascending=False)

            # KPI по всем филиалам
            col1, col2, col3 = st.columns(3)
            with col1:
                st.metric("💚 Приход (все филиалы)", format_currency(br_summary["Приход"].sum()))
            with col2:
                st.metric("❤️ Расход (все филиалы)", format_currency(br_summary["Расход"].sum()))
            with col3:
                st.metric("💰 Баланс (все филиалы)", format_currency(br_summary["Баланс"].sum()))

            st.divider()

            # Grouped bar chart
            st.markdown("**Приходы и расходы по филиалам**")
            fig_br = go.Figure()
            fig_br.add_trace(go.Bar(
                name="Приход", x=br_summary["Филиал"], y=br_summary["Приход"],
                marker_color="#28a745", opacity=0.85,
            ))
            fig_br.add_trace(go.Bar(
                name="Расход", x=br_summary["Филиал"], y=br_summary["Расход"],
                marker_color="#dc3545", opacity=0.85,
            ))
            fig_br.update_layout(
                barmode="group",
                xaxis_title="",
                yaxis_title="Сумма, ₽",
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                margin=dict(l=0, r=0, t=30, b=0),
                height=380,
                plot_bgcolor="white",
            )
            st.plotly_chart(fig_br, use_container_width=True)

            # Таблица
            display_br = br_summary.copy()
            for col in ["Приход", "Расход", "Баланс"]:
                display_br[col] = display_br[col].apply(format_currency)
            st.dataframe(display_br, use_container_width=True, hide_index=True)

            # Статья × Филиал
            st.markdown("**Статья ДДС × Филиал (сводная)**")
            if "article" in df_br.columns:
                pivot_br = (
                    df_br[df_br["article"].notna()]
                    .groupby(["article", "branch"])["amount"]
                    .sum()
                    .unstack(fill_value=0)
                )
                pivot_br_display = pivot_br.map(lambda x: f"{x:,.0f}".replace(",", " ") if x != 0 else "—")
                pivot_br_display.index.name = "Статья"
                st.dataframe(pivot_br_display, use_container_width=True)


# ===============================================================
# ВКЛАДКА 4 — КОНТРАГЕНТЫ
# ===============================================================
with tab4:
    if "counterparty" not in df_all.columns or df_all["counterparty"].isna().all():
        st.info("Нет данных по контрагентам. Проверь COLUMN_MAPPING в config.py.")
    else:
        df_cp = df_all[df_all["counterparty"].notna() & (df_all["counterparty"] != "")].copy()

        if df_cp.empty:
            st.warning("Нет данных по контрагентам.")
        else:
            col1, col2 = st.columns([1, 1])

            with col1:
                # Топ-10 по приходам
                st.markdown("**Топ-10 контрагентов по приходам**")
                top_income = (
                    df_cp[df_cp["type"] == INCOME_VALUE]
                    .groupby("counterparty")["amount"].sum()
                    .nlargest(10)
                    .reset_index()
                    .rename(columns={"counterparty": "Контрагент", "amount": "Сумма"})
                )
                if not top_income.empty:
                    fig_cp_in = px.bar(
                        top_income.sort_values("Сумма"),
                        x="Сумма",
                        y="Контрагент",
                        orientation="h",
                        color_discrete_sequence=["#28a745"],
                    )
                    fig_cp_in.update_layout(
                        margin=dict(l=0, r=0, t=10, b=0),
                        height=350,
                        plot_bgcolor="white",
                        xaxis_title="",
                    )
                    st.plotly_chart(fig_cp_in, use_container_width=True)
                else:
                    st.info("Нет данных о приходах по контрагентам.")

            with col2:
                # Топ-10 по расходам
                st.markdown("**Топ-10 контрагентов по расходам**")
                top_expense = (
                    df_cp[df_cp["type"] == EXPENSE_VALUE]
                    .groupby("counterparty")["amount"].sum()
                    .nlargest(10)
                    .reset_index()
                    .rename(columns={"counterparty": "Контрагент", "amount": "Сумма"})
                )
                if not top_expense.empty:
                    fig_cp_ex = px.bar(
                        top_expense.sort_values("Сумма"),
                        x="Сумма",
                        y="Контрагент",
                        orientation="h",
                        color_discrete_sequence=["#dc3545"],
                    )
                    fig_cp_ex.update_layout(
                        margin=dict(l=0, r=0, t=10, b=0),
                        height=350,
                        plot_bgcolor="white",
                        xaxis_title="",
                    )
                    st.plotly_chart(fig_cp_ex, use_container_width=True)
                else:
                    st.info("Нет данных о расходах по контрагентам.")

            # Детальная таблица
            st.markdown("**Детализация по контрагентам**")
            cp_detail = (
                df_cp.groupby(["counterparty", "type"])["amount"]
                .sum()
                .unstack(fill_value=0)
                .reset_index()
                .rename(columns={"counterparty": "Контрагент"})
            )
            if INCOME_VALUE in cp_detail.columns:
                cp_detail = cp_detail.rename(columns={INCOME_VALUE: "Приход"})
            if EXPENSE_VALUE in cp_detail.columns:
                cp_detail = cp_detail.rename(columns={EXPENSE_VALUE: "Расход"})

            if "Приход" not in cp_detail.columns:
                cp_detail["Приход"] = 0
            if "Расход" not in cp_detail.columns:
                cp_detail["Расход"] = 0

            cp_detail["Баланс"] = cp_detail["Приход"] - cp_detail["Расход"]
            cp_detail = cp_detail.sort_values("Баланс", ascending=False)

            # Форматируем для отображения
            for col in ["Приход", "Расход", "Баланс"]:
                if col in cp_detail.columns:
                    cp_detail[col] = cp_detail[col].apply(format_currency)

            st.dataframe(cp_detail, use_container_width=True, hide_index=True)


# ===============================================================
# ВКЛАДКА 5 — ВСЕ ОПЕРАЦИИ
# ===============================================================
with tab5:
    st.markdown(f"**Всего операций: {len(df_all):,}**".replace(",", " "))

    # Подготовка для отображения
    df_display = df_all.copy()

    # Красивые названия колонок
    column_labels = {
        "date": "Дата",
        "amount": "Сумма",
        "type": "Тип",
        "category": "Категория",
        "article": "Статья",
        "counterparty": "Контрагент",
        "comment": "Комментарий",
        "source_sheet": "Лист",
        "source_type": "Источник",
    }
    df_display = df_display.rename(columns={k: v for k, v in column_labels.items() if k in df_display.columns})

    # Форматируем дату
    if "Дата" in df_display.columns:
        df_display["Дата"] = df_display["Дата"].dt.strftime("%d.%m.%Y")

    # Форматируем сумму
    if "Сумма" in df_display.columns:
        df_display["Сумма"] = df_display["Сумма"].apply(
            lambda x: f"{x:,.2f}".replace(",", " ") if pd.notna(x) else ""
        )

    # Убираем служебные колонки
    for col in ["id", "updated_at"]:
        if col in df_display.columns:
            df_display = df_display.drop(columns=[col])

    st.dataframe(df_display, use_container_width=True, hide_index=True, height=500)

    # --- Кнопка скачивания Excel ---
    st.markdown("---")
    if not df_display.empty:
        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            df_display.to_excel(writer, sheet_name="ДДС", index=False)
        buffer.seek(0)

        filename = f"DDS_{date_from.strftime('%Y%m%d')}_{date_to.strftime('%Y%m%d')}.xlsx"
        st.download_button(
            label="📥 Скачать Excel",
            data=buffer,
            file_name=filename,
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
