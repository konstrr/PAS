"""
Шаг 8: Интерактивные дашборды (Streamlit) с прогнозом.
"""
import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from sqlalchemy import create_engine
import sys
import os

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from src.config import DB_URL

st.set_page_config(page_title="Мониторинг воздуха РФ", layout="wide")

@st.cache_resource
def get_engine():
    return create_engine(DB_URL)

@st.cache_data(ttl=60)
def load_mart():
    engine = get_engine()
    return pd.read_sql("SELECT * FROM mart_city_daily ORDER BY date DESC", engine)

@st.cache_data(ttl=60)
def load_forecast():
    engine = get_engine()
    # Берем только прогнозы на будущее (is_future = TRUE)
    return pd.read_sql("SELECT * FROM mart_forecast WHERE is_future = TRUE ORDER BY forecast_date, city", engine)

@st.cache_data(ttl=60)
def load_dq():
    engine = get_engine()
    return pd.read_sql("SELECT * FROM dq_results ORDER BY run_at DESC", engine)

@st.cache_data(ttl=60)
def load_etl_log():
    engine = get_engine()
    return pd.read_sql("SELECT * FROM etl_log ORDER BY load_time DESC LIMIT 20", engine)


def main():
    st.sidebar.title("Навигация")
    page = st.sidebar.radio("Выберите дашборд:", ["📊 Предметный (Аналитика)", "⚙️ Операционный (Качество данных)"])
    
    if page == "📊 Предметный (Аналитика)":
        render_subject_dashboard()
    else:
        render_operational_dashboard()


def render_subject_dashboard():
    st.title("🌍 Мониторинг загрязнения воздуха")
    st.markdown("""
    Этот дашборд показывает уровень **мелкодисперсной пыли (PM2.5)** в городах России.
    
    > **Что такое PM2.5?** Это микроскопические частицы пыли (в 30 раз тоньше волоса), которые проникают глубоко в лёгкие и опасны для здоровья. 
    > Чем выше цифра, тем хуже дышать. **Безопасный уровень:** до 25 мкг/м³. **Норматив (ПДК):** 35 мкг/м³.
    """)

    df = load_mart()
    fc_df = load_forecast()
    
    if df.empty:
        st.warning("Нет данных в витрине. Запустите ETL-пайплайн.")
        return

    # --- Фильтры ---
    st.sidebar.header("Фильтры")
    cities = st.sidebar.multiselect("Выберите города:", options=df['city'].unique(), default=df['city'].unique())
    
    if not cities:
        st.warning("Выберите хотя бы один город.")
        return
        
    filtered_df = df[df['city'].isin(cities)]

    # --- KPI с цветовой индикацией ---
    avg_pm = filtered_df['avg_pm2_5'].mean()
    
    st.markdown("### Средний уровень по выбранным городам")
    if avg_pm < 10:
        st.success(f"🟢 **{avg_pm:.1f} мкг/м³** — Условно чисто")
    elif avg_pm < 25:
        st.info(f"🟡 **{avg_pm:.1f} мкг/м³** — Умеренно (в пределах нормы)")
    elif avg_pm < 35:
        st.warning(f"🟠 **{avg_pm:.1f} мкг/м³** — Приближается к опасному уровню (ПДК)")
    else:
        st.error(f"🔴 **{avg_pm:.1f} мкг/м³** — Превышение норматива, опасно для дыхания!")

    col1, col2 = st.columns(2)
    max_pm_city = filtered_df.loc[filtered_df['avg_pm2_5'].idxmax()]['city']
    max_pm_val = filtered_df['avg_pm2_5'].max()
    col1.metric("Самый загрязнённый город", max_pm_city, f"{max_pm_val:.1f} мкг/м³")
    col2.metric("Всего городов в анализе", len(cities))

    st.divider()

    # --- Блок ПРОГНОЗА ---
    if not fc_df.empty:
        st.subheader("🔮 Прогноз на завтра (ML-модель)")
        st.markdown("Прогноз на основе GradientBoosting. *Внимание: на текущем объеме данных модель может ошибаться, но пайплайн валидации настроен корректно.*")
        
        # Фильтруем прогноз только по выбранным городам и сортируем по уровню загрязнения
        fc_filtered = fc_df[fc_df['city'].isin(cities)].sort_values('y_pred', ascending=False)
        
        # Форматируем таблицу для вывода
        fc_display = fc_filtered[['city', 'y_pred']].rename(columns={'city': 'Город', 'y_pred': 'Прогноз PM2.5 (мкг/м³)'})
        fc_display['Прогноз PM2.5 (мкг/м³)'] = fc_display['Прогноз PM2.5 (мкг/м³)'].round(1)
        
        st.dataframe(fc_display, use_container_width=True, hide_index=True)
        
        # Добавляем график прогноза
        fig_fc = px.bar(
            fc_filtered, x='city', y='y_pred', 
            labels={'y_pred': 'Прогноз PM2.5 (мкг/м³)', 'city': 'Город'},
            title="Ожидаемый уровень PM2.5 на завтра",
            color='y_pred', color_continuous_scale='Reds'
        )
        st.plotly_chart(fig_fc, use_container_width=True)
        
        st.divider()

    # --- График 1: Динамика по городам ---
    st.subheader("📈 Как меняется загрязнение по дням")
    fig_line = px.line(
        filtered_df, x='date', y='avg_pm2_5', color='city', markers=True,
        labels={'avg_pm2_5': 'Средний PM2.5 (мкг/м³)', 'date': 'Дата', 'city': 'Город'}
    )
    st.plotly_chart(fig_line, use_container_width=True)

    # --- График 2: Влияние промышленности ---
    st.subheader("🏭 Влияют ли заводы на воздух?")
    st.markdown("Каждая точка — это город. По горизонтали — суммарная мощность заводов, по вертикали — средний уровень пыли.")
    
    city_stats = filtered_df.groupby('city').agg({
        'total_capacity_tons': 'first',
        'avg_pm2_5': 'mean'
    }).reset_index()
    
    fig_scatter = px.scatter(
        city_stats, x='total_capacity_tons', y='avg_pm2_5', 
        text='city', size='total_capacity_tons', color='avg_pm2_5',
        labels={'total_capacity_tons': 'Суммарная мощность (т/год)', 'avg_pm2_5': 'Средний PM2.5 (мкг/м³)'},
        color_continuous_scale='Reds'
    )
    fig_scatter.update_traces(textposition='top center')
    st.plotly_chart(fig_scatter, use_container_width=True)

    # --- График 3: Тепловая карта ---
    st.subheader("🗺️ Тепловая карта загрязнения")
    st.markdown("Чем темнее и краснее цвет, тем грязнее воздух в этот день.")
    
    # Приводим колонку date к типу datetime для корректного сравнения
    temp_df = filtered_df.copy()
    temp_df['date'] = pd.to_datetime(temp_df['date'])
    
    # Берем последние 30 дней
    max_date = temp_df['date'].max()
    last_30_days = temp_df[temp_df['date'] >= (max_date - pd.Timedelta(days=30))]
    
    # Для pivot нужны строки (города) и колонки (даты)
    pivot_df = last_30_days.pivot(index='city', columns='date', values='avg_pm2_5')
    
    fig_heatmap = px.imshow(
        pivot_df, labels=dict(x="Дата", y="Город", color="PM2.5 (мкг/м³)"),
        color_continuous_scale='YlOrRd', aspect="auto"
    )
    st.plotly_chart(fig_heatmap, use_container_width=True)


def render_operational_dashboard():
    # ... (Код операционного дашборда оставляем без изменений)
    st.title("⚙️ Операционный дашборд")
    st.markdown("Мониторинг пайплайна и качества данных.")

    st.subheader("Результаты проверок качества данных (DQ)")
    dq_df = load_dq()
    if not dq_df.empty:
        latest_dq = dq_df.drop_duplicates(subset=['check_name'], keep='first')
        passed_count = latest_dq['passed'].sum()
        total_checks = len(latest_dq)
        
        if passed_count == total_checks:
            st.success(f"✅ Все проверки пройдены ({passed_count}/{total_checks})")
        else:
            st.warning(f"⚠️ Пройдено {passed_count} из {total_checks} проверок")
            
        for _, row in latest_dq.iterrows():
            if row['passed']:
                st.success(f"✅ {row['check_name']} ({row['table_name']}) — 0 ошибок из {row['total_count']}")
            else:
                st.error(f"❌ {row['check_name']} ({row['table_name']}) — {row['failed_count']} ошибок из {row['total_count']}")
    else:
        st.info("Проверки DQ еще не запускались.")

    st.divider()

    st.subheader("Журнал загрузок (ETL Log)")
    log_df = load_etl_log()
    if not log_df.empty:
        st.dataframe(log_df[['load_time', 'source_name', 'records_count', 'status']], use_container_width=True, hide_index=True)
    else:
        st.info("Логи ETL отсутствуют.")

if __name__ == "__main__":
    main()