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
from datetime import date, timedelta
import io

from database import (
    load_transactions,
    get_last_update,
    get_unique_values,
    get_db_stats,
    init_db,
)
from data_loader import run_full_update
from config import (
    INCOME_VALUE, EXPENSE_VALUE, RETURN_TYPE,
    SOURCE_TYPE_CASH, SOURCE_TYPE_BANK,
)

# ---------------------------------------------------------------
# Настройки страницы
# ---------------------------------------------------------------
st.set_page_config(
    page_title="ДДС — Движение Денежных Средств",
    page_icon="💰",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Минимальный CSS — только то что не ломает тёмную тему
st.markdown("""
<style>
    .main-title { font-size: 1.6rem; font-weight: 700; margin-bottom: 0.2rem; }
    .total-row  { font-weight: 700; }
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------

def fmt(value: float) -> str:
    """1 234 567.89 → '1 234 568 ₽'"""
    if pd.isna(value) or value is None:
        return "0 ₽"
    return f"{value:,.0f} ₽".replace(",", "\u2009")   # тонкий пробел


def get_date_range(period: str) -> tuple[date, date]:
    today = date.today()
    if period == "Сегодня":
        return today, today
    elif period == "Текущая неделя":
        return today - timedelta(days=today.weekday()), today
    elif period == "Текущий месяц":
        return today.replace(day=1), today
    elif period == "Текущий квартал":
        m = ((today.month - 1) // 3) * 3 + 1
        return today.replace(month=m, day=1), today
    elif period == "Текущий год" or period == "С начала года":
        return today.replace(month=1, day=1), today
    elif period == "Прошлый месяц":
        first = today.replace(day=1)
        last = first - timedelta(days=1)
        return last.replace(day=1), last
    elif period == "Прошлый год":
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    else:  # Все данные
        return date(2000, 1, 1), today


def add_totals_row(df: pd.DataFrame, label_col: str, sum_cols: list, label="ИТОГО") -> pd.DataFrame:
    """Добавляет строку итогов в конец DataFrame."""
    totals = {label_col: label}
    for col in sum_cols:
        if col in df.columns:
            totals[col] = df[col].sum() if df[col].dtype in ["float64", "int64"] else ""
    for col in df.columns:
        if col not in totals:
            totals[col] = ""
    return pd.concat([df, pd.DataFrame([totals])], ignore_index=True)


def assess_trend(delta_pct) -> str:
    """Оценивает динамику по изменению в процентах. Порог ±5%."""
    if delta_pct is None or pd.isna(delta_pct):
        return "—"
    if delta_pct > 5:
        return "▲ Рост"
    if delta_pct < -5:
        return "▼ Снижение"
    return "≈ Стабильно"


@st.cache_data(ttl=300)
def cached_load(date_from, date_to, types, articles, counterparties, source_types, branches, wallets):
    return load_transactions(
        date_from=date_from, date_to=date_to,
        types=types or None,
        articles=articles or None,
        counterparties=counterparties or None,
        source_types=source_types or None,
        branches=branches or None,
        wallets=wallets or None,
    )


def clear_cache():
    cached_load.clear()


# ---------------------------------------------------------------
# Инициализация БД
# ---------------------------------------------------------------
init_db()


# ===============================================================
# БОКОВАЯ ПАНЕЛЬ
# ===============================================================
with st.sidebar:
    st.markdown("## 💰 ДДС Дашборд")
    st.divider()

    # --- Обновление данных ---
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
        "Текущий месяц", "Текущий квартал", "С начала года",
        "Текущий год", "Сегодня", "Текущая неделя",
        "Прошлый месяц", "Прошлый год", "Все данные", "Произвольный",
    ]
    selected_period = st.selectbox("Период", period_options, index=0, label_visibility="collapsed")

    if selected_period == "Произвольный":
        c1, c2 = st.columns(2)
        date_from = c1.date_input("С", value=date.today().replace(day=1))
        date_to   = c2.date_input("По", value=date.today())
    else:
        date_from, date_to = get_date_range(selected_period)
        st.caption(f"{date_from.strftime('%d.%m.%Y')} — {date_to.strftime('%d.%m.%Y')}")

    st.divider()

    # --- Фильтры ---
    st.markdown("### 🔍 Фильтры")

    type_filter = st.multiselect(
        "Тип операции",
        options=[INCOME_VALUE, RETURN_TYPE, EXPENSE_VALUE],
        default=[],
        placeholder="Все типы",
    )
    source_filter = st.multiselect(
        "Источник",
        options=[SOURCE_TYPE_CASH, SOURCE_TYPE_BANK],
        default=[],
        placeholder="Все источники",
    )
    article_filter = st.multiselect(
        "Статья ДДС",
        options=get_unique_values("article"),
        default=[],
        placeholder="Все статьи",
    )
    counterparty_filter = st.multiselect(
        "Контрагент",
        options=get_unique_values("counterparty"),
        default=[],
        placeholder="Все контрагенты",
    )
    branch_filter = st.multiselect(
        "Филиал",
        options=get_unique_values("branch"),
        default=[],
        placeholder="Все филиалы",
    )
    wallet_filter = st.multiselect(
        "Кошелёк",
        options=get_unique_values("wallet"),
        default=[],
        placeholder="Все кошельки",
    )

    st.divider()

    # --- Настройки отображения ---
    st.markdown("### ⚙️ Настройки")
    with st.expander("Показать/скрыть блоки"):
        show_bar    = st.checkbox("График по периодам",        value=True)
        show_pie    = st.checkbox("Структура (круговая)",      value=True)
        show_art_chart  = st.checkbox("Диаграмма статей ДДС", value=True)
        show_pivot  = st.checkbox("Сводная статья × месяц",   value=True)
        show_branch_chart = st.checkbox("Диаграмма по филиалам", value=True)
        show_cp_charts = st.checkbox("Диаграммы контрагентов", value=True)

    st.divider()
    st.caption("ДДС Автоматизация")


# ---------------------------------------------------------------
# ЗАГРУЗКА ДАННЫХ
# ---------------------------------------------------------------
df_all = cached_load(
    date_from=date_from.strftime("%Y-%m-%d"),
    date_to=date_to.strftime("%Y-%m-%d"),
    types=tuple(type_filter),
    articles=tuple(article_filter),
    counterparties=tuple(counterparty_filter),
    source_types=tuple(source_filter),
    branches=tuple(branch_filter),
    wallets=tuple(wallet_filter),
)

# ---------------------------------------------------------------
# ЗАГОЛОВОК
# ---------------------------------------------------------------
st.markdown('<p class="main-title">💰 Движение Денежных Средств</p>', unsafe_allow_html=True)

stats = get_db_stats()
if stats["total"] == 0:
    st.info(
        "**Данных пока нет.** Нажми **🔄 Обновить данные** в левой панели.\n\n"
        "Если ошибка — смотри **CLAUDE.md** → раздел «Если что-то пошло не так»."
    )
    st.stop()

if df_all.empty:
    st.warning("По выбранным фильтрам данных нет. Измени период или убери фильтры.")
    st.stop()


# ---------------------------------------------------------------
# ВКЛАДКИ
# ---------------------------------------------------------------
tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
    "📊 Обзор",
    "📋 Статьи ДДС",
    "🏢 По филиалам",
    "🤝 Контрагенты",
    "📄 Все операции",
    "🔀 Сравнение периодов",
])


# ===============================================================
# ВКЛАДКА 1 — ОБЗОР
# ===============================================================
with tab1:
    # Разбиваем по типам
    df_income  = df_all[df_all["type"] == INCOME_VALUE]  if "type" in df_all.columns else pd.DataFrame()
    df_returns = df_all[df_all["type"] == RETURN_TYPE]   if "type" in df_all.columns else pd.DataFrame()
    df_expense = df_all[df_all["type"] == EXPENSE_VALUE] if "type" in df_all.columns else pd.DataFrame()

    total_income  = float(df_income["amount"].sum())  if not df_income.empty  else 0.0
    total_returns = float(df_returns["amount"].sum()) if not df_returns.empty else 0.0
    total_expense = float(df_expense["amount"].sum()) if not df_expense.empty else 0.0
    net_income = total_income - total_returns
    balance    = net_income - total_expense

    # --- KPI (4 карточки) ---
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("💚 Приход (брутто)",   fmt(total_income))
    c2.metric("🔄 Возвраты",          fmt(total_returns))
    c3.metric("💚 Приход (нетто)",    fmt(net_income))
    c4.metric("❤️ Расход",            fmt(total_expense))

    # --- Итоговая строка при фильтрации ---
    if not df_all.empty:
        with st.expander("📊 Итоги по выборке", expanded=True):
            summary_data = {
                "Показатель": ["Приход (брутто)", "Возвраты", "Приход (нетто)", "Расход", "Операций"],
                "Значение":   [fmt(total_income), fmt(total_returns), fmt(net_income),
                               fmt(total_expense), f"{len(df_all):,}".replace(",", "\u2009")],
            }
            st.dataframe(pd.DataFrame(summary_data), hide_index=True, use_container_width=False)

    st.divider()

    # --- График по периодам ---
    if show_bar and "date" in df_all.columns:
        total_days = (date_to - date_from).days
        if total_days <= 31:   freq, freq_label = "D", "дням"
        elif total_days <= 93: freq, freq_label = "W", "неделям"
        elif total_days <= 730:freq, freq_label = "M", "месяцам"
        else:                  freq, freq_label = "Q", "кварталам"

        df_plot = df_all.copy()
        df_plot["period"] = df_plot["date"].dt.to_period(freq).astype(str)

        # Считаем: нетто-приход = Приход - Возврат
        income_by_period = (
            df_plot[df_plot["type"].isin([INCOME_VALUE, RETURN_TYPE])]
            .assign(signed=lambda d: d.apply(
                lambda r: r["amount"] if r["type"] == INCOME_VALUE else -r["amount"], axis=1))
            .groupby("period")["signed"].sum()
        )
        expense_by_period = (
            df_plot[df_plot["type"] == EXPENSE_VALUE]
            .groupby("period")["amount"].sum()
        )

        col_l, col_r = st.columns([2, 1])

        with col_l:
            st.markdown(f"**Приходы и расходы по {freq_label}**")
            fig_bar = go.Figure()
            if not income_by_period.empty:
                fig_bar.add_trace(go.Bar(
                    name="Приход (нетто)", x=income_by_period.index,
                    y=income_by_period.values, marker_color="#28a745", opacity=0.85,
                ))
            if not expense_by_period.empty:
                fig_bar.add_trace(go.Bar(
                    name="Расход", x=expense_by_period.index,
                    y=expense_by_period.values, marker_color="#dc3545", opacity=0.85,
                ))
            fig_bar.update_layout(
                barmode="group", xaxis_title="", yaxis_title="Сумма, ₽",
                legend=dict(orientation="h", y=1.02, x=1, xanchor="right", yanchor="bottom"),
                margin=dict(l=0, r=0, t=30, b=0), height=350,
            )
            fig_bar.update_yaxes(tickformat=",.0f")
            st.plotly_chart(fig_bar, use_container_width=True)

        if show_pie:
            with col_r:
                st.markdown("**Структура**")
                vals  = [v for v in [net_income, total_expense] if v > 0]
                labs  = [l for l, v in zip(["Приход нетто", "Расход"], [net_income, total_expense]) if v > 0]
                clrs  = [c for c, v in zip(["#28a745", "#dc3545"], [net_income, total_expense]) if v > 0]
                if vals:
                    fig_pie = go.Figure(go.Pie(
                        labels=labs, values=vals, marker_colors=clrs,
                        hole=0.45, textinfo="label+percent",
                    ))
                    fig_pie.update_layout(showlegend=False, margin=dict(l=0, r=0, t=10, b=0), height=350)
                    st.plotly_chart(fig_pie, use_container_width=True)

    # --- Баланс нарастающим итогом ---
    # --- Excel всего обзора ---
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        pd.DataFrame(summary_data).to_excel(w, sheet_name="Итоги", index=False)
        df_all.to_excel(w, sheet_name="Данные", index=False)
    buf.seek(0)
    st.download_button(
        "📥 Скачать Excel (вся выборка)",
        data=buf,
        file_name=f"DDS_{date_from.strftime('%Y%m%d')}_{date_to.strftime('%Y%m%d')}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# ===============================================================
# ВКЛАДКА 2 — СТАТЬИ ДДС
# ===============================================================
with tab2:
    if "article" not in df_all.columns or df_all["article"].isna().all():
        st.info("Нет данных по статьям. Проверь названия столбцов в config.py.")
    else:
        analysis_type = st.radio(
            "Анализировать:",
            options=[EXPENSE_VALUE, INCOME_VALUE, RETURN_TYPE, "Все"],
            horizontal=True,
        )

        df_art = df_all[df_all["article"].notna() & (df_all["article"] != "")].copy()
        if analysis_type != "Все":
            df_art = df_art[df_art["type"] == analysis_type]

        if df_art.empty:
            st.warning(f"Нет данных типа «{analysis_type}».")
        else:
            art_sum = (
                df_art.groupby("article")["amount"]
                .agg(sum="sum", count="count")
                .reset_index()
                .rename(columns={"article": "Статья", "sum": "Сумма", "count": "Операций"})
                .sort_values("Сумма", ascending=False)
            )
            art_sum["Доля, %"] = (art_sum["Сумма"] / art_sum["Сумма"].sum() * 100).round(1)

            col_l, col_r = st.columns([3, 2])

            if show_art_chart:
                with col_l:
                    st.markdown(f"**Топ статей — {analysis_type}**")
                    colors = ["#ffc107", "#dc3545"] if analysis_type == EXPENSE_VALUE else \
                             ["#fd7e14", "#dc3545"] if analysis_type == RETURN_TYPE else \
                             ["#a8d5e2", "#28a745"]
                    fig_h = px.bar(
                        art_sum.head(20).sort_values("Сумма"),
                        x="Сумма", y="Статья", orientation="h",
                        text=art_sum.head(20).sort_values("Сумма")["Сумма"].apply(fmt),
                        color="Сумма", color_continuous_scale=colors,
                    )
                    fig_h.update_layout(
                        xaxis_title="", yaxis_title="", showlegend=False,
                        coloraxis_showscale=False,
                        margin=dict(l=0, r=130, t=10, b=0),
                        height=max(350, len(art_sum.head(20)) * 38),
                    )
                    fig_h.update_traces(textposition="outside")
                    st.plotly_chart(fig_h, use_container_width=True)

            with col_r:
                st.markdown("**Таблица с итогом**")
                # Добавляем итоговую строку
                display = art_sum[["Статья", "Сумма", "Доля, %", "Операций"]].copy()
                totals  = pd.DataFrame([{
                    "Статья": "ИТОГО", "Сумма": art_sum["Сумма"].sum(),
                    "Доля, %": 100.0,  "Операций": art_sum["Операций"].sum(),
                }])
                display = pd.concat([display, totals], ignore_index=True)
                display["Сумма"] = display["Сумма"].apply(fmt)
                st.dataframe(display, hide_index=True, use_container_width=True)

            # Excel для статей
            buf2 = io.BytesIO()
            with pd.ExcelWriter(buf2, engine="openpyxl") as w:
                art_sum.to_excel(w, sheet_name="Статьи", index=False)
            buf2.seek(0)
            st.download_button(
                "📥 Скачать Excel (статьи)",
                data=buf2,
                file_name=f"Статьи_{date_from.strftime('%Y%m%d')}_{date_to.strftime('%Y%m%d')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

            # Сводная статья × месяц
            if show_pivot and "date" in df_art.columns:
                st.markdown("**Статья × Месяц (сводная)**")
                df_art2 = df_art.copy()
                df_art2["month"] = df_art2["date"].dt.to_period("M").astype(str)
                pivot = (
                    df_art2.groupby(["article", "month"])["amount"]
                    .sum().unstack(fill_value=0)
                )
                # Добавляем итог по строкам и колонкам
                pivot["ИТОГО"] = pivot.sum(axis=1)
                totals_row = pivot.sum(axis=0).rename("ИТОГО")
                pivot = pd.concat([pivot, totals_row.to_frame().T])
                pivot.index.name = "Статья"
                pivot_disp = pivot.map(lambda x: fmt(x) if x != 0 else "—")
                st.dataframe(pivot_disp, use_container_width=True)


# ===============================================================
# ВКЛАДКА 3 — ПО ФИЛИАЛАМ
# ===============================================================
with tab3:
    if "branch" not in df_all.columns or df_all["branch"].isna().all():
        st.info("Нет данных по филиалам (только в листах наличных).")
    else:
        df_br = df_all[df_all["branch"].notna() & (df_all["branch"] != "")].copy()
        if df_br.empty:
            st.warning("Нет данных по филиалам.")
        else:
            # Считаем по каждому филиалу
            br_agg = df_br.groupby(["branch", "type"])["amount"].sum().unstack(fill_value=0).reset_index()
            br_agg.columns.name = None
            for col in [INCOME_VALUE, RETURN_TYPE, EXPENSE_VALUE]:
                if col not in br_agg.columns:
                    br_agg[col] = 0.0
            br_agg["Нетто-приход"] = br_agg[INCOME_VALUE] - br_agg[RETURN_TYPE]
            br_agg["Баланс"]       = br_agg["Нетто-приход"] - br_agg[EXPENSE_VALUE]
            br_agg = br_agg.rename(columns={
                "branch": "Филиал",
                INCOME_VALUE: "Приход (брутто)",
                RETURN_TYPE:  "Возвраты",
                EXPENSE_VALUE: "Расход",
            })
            br_agg = br_agg.sort_values("Баланс", ascending=False)

            # KPI
            c1, c2, c3 = st.columns(3)
            c1.metric("💚 Приход нетто (все)", fmt(br_agg["Нетто-приход"].sum()))
            c2.metric("❤️ Расход (все)",       fmt(br_agg["Расход"].sum()))
            c3.metric("💰 Баланс (все)",        fmt(br_agg["Баланс"].sum()))
            st.divider()

            if show_branch_chart:
                st.markdown("**Приход нетто и Расход по филиалам**")
                fig_br = go.Figure()
                fig_br.add_trace(go.Bar(
                    name="Приход (нетто)", x=br_agg["Филиал"], y=br_agg["Нетто-приход"],
                    marker_color="#28a745", opacity=0.85,
                ))
                fig_br.add_trace(go.Bar(
                    name="Расход", x=br_agg["Филиал"], y=br_agg["Расход"],
                    marker_color="#dc3545", opacity=0.85,
                ))
                fig_br.update_layout(
                    barmode="group", xaxis_title="", yaxis_title="Сумма, ₽",
                    legend=dict(orientation="h", y=1.02, x=1, xanchor="right", yanchor="bottom"),
                    margin=dict(l=0, r=0, t=30, b=0), height=380,
                )
                st.plotly_chart(fig_br, use_container_width=True)

            # Таблица с итогом
            st.markdown("**Таблица по филиалам**")
            disp_cols = ["Филиал", "Приход (брутто)", "Возвраты", "Нетто-приход", "Расход", "Баланс"]
            disp_br = br_agg[disp_cols].copy()
            totals_br = pd.DataFrame([{
                "Филиал": "ИТОГО",
                "Приход (брутто)": br_agg["Приход (брутто)"].sum(),
                "Возвраты":        br_agg["Возвраты"].sum(),
                "Нетто-приход":    br_agg["Нетто-приход"].sum(),
                "Расход":          br_agg["Расход"].sum(),
                "Баланс":          br_agg["Баланс"].sum(),
            }])
            disp_br = pd.concat([disp_br, totals_br], ignore_index=True)
            for col in disp_cols[1:]:
                disp_br[col] = disp_br[col].apply(fmt)
            st.dataframe(disp_br, hide_index=True, use_container_width=True)

            # Excel
            buf3 = io.BytesIO()
            with pd.ExcelWriter(buf3, engine="openpyxl") as w:
                br_agg.to_excel(w, sheet_name="Филиалы", index=False)
            buf3.seek(0)
            st.download_button(
                "📥 Скачать Excel (филиалы)",
                data=buf3,
                file_name=f"Филиалы_{date_from.strftime('%Y%m%d')}_{date_to.strftime('%Y%m%d')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

            # Сводная статья × филиал
            if show_pivot and "article" in df_br.columns:
                st.markdown("**Статья ДДС × Филиал (сводная)**")
                pv_br = (
                    df_br[df_br["article"].notna()]
                    .groupby(["article", "branch"])["amount"]
                    .sum().unstack(fill_value=0)
                )
                pv_br["ИТОГО"] = pv_br.sum(axis=1)
                pv_br.loc["ИТОГО"] = pv_br.sum()
                pv_br.index.name = "Статья"
                st.dataframe(pv_br.map(lambda x: fmt(x) if x != 0 else "—"), use_container_width=True)


# ===============================================================
# ВКЛАДКА 4 — КОНТРАГЕНТЫ
# ===============================================================
with tab4:
    if "counterparty" not in df_all.columns or df_all["counterparty"].isna().all():
        st.info("Нет данных по контрагентам. Проверь настройки в config.py.")
    else:
        df_cp = df_all[df_all["counterparty"].notna() & (df_all["counterparty"] != "")].copy()
        if df_cp.empty:
            st.warning("Нет данных по контрагентам.")
        else:
            if show_cp_charts:
                c1, c2 = st.columns(2)
                with c1:
                    st.markdown("**Топ-10 по приходам**")
                    top_in = (
                        df_cp[df_cp["type"] == INCOME_VALUE]
                        .groupby("counterparty")["amount"].sum()
                        .nlargest(10).reset_index()
                        .rename(columns={"counterparty": "Контрагент", "amount": "Сумма"})
                        .sort_values("Сумма")
                    )
                    if not top_in.empty:
                        fig_in = px.bar(top_in, x="Сумма", y="Контрагент",
                                        orientation="h", color_discrete_sequence=["#28a745"])
                        fig_in.update_layout(xaxis_title="", margin=dict(l=0, r=0, t=10, b=0), height=370)
                        st.plotly_chart(fig_in, use_container_width=True)

                with c2:
                    st.markdown("**Топ-10 по расходам**")
                    top_ex = (
                        df_cp[df_cp["type"] == EXPENSE_VALUE]
                        .groupby("counterparty")["amount"].sum()
                        .nlargest(10).reset_index()
                        .rename(columns={"counterparty": "Контрагент", "amount": "Сумма"})
                        .sort_values("Сумма")
                    )
                    if not top_ex.empty:
                        fig_ex = px.bar(top_ex, x="Сумма", y="Контрагент",
                                        orientation="h", color_discrete_sequence=["#dc3545"])
                        fig_ex.update_layout(xaxis_title="", margin=dict(l=0, r=0, t=10, b=0), height=370)
                        st.plotly_chart(fig_ex, use_container_width=True)

            # Сводная таблица контрагент × тип
            st.markdown("**Детализация по контрагентам (с итогом)**")
            cp_agg = df_cp.groupby(["counterparty", "type"])["amount"].sum().unstack(fill_value=0).reset_index()
            cp_agg.columns.name = None
            for col in [INCOME_VALUE, RETURN_TYPE, EXPENSE_VALUE]:
                if col not in cp_agg.columns:
                    cp_agg[col] = 0.0
            cp_agg = cp_agg.rename(columns={
                "counterparty": "Контрагент",
                INCOME_VALUE:   "Приход",
                RETURN_TYPE:    "Возвраты",
                EXPENSE_VALUE:  "Расход",
            })
            cp_agg["Нетто-приход"] = cp_agg["Приход"] - cp_agg["Возвраты"]
            cp_agg["Баланс"] = cp_agg["Нетто-приход"] - cp_agg["Расход"]
            cp_agg = cp_agg.sort_values("Баланс", ascending=False)

            num_cols = ["Приход", "Возвраты", "Нетто-приход", "Расход", "Баланс"]
            totals_cp = pd.DataFrame([{
                "Контрагент": "ИТОГО",
                **{c: cp_agg[c].sum() for c in num_cols},
            }])
            cp_display = pd.concat([cp_agg, totals_cp], ignore_index=True)
            for col in num_cols:
                cp_display[col] = cp_display[col].apply(fmt)

            st.dataframe(
                cp_display[["Контрагент", "Приход", "Возвраты", "Нетто-приход", "Расход", "Баланс"]],
                hide_index=True, use_container_width=True,
            )

            # Excel
            buf4 = io.BytesIO()
            with pd.ExcelWriter(buf4, engine="openpyxl") as w:
                cp_agg.to_excel(w, sheet_name="Контрагенты", index=False)
            buf4.seek(0)
            st.download_button(
                "📥 Скачать Excel (контрагенты)",
                data=buf4,
                file_name=f"Контрагенты_{date_from.strftime('%Y%m%d')}_{date_to.strftime('%Y%m%d')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )


# ===============================================================
# ВКЛАДКА 5 — ВСЕ ОПЕРАЦИИ
# ===============================================================
with tab5:
    st.markdown(f"**Всего операций в выборке: {len(df_all):,}**".replace(",", "\u2009"))

    # Переименовываем для отображения
    col_labels = {
        "date": "Дата", "amount": "Сумма", "type": "Тип",
        "article": "Статья", "counterparty": "Контрагент",
        "comment": "Комментарий", "wallet": "Кошелёк",
        "branch": "Филиал", "analytics_dt": "Аналитика Дт",
        "source_sheet": "Лист", "source_type": "Источник",
    }
    df_disp = df_all.rename(columns={k: v for k, v in col_labels.items() if k in df_all.columns})

    if "Дата" in df_disp.columns:
        df_disp["Дата"] = df_disp["Дата"].dt.strftime("%d.%m.%Y")
    if "Сумма" in df_disp.columns:
        df_disp["Сумма"] = df_disp["Сумма"].apply(
            lambda x: f"{x:,.2f}".replace(",", "\u2009") if pd.notna(x) else ""
        )

    for drop_col in ["id", "updated_at", "analytics_kt"]:
        if drop_col in df_disp.columns:
            df_disp = df_disp.drop(columns=[drop_col])

    st.dataframe(df_disp, use_container_width=True, hide_index=True, height=500)

    # Итоговая строка
    st.markdown(
        f"**Итого приход:** {fmt(total_income)}  |  "
        f"**Возвраты:** {fmt(total_returns)}  |  "
        f"**Итого расход:** {fmt(total_expense)}  |  "
        f"**Баланс:** {fmt(balance)}"
    )

    # Excel
    st.markdown("---")
    buf5 = io.BytesIO()
    with pd.ExcelWriter(buf5, engine="openpyxl") as w:
        df_disp.to_excel(w, sheet_name="Операции", index=False)
    buf5.seek(0)
    fn = f"DDS_операции_{date_from.strftime('%Y%m%d')}_{date_to.strftime('%Y%m%d')}.xlsx"
    st.download_button(
        label="📥 Скачать Excel (все операции)",
        data=buf5, file_name=fn,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# ===============================================================
# ВКЛАДКА 6 — СРАВНЕНИЕ ПЕРИОДОВ
# ===============================================================
with tab6:
    st.markdown("### Сравнение расходов по статьям ДДС между двумя периодами")

    # --- Выбор периодов ---
    today_cp      = date.today()
    first_this_cp = today_cp.replace(day=1)
    last_prev_cp  = first_this_cp - timedelta(days=1)
    first_prev_cp = last_prev_cp.replace(day=1)

    col_pa, col_pb = st.columns(2)
    with col_pa:
        st.markdown("#### 🔵 Период А (база)")
        cp_a1, cp_a2 = st.columns(2)
        period_a_from = cp_a1.date_input("Начало А", value=first_prev_cp, key="cmp_a_from")
        period_a_to   = cp_a2.date_input("Конец А",  value=last_prev_cp,  key="cmp_a_to")
    with col_pb:
        st.markdown("#### 🟠 Период Б (сравнение)")
        cp_b1, cp_b2 = st.columns(2)
        period_b_from = cp_b1.date_input("Начало Б", value=first_this_cp, key="cmp_b_from")
        period_b_to   = cp_b2.date_input("Конец Б",  value=today_cp,      key="cmp_b_to")

    # --- Дополнительные фильтры ---
    with st.expander("🔍 Дополнительные фильтры"):
        cmp_articles = st.multiselect(
            "Статьи ДДС", get_unique_values("article"),
            default=[], placeholder="Все статьи", key="cmp_articles",
        )
        cmp_sources = st.multiselect(
            "Источник", [SOURCE_TYPE_CASH, SOURCE_TYPE_BANK],
            default=[], placeholder="Все источники", key="cmp_sources",
        )

    # --- Загрузка данных за оба периода ---
    df_cmp_a = cached_load(
        date_from=str(period_a_from), date_to=str(period_a_to),
        types=(), articles=tuple(cmp_articles), counterparties=(),
        source_types=tuple(cmp_sources), branches=(), wallets=(),
    )
    df_cmp_b = cached_load(
        date_from=str(period_b_from), date_to=str(period_b_to),
        types=(), articles=tuple(cmp_articles), counterparties=(),
        source_types=tuple(cmp_sources), branches=(), wallets=(),
    )

    if df_cmp_a.empty and df_cmp_b.empty:
        st.warning("Нет данных ни за один из периодов. Измени даты или загрузи данные.")
    else:
        # --- Агрегация расходов и выручки ---
        def _exp_by_article(df):
            if df.empty or "type" not in df.columns:
                return pd.Series(dtype=float)
            return df[df["type"] == EXPENSE_VALUE].groupby("article")["amount"].sum()

        def _net_rev(df):
            if df.empty or "type" not in df.columns:
                return 0.0
            inc = float(df[df["type"] == INCOME_VALUE]["amount"].sum())
            ret = float(df[df["type"] == RETURN_TYPE]["amount"].sum())
            return inc - ret

        exp_a = _exp_by_article(df_cmp_a)
        exp_b = _exp_by_article(df_cmp_b)
        rev_a = _net_rev(df_cmp_a)
        rev_b = _net_rev(df_cmp_b)

        # --- Таблица сравнения ---
        cmp_df = pd.DataFrame({"А": exp_a, "Б": exp_b}).fillna(0)
        cmp_df.index.name = "Статья"
        cmp_df = cmp_df.reset_index()

        cmp_df["Δ ₽"]         = cmp_df["Б"] - cmp_df["А"]
        cmp_df["Δ %"]          = (
            (cmp_df["Б"] - cmp_df["А"]) / cmp_df["А"].replace(0, float("nan")) * 100
        ).round(1)
        cmp_df["% выручки А"] = (
            cmp_df["А"].div(rev_a).mul(100).round(1) if rev_a > 0
            else float("nan")
        )
        cmp_df["% выручки Б"] = (
            cmp_df["Б"].div(rev_b).mul(100).round(1) if rev_b > 0
            else float("nan")
        )
        cmp_df["Динамика"]    = cmp_df["Δ %"].apply(assess_trend)
        cmp_df = cmp_df.sort_values("Δ ₽", ascending=False).reset_index(drop=True)

        total_exp_a = cmp_df["А"].sum()
        total_exp_b = cmp_df["Б"].sum()
        delta_rub   = total_exp_b - total_exp_a
        delta_pct_total = (delta_rub / total_exp_a * 100) if total_exp_a > 0 else float("nan")

        # --- KPI-карточки ---
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("🔵 Расходы А (база)", fmt(total_exp_a))
        k2.metric("🟠 Расходы Б (сравн.)", fmt(total_exp_b))
        k3.metric("📈 Δ в рублях", fmt(delta_rub))
        k4.metric(
            "📊 Δ в %",
            f"{delta_pct_total:+.1f}%" if not pd.isna(delta_pct_total) else "—"
        )
        st.divider()

        # --- График: топ-15 по расходам периода А ---
        lbl_a = f"Период А ({period_a_from.strftime('%d.%m.%Y')}–{period_a_to.strftime('%d.%m.%Y')})"
        lbl_b = f"Период Б ({period_b_from.strftime('%d.%m.%Y')}–{period_b_to.strftime('%d.%m.%Y')})"

        top15 = cmp_df.nlargest(15, "А").sort_values("А")
        if not top15.empty:
            st.markdown("**Топ-15 статей расходов: сравнение периодов**")
            fig_cmp = go.Figure()
            fig_cmp.add_trace(go.Bar(
                name=lbl_a, y=top15["Статья"], x=top15["А"],
                orientation="h", marker_color="#6c757d", opacity=0.85,
            ))
            fig_cmp.add_trace(go.Bar(
                name=lbl_b, y=top15["Статья"], x=top15["Б"],
                orientation="h", marker_color="#fd7e14", opacity=0.85,
            ))
            fig_cmp.update_layout(
                barmode="group", xaxis_title="Сумма, ₽", yaxis_title="",
                legend=dict(orientation="h", y=1.02, x=1, xanchor="right", yanchor="bottom"),
                margin=dict(l=0, r=0, t=30, b=0),
                height=max(420, len(top15) * 52),
            )
            fig_cmp.update_xaxes(tickformat=",.0f")
            st.plotly_chart(fig_cmp, use_container_width=True)

        # --- Отображаемая таблица (строки с форматированием) ---
        st.markdown("**Детальная таблица по статьям**")
        disp_cmp = cmp_df.copy()
        disp_cmp["А"]            = disp_cmp["А"].apply(fmt)
        disp_cmp["Б"]            = disp_cmp["Б"].apply(fmt)
        disp_cmp["Δ ₽"]          = disp_cmp["Δ ₽"].apply(fmt)
        disp_cmp["Δ %"]          = disp_cmp["Δ %"].apply(
            lambda x: f"{x:+.1f}%" if not pd.isna(x) else "—"
        )
        disp_cmp["% выручки А"]  = disp_cmp["% выручки А"].apply(
            lambda x: f"{x:.1f}%" if isinstance(x, float) and not pd.isna(x) else "—"
        )
        disp_cmp["% выручки Б"]  = disp_cmp["% выручки Б"].apply(
            lambda x: f"{x:.1f}%" if isinstance(x, float) and not pd.isna(x) else "—"
        )
        disp_cmp = disp_cmp.rename(columns={"А": lbl_a + ", ₽", "Б": lbl_b + ", ₽"})

        # Строка ИТОГО
        totals_disp = {
            "Статья":             "ИТОГО",
            lbl_a + ", ₽":       fmt(total_exp_a),
            lbl_b + ", ₽":       fmt(total_exp_b),
            "Δ ₽":               fmt(delta_rub),
            "Δ %":               f"{delta_pct_total:+.1f}%" if not pd.isna(delta_pct_total) else "—",
            "% выручки А":       f"{total_exp_a/rev_a*100:.1f}%" if rev_a > 0 else "—",
            "% выручки Б":       f"{total_exp_b/rev_b*100:.1f}%" if rev_b > 0 else "—",
            "Динамика":          assess_trend(delta_pct_total),
        }
        disp_cmp = pd.concat([disp_cmp, pd.DataFrame([totals_disp])], ignore_index=True)
        st.dataframe(disp_cmp, hide_index=True, use_container_width=True)

        # --- Excel-выгрузка ---
        from openpyxl.styles import PatternFill, Font, Alignment
        from openpyxl.formatting.rule import CellIsRule
        from openpyxl.chart import BarChart, Reference

        lbl_a_short = f"{period_a_from.strftime('%d.%m.%Y')}–{period_a_to.strftime('%d.%m.%Y')}"
        lbl_b_short = f"{period_b_from.strftime('%d.%m.%Y')}–{period_b_to.strftime('%d.%m.%Y')}"

        # Числовые данные для Excel (без форматирования строк)
        excel_cmp = cmp_df.copy()
        col_a_xl = f"Период А ({lbl_a_short}), ₽"
        col_b_xl = f"Период Б ({lbl_b_short}), ₽"
        excel_cmp = excel_cmp.rename(columns={"А": col_a_xl, "Б": col_b_xl})

        totals_xl = {
            "Статья":     "ИТОГО",
            col_a_xl:     total_exp_a,
            col_b_xl:     total_exp_b,
            "Δ ₽":        delta_rub,
            "Δ %":        delta_pct_total if not pd.isna(delta_pct_total) else None,
            "% выручки А": (total_exp_a / rev_a * 100) if rev_a > 0 else None,
            "% выручки Б": (total_exp_b / rev_b * 100) if rev_b > 0 else None,
            "Динамика":   assess_trend(delta_pct_total),
        }
        excel_cmp = pd.concat([excel_cmp, pd.DataFrame([totals_xl])], ignore_index=True)
        n_data_rows = len(excel_cmp)

        buf6 = io.BytesIO()
        with pd.ExcelWriter(buf6, engine="openpyxl") as writer:
            # Лист 1: таблица сравнения
            excel_cmp.to_excel(writer, sheet_name="Сравнение", index=False)
            ws_s = writer.sheets["Сравнение"]

            # Ширина столбцов
            ws_s.column_dimensions["A"].width = 38
            for col_letter in ["B", "C", "D", "E", "F", "G", "H"]:
                ws_s.column_dimensions[col_letter].width = 22

            # Форматирование заголовка
            hdr_fill = PatternFill(start_color="2C3E50", end_color="2C3E50", fill_type="solid")
            hdr_font = Font(color="FFFFFF", bold=True)
            for cell in ws_s[1]:
                cell.fill = hdr_fill
                cell.font = hdr_font
                cell.alignment = Alignment(horizontal="center", wrap_text=True)

            # Числовой формат: деньги (столбцы B, C, D)
            for row in ws_s.iter_rows(min_row=2, max_row=n_data_rows + 1, min_col=2, max_col=4):
                for cell in row:
                    if isinstance(cell.value, (int, float)) and cell.value is not None:
                        cell.number_format = "#,##0"

            # Числовой формат: проценты (столбцы E, F, G)
            for row in ws_s.iter_rows(min_row=2, max_row=n_data_rows + 1, min_col=5, max_col=7):
                for cell in row:
                    if isinstance(cell.value, (int, float)) and cell.value is not None:
                        cell.number_format = '0.0"%"'

            # Условное форматирование столбца «Δ %» (колонка E)
            red_fill    = PatternFill(start_color="FFCCCC", end_color="FFCCCC", fill_type="solid")
            green_fill  = PatternFill(start_color="CCFFCC", end_color="CCFFCC", fill_type="solid")
            yellow_fill = PatternFill(start_color="FFFFCC", end_color="FFFFCC", fill_type="solid")
            delta_range = f"E2:E{n_data_rows + 1}"
            ws_s.conditional_formatting.add(
                delta_range, CellIsRule(operator="greaterThan", formula=["5"],       fill=red_fill))
            ws_s.conditional_formatting.add(
                delta_range, CellIsRule(operator="lessThan",    formula=["-5"],      fill=green_fill))
            ws_s.conditional_formatting.add(
                delta_range, CellIsRule(operator="between",     formula=["-5", "5"], fill=yellow_fill))

            # Жирная строка ИТОГО
            for cell in ws_s[n_data_rows + 1]:
                cell.font = Font(bold=True)

            # Лист 2: данные для графика + встроенный BarChart
            chart_data = top15[["Статья", "А", "Б"]].copy().rename(
                columns={"А": lbl_a_short, "Б": lbl_b_short}
            )
            chart_data.to_excel(writer, sheet_name="График", index=False)
            ws_g = writer.sheets["График"]
            ws_g.column_dimensions["A"].width = 35

            n_chart_rows = len(chart_data)
            chart = BarChart()
            chart.type      = "bar"
            chart.grouping  = "clustered"
            chart.title     = f"Расходы по статьям: {lbl_a_short} vs {lbl_b_short}"
            chart.style     = 10
            chart.x_axis.title = "Сумма, ₽"
            chart.y_axis.title = "Статья"

            data_ref = Reference(ws_g, min_col=2, max_col=3, min_row=1, max_row=n_chart_rows + 1)
            cats_ref = Reference(ws_g, min_col=1, min_row=2, max_row=n_chart_rows + 1)
            chart.add_data(data_ref, titles_from_data=True)
            chart.set_categories(cats_ref)
            chart.width  = 26
            chart.height = 18
            ws_g.add_chart(chart, "E2")

        buf6.seek(0)
        fn6 = f"Сравнение_{period_a_from.strftime('%Y%m%d')}_{period_b_to.strftime('%Y%m%d')}.xlsx"
        st.download_button(
            "📥 Скачать Excel (сравнение периодов)",
            data=buf6, file_name=fn6,
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
