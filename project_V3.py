import streamlit as st
import pandas as pd
import json
from datetime import datetime, date
from supabase import create_client, Client

# --- 系統基本設定 ---
st.set_page_config(page_title="外籍同仁派工與支援調度系統", page_icon="👷", layout="wide")

# 從 Streamlit Secrets 讀取敏感設定
HR_PASSWORD = st.secrets.get("HR_PASSWORD", "hr1234")

@st.cache_resource
def init_supabase() -> Client:
    url = st.secrets["SUPABASE_URL"]
    key = st.secrets["SUPABASE_KEY"]
    return create_client(url, key)

supabase = init_supabase()

# 30 分鐘時段設定 (08:00 ~ 22:00，每格代表該時間起算 30 分鐘，21:30 即為 21:30-22:00)
TIME_SLOTS = [
    "08:00", "08:30", "09:00", "09:30", "10:00", "10:30",
    "11:00", "11:30", "12:00", "12:30", "13:00", "13:30",
    "14:00", "14:30", "15:00", "15:30", "16:00", "16:30",
    "17:00", "17:30", "18:00", "18:30", "19:00", "19:30",
    "20:00", "20:30", "21:00", "21:30"
]

# ☕ 休息時間設定 (12:30 - 13:30 不可 Booking)
BREAK_SLOTS = ["12:30", "13:00"]

# 輔助函式：將連續的 30 分鐘時段合併顯示為起訖時間
def format_slot_range(slots):
    if not slots:
        return ""
    valid_slots = [s for s in slots if s in TIME_SLOTS]
    if not valid_slots:
        return ""
    sorted_s = sorted(valid_slots, key=lambda x: TIME_SLOTS.index(x))
    ranges = []
    start_idx = TIME_SLOTS.index(sorted_s[0])
    prev_idx = start_idx

    for s in sorted_s[1:]:
        curr_idx = TIME_SLOTS.index(s)
        if curr_idx == prev_idx + 1:
            prev_idx = curr_idx
        else:
            ranges.append((start_idx, prev_idx))
            start_idx = curr_idx
            prev_idx = curr_idx
    ranges.append((start_idx, prev_idx))

    formatted = []
    for s_i, e_i in ranges:
        start_str = TIME_SLOTS[s_i]
        end_h, end_m = map(int, TIME_SLOTS[e_i].split(":"))
        end_m += 30
        if end_m == 60:
            end_h += 1
            end_m = 0
        end_str = f"{end_h:02d}:{end_m:02d}"
        formatted.append(f"{start_str}-{end_str}")
    return ", ".join(formatted)

# --- Supabase 資料庫讀寫函式 ---
def get_workers():
    res = supabase.table("workers").select("name").order("id").execute()
    return [row["name"] for row in res.data]

def get_tasks_by_date(date_str):
    res = supabase.table("tasks").select("*").eq("date", date_str).execute()
    return res.data

def get_all_data_for_backup():
    w_res = supabase.table("workers").select("name").order("id").execute()
    t_res = supabase.table("tasks").select("id, date, worker, slots, type, dept, location").execute()
    return {
        "workers": [r["name"] for r in w_res.data],
        "tasks": t_res.data
    }

# 初始化登入狀態
if "is_hr" not in st.session_state:
    st.session_state.is_hr = False

# 讀取目前人員名單
workers_list = get_workers()

# --- 側邊欄：人資權限驗證與系統設定 ---
with st.sidebar:
    st.header("🔐 權限切換")
    if not st.session_state.is_hr:
        st.info("目前為「一般檢視模式」（僅供查詢班表）")
        pwd_input = st.text_input("人資管理密碼", type="password", placeholder="請輸入管理密碼")
        if st.button("登入人資排班模式", use_container_width=True):
            if pwd_input == HR_PASSWORD:
                st.session_state.is_hr = True
                st.rerun()
            else:
                st.error("密碼錯誤，請重新確認。")
    else:
        st.success("✅ 已登入：人資管理模式")
        if st.button("🚪 登出管理模式", use_container_width=True):
            st.session_state.is_hr = False
            st.rerun()

        st.divider()
        st.header("⚙️ 人員名單管理")
        new_worker = st.text_input("新增外籍同仁姓名", placeholder="例如：瑪麗")
        if st.button("➕ 加入名單", use_container_width=True):
            if new_worker and new_worker not in workers_list:
                supabase.table("workers").insert({"name": new_worker}).execute()
                st.success(f"已新增：{new_worker}")
                st.rerun()
            elif new_worker in workers_list:
                st.warning("該同仁已在名單中")

        if workers_list:
            remove_worker = st.selectbox("移除離職或調動人員", ["(請選擇)"] + workers_list)
            if remove_worker != "(請選擇)" and st.button("🗑️ 確認移除", use_container_width=True):
                supabase.table("workers").delete().eq("name", remove_worker).execute()
                st.rerun()

        st.divider()
        st.subheader("💾 資料庫 JSON 備份與還原")
        if st.button("產生最新 JSON 備份檔", use_container_width=True):
            backup_data = get_all_data_for_backup()
            json_str = json.dumps(backup_data, ensure_ascii=False, indent=4)
            st.download_button(
                label="📥 點此下載 JSON 備份",
                data=json_str,
                file_name=f"supabase_backup_{date.today()}.json",
                mime="application/json",
                use_container_width=True
            )

        uploaded_file = st.file_uploader("📤 匯入舊版 JSON 至資料庫", type=["json"])
        if uploaded_file is not None:
            try:
                imported_data = json.load(uploaded_file)
                if "workers" in imported_data and "tasks" in imported_data:
                    for w in imported_data["workers"]:
                        if w not in workers_list:
                            supabase.table("workers").insert({"name": w}).execute()
                    if imported_data["tasks"]:
                        supabase.table("tasks").upsert(imported_data["tasks"]).execute()
                    st.success("資料已成功同步至雲端資料庫！")
                    st.rerun()
                else:
                    st.error("JSON 格式不符。")
            except Exception as e:
                st.error(f"匯入失敗：{e}")

# --- 主畫面標題與日期選擇 ---
st.title("👷 外籍同仁每日派工與支援調度看板")

col_date, col_stat1, col_stat2 = st.columns([2, 1, 1])
with col_date:
    selected_date = st.date_input("📅 選擇檢視 / 派工日期", value=date.today())
date_str = selected_date.strftime("%Y-%m-%d")

# 從資料庫撈取當日任務
today_tasks = get_tasks_by_date(date_str)
busy_slots = sum(len(t.get("slots", [])) for t in today_tasks)

col_stat1.metric("總人力人數", f"{len(workers_list)} 人")
col_stat2.metric("已排定時數", f"{busy_slots * 0.5:g} 小時")

st.divider()

# ==============================================================================
# 第一區（全員可見）：每日人力調度狀態總覽表
# ==============================================================================
st.subheader(f"📊 {date_str} 人力狀態與空檔一覽表（08:00 - 22:00，12:30 - 13:30 休息）")
st.caption("💡 綠色「可支援」代表該時段尚未安排工作，灰色「休息時間」不開放排班（表格可左右滑動檢視全天時段）。")

matrix_data = []
for worker in workers_list:
    row = {"外籍同仁": worker}
    worker_tasks = [t for t in today_tasks if t["worker"] == worker]

    for slot in TIME_SLOTS:
        if slot in BREAK_SLOTS:
            row[slot] = "☕ 休息時間"
        else:
            matched = [t for t in worker_tasks if slot in t.get("slots", [])]
            if matched:
                task = matched[0]
                icon = "🧹" if task["type"] == "環境打掃" else "🤝"
                row[slot] = f"{icon} {task['type']} ({task['location']})"
            else:
                row[slot] = "🟢 可支援"
    matrix_data.append(row)

df_board = pd.DataFrame(matrix_data)

def highlight_cells(val):
    if "🟢 可支援" in str(val):
        return "background-color: #d4edda; color: #155724; font-weight: bold;"
    elif "☕ 休息時間" in str(val):
        return "background-color: #e9ecef; color: #6c757d;"
    elif "環境打掃" in str(val):
        return "background-color: #fff3cd; color: #856404;"
    elif "部門支援" in str(val):
        return "background-color: #cce5ff; color: #004085;"
    return ""

if not df_board.empty:
    st.dataframe(
        df_board.style.map(highlight_cells, subset=TIME_SLOTS),
        use_container_width=True,
        hide_index=True
    )
else:
    st.info("目前尚未建立外籍同仁名單。")

st.divider()

# ==============================================================================
# 第二區：依權限顯示（人資顯示「排班操作＋明細管理」，一般人員僅顯示「當日任務明細」）
# ==============================================================================
sorted_tasks = sorted(
    today_tasks,
    key=lambda x: (TIME_SLOTS.index(x["slots"][0]) if x.get("slots") and x["slots"][0] in TIME_SLOTS else 999, x["worker"])
)

if st.session_state.is_hr:
    col_form, col_list = st.columns([1.2, 1.0])

    with col_form:
        st.subheader("📝 新增工作指派 / 支援登記（人資專用）")

        if not workers_list:
            st.warning("請先於左側新增同仁名單。")
        else:
            f_worker = st.selectbox("1️⃣ 選擇指派對象", workers_list)

            occupied_slots = set()
            for t in today_tasks:
                if t["worker"] == f_worker:
                    occupied_slots.update(t.get("slots", []))

            st.markdown(f"**2️⃣ 點選 {f_worker} 的工作時段**（反灰代表已有工作或休息時間，無法點選）：")

            selected_slots = []
            morning_slots = TIME_SLOTS[:9]     # 08:00 - 12:00 (代表 08:00-12:30)
            afternoon_slots = TIME_SLOTS[9:19] # 12:30 - 17:00 (代表 12:30-17:30，含 12:30-13:30 休息)
            evening_slots = TIME_SLOTS[19:]    # 17:30 - 21:30 (代表 17:30-22:00)

            st.caption("☀️ 上午時段 (08:00 - 12:30)")
            cols_am = st.columns(5)
            for i, slot in enumerate(morning_slots):
                is_disabled = (slot in occupied_slots) or (slot in BREAK_SLOTS)
                if cols_am[i % 5].checkbox(slot, key=f"cb_{f_worker}_{date_str}_{slot}", disabled=is_disabled):
                    selected_slots.append(slot)

            st.caption("🌤️ 下午時段 (12:30 - 17:30，12:30-13:30 休息不可選)")
            cols_pm = st.columns(5)
            for i, slot in enumerate(afternoon_slots):
                is_break = slot in BREAK_SLOTS
                is_disabled = (slot in occupied_slots) or is_break
                label = f"{slot}(休)" if is_break else slot
                if cols_pm[i % 5].checkbox(label, key=f"cb_{f_worker}_{date_str}_{slot}", disabled=is_disabled):
                    selected_slots.append(slot)

            st.caption("🌙 晚間 / 加班時段 (17:30 - 22:00)")
            cols_ev = st.columns(5)
            for i, slot in enumerate(evening_slots):
                is_disabled = (slot in occupied_slots) or (slot in BREAK_SLOTS)
                if cols_ev[i % 5].checkbox(slot, key=f"cb_{f_worker}_{date_str}_{slot}", disabled=is_disabled):
                    selected_slots.append(slot)

            if selected_slots:
                st.info(f"⏱️ 目前勾選時段：**{format_slot_range(selected_slots)}** (共 {len(selected_slots)*0.5:g} 小時)")

            with st.form("assign_details_form", clear_on_submit=True):
                f_type = st.radio("3️⃣ 任務類型", ["環境打掃", "部門支援"], horizontal=True)
                f_dept = st.text_input("需求單位 / 申請人", placeholder="例如：製造一課 / 王領班")
                f_location = st.text_input("作業地點與內容說明", placeholder="例如：B棟走廊清潔、包裝區支援")

                submitted = st.form_submit_button("✅ 確認排入班表", use_container_width=True)
                if submitted:
                    if not selected_slots:
                        st.error("請至少勾選一個工作時段！")
                    elif any(s in BREAK_SLOTS for s in selected_slots):
                        st.error("12:30 - 13:30 為休息時間，不可排班！")
                    elif not f_location:
                        st.error("請填寫作業地點或內容說明！")
                    else:
                        latest_tasks = get_tasks_by_date(date_str)
                        latest_occupied = set()
                        for t in latest_tasks:
                            if t["worker"] == f_worker:
                                latest_occupied.update(t.get("slots", []))

                        if any(s in latest_occupied for s in selected_slots):
                            st.error("部分勾選時段剛剛已被其他管理員排定，請重新整理確認。")
                        else:
                            new_task = {
                                "id": datetime.now().strftime("%Y%m%d%H%M%S%f"),
                                "date": date_str,
                                "worker": f_worker,
                                "slots": sorted(selected_slots, key=lambda x: TIME_SLOTS.index(x)),
                                "type": f_type,
                                "dept": f_dept if f_dept else "廠務管理",
                                "location": f_location
                            }
                            supabase.table("tasks").insert(new_task).execute()
                            st.success("派工已成功寫入雲端資料庫！")
                            st.rerun()

    with col_list:
        st.subheader("📋 當日已排定任務明細（可取消/釋放時段）")
        if not sorted_tasks:
            st.info(f"{date_str} 目前尚無任何派工紀錄。")
        else:
            for t in sorted_tasks:
                time_range_text = format_slot_range(t.get("slots", []))
                with st.container(border=True):
                    c1, c2 = st.columns([4, 1])
                    with c1:
                        badge = "🧹 環境打掃" if t["type"] == "環境打掃" else "🤝 部門支援"
                        st.markdown(f"**{time_range_text} ｜ {t['worker']}**（{badge}）")
                        st.write(f"單位：{t['dept']} ｜ 內容：{t['location']}")
                    with c2:
                        if st.button("取消任務", key=f"del_{t['id']}", use_container_width=True):
                            supabase.table("tasks").delete().eq("id", t["id"]).execute()
                            st.rerun()

else:
    st.subheader("📋 當日已排定任務明細")
    if not sorted_tasks:
        st.info(f"{date_str} 目前尚無任何派工紀錄，全員皆可支援。")
    else:
        for t in sorted_tasks:
            time_range_text = format_slot_range(t.get("slots", []))
            with st.container(border=True):
                badge = "🧹 環境打掃" if t["type"] == "環境打掃" else "🤝 部門支援"
                st.markdown(f"**{time_range_text} ｜ {t['worker']}**（{badge}）")
                st.write(f"單位：{t['dept']} ｜ 內容：{t['location']}")
