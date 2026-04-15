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
        show_cum    = st.checkbox("Баланс нарастающим итогом", value=True)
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
    # Разбиваем по типам
    df_income  = df_all[df_all["type"] == INCOME_VALUE]  if "type" in df_all.columns else pd.DataFrame()
    df_returns = df_all[df_all["type"] == RETURN_TYPE]   if "type" in df_all.columns else pd.DataFrame()
    df_expense = df_all[df_all["type"] == EXPENSE_VALUE] if "type" in df_all.columns else pd.DataFrame()

    total_income  = float(df_income["amount"].sum())  if not df_income.empty  else 0.0
    total_returns = float(df_returns["amount"].sum()) if not df_returns.empty else 0.0
    total_expense = float(df_expense["amount"].sum()) if not df_expense.empty else 0.0
    net_income = total_income - total_returns
    balance    = net_income - total_expense

    # --- KPI (5 карточек) ---
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("💚 Приход (брутто)",   fmt(total_income))
    c2.metric("🔄 Возвраты",          fmt(total_returns))
    c3.metric("💚 Приход (нетто)",    fmt(net_income))
    c4.metric("❤️ Расход",            fmt(total_expense))
    c5.metric("💰 Баланс",            fmt(balance),
              delta=f"{'▲' if balance >= 0 else '▼'} {fmt(abs(balance))}",
              delta_color="normal" if balance >= 0 else "inverse")

    # --- Итоговая строка при фильтрации ---
    if not df_all.empty:
        with st.expander("📊 Итоги по выборке", expanded=True):
            summary_data = {
                "Показатель": ["Приход (брутто)", "Возвраты", "Приход (нетто)", "Расход", "Баланс", "Операций"],
                "Значение":   [fmt(total_income), fmt(total_returns), fmt(net_income),
                               fmt(total_expense), fmt(balance), f"{len(df_all):,}".replace(",", "\u2009")],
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
    if show_cum and "date" in df_all.columns:
        st.markdown("**Баланс нарастающим итогом**")
        df_cum = df_all.copy().sort_values("date")
        df_cum["signed"] = df_cum.apply(
            lambda r: r["amount"] if r["type"] == INCOME_VALUE
                      else (-r["amount"] if r["type"] == RETURN_TYPE else -r["amount"]),
            axis=1,
        )
        df_cum["cumulative"] = df_cum["signed"].cumsum()
        fig_line = px.line(df_cum, x="date", y="cumulative",
                           color_discrete_sequence=["#007bff"])
        fig_line.add_hline(y=0, line_dash="dash", line_color="gray", opacity=0.5)
        fig_line.update_layout(
            xaxis_title="", yaxis_title="Накопленный баланс, ₽",
            margin=dict(l=0, r=0, t=10, b=0), height=280,
        )
        fig_line.update_yaxes(tickformat=",.0f")
        st.plotly_chart(fig_line, use_container_width=True)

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
