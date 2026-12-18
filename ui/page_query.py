import calendar
from datetime import date, time, timedelta
import streamlit as st
import streamlit.components.v1 as components
try:
    from streamlit_sortables import sort_items
except ModuleNotFoundError:
    # Không chặn toàn bộ ứng dụng khi máy chủ chưa cài dependency mới.
    sort_items = None
from db import tables_repo, lookups_repo, history_repo, relations_repo
from core.sql_builder import build_sql
from core.lookup_helper import lookup_for_column, values_as_options


def _suggest(left_columns, right_columns):
    # USER_ID ↔ ID và ID ↔ USER_ID là hai gợi ý quan trọng nhất.
    for left in left_columns:
        for right in right_columns:
            if (left["column_name"], right["column_name"]) in (("USER_ID", "ID"), ("ID", "USER_ID")) or left["column_name"] == right["column_name"]:
                return left, right
    return left_columns[0], right_columns[0]


def _table_labels(client, tables):
    """Tạo nhãn dễ hiểu từ lookup TABLE_NAME; fallback về mô tả metadata."""
    lookups = lookups_repo.get_lookups(client)
    table_lookup = next((item for item in lookups if item.get("name", "").upper() == "TABLE_NAME"), None)
    lookup_descriptions = {}
    if table_lookup:
        lookup_descriptions = {str(row["id_value"]).upper(): row["display_value"]
                               for row in lookups_repo.get_values(client, table_lookup["id"])}
    return {
        table["id"]: f"{table['table_name']} — {lookup_descriptions.get(table['table_name'].upper()) or table.get('description') or 'Chưa có mô tả'}"
        for table in tables
    }, lookups


def _value_input(key, col, operator, lookups, client):
    if operator in ("IS NULL", "IS NOT NULL"): return None, None
    lookup = lookup_for_column(col["column_name"], lookups)
    if lookup and operator not in ("IN", "BETWEEN"):
        opts = values_as_options(lookups_repo.get_values(client, lookup["id"]))
        label = st.selectbox("Giá trị", list(opts), key=f"val_{key}") if opts else st.text_input("Giá trị", key=f"val_{key}")
        return opts.get(label, label), None
    dtype = col.get("data_type", "").upper()
    if operator == "BETWEEN":
        if dtype.startswith("DATE"):
            return str(st.date_input("Từ ngày", key=f"val_{key}")), str(st.date_input("Đến ngày", key=f"val2_{key}"))
        return st.text_input("Từ", key=f"val_{key}"), st.text_input("Đến", key=f"val2_{key}")
    if dtype.startswith("DATE"):
        return str(st.date_input("Ngày", key=f"val_{key}")), None
    if dtype.startswith(("NUMBER", "INTEGER", "DECIMAL", "FLOAT")) and operator != "IN":
        return st.number_input("Giá trị", key=f"val_{key}"), None
    hint = "Nhập các giá trị cách nhau bằng dấu phẩy" if operator == "IN" else "Giá trị"
    return st.text_input(hint, key=f"val_{key}"), None


def _time_condition(all_columns):
    date_columns = [x for x in all_columns if x[1].get("data_type", "").upper().startswith(("DATE", "TIMESTAMP"))]
    if not st.checkbox("Thêm điều kiện thời gian", key="use_time_filter"):
        return []
    if not date_columns:
        st.warning("Không có cột DATE/TIMESTAMP để lọc thời gian.")
        return []
    choice = st.selectbox("Cột thời gian", date_columns, format_func=lambda x: x[0], key="time_column")
    preset = st.selectbox("Khoảng thời gian", ["Hôm nay", "Hôm qua", "7 ngày gần nhất", "30 ngày gần nhất", "Tháng này", "Tháng trước", "Tùy chọn"], key="time_preset")
    if preset == "Tùy chọn":
        c1, c2 = st.columns(2)
        start_date = c1.date_input("Từ ngày", key="time_start")
        start_time = c2.time_input("Từ giờ", value=time(0, 0, 0), step=60, key="time_start_time")
        c3, c4 = st.columns(2)
        end_date = c3.date_input("Đến ngày", key="time_end")
        end_time = c4.time_input("Đến giờ", value=time(23, 59, 59), step=60, key="time_end_time")
        start_str = f"{start_date:%Y-%m-%d} {start_time.strftime('%H:%M:%S')}"
        end_str = f"{end_date:%Y-%m-%d} {end_time.strftime('%H:%M:%S')}"
    else:
        today = date.today()
        first_this_month = today.replace(day=1)
        last_prev_month = first_this_month - timedelta(days=1)
        last_day_this_month = calendar.monthrange(today.year, today.month)[1]
        ranges = {
            "Hôm nay": (today, today),
            "Hôm qua": (today - timedelta(days=1), today - timedelta(days=1)),
            "7 ngày gần nhất": (today - timedelta(days=6), today),
            "30 ngày gần nhất": (today - timedelta(days=29), today),
            "Tháng này": (first_this_month, today.replace(day=last_day_this_month)),
            "Tháng trước": (last_prev_month.replace(day=1), last_prev_month),
        }
        start_d, end_d = ranges[preset]
        start_str = f"{start_d:%Y-%m-%d} 00:00:00"
        end_str = f"{end_d:%Y-%m-%d} 23:59:59"
    dtype = choice[1].get("data_type")
    return [
        {"ref": choice[0], "op": ">=", "value": start_str, "value2": None, "data_type": dtype},
        {"ref": choice[0], "op": "<=", "value": end_str, "value2": None, "data_type": dtype},
    ]


def render(client):
    st.subheader("Query Builder")
    if st.button("↻ Refresh data"):
        st.cache_data.clear(); st.rerun()
    tables = tables_repo.get_tables(client)
    if not tables: st.info("Chưa có metadata. Admin hãy thêm bảng và cột."); return
    # Nhận lựa chọn từ tab Sơ đồ trước khi selectbox được tạo ở lần rerun này.
    erd_table_name = st.session_state.pop("query_table_from_erd", None)
    if erd_table_name:
        erd_table = next((table for table in tables if table["table_name"] == erd_table_name), None)
        if erd_table:
            st.session_state.main_table_selector = erd_table
            st.session_state.query_state = {"main": erd_table}
    table_labels, lookups = _table_labels(client, tables)
    state_saved = st.session_state.get("query_state", {})
    default_name = state_saved.get("main", {}).get("table_name")
    default_idx = next((i for i,t in enumerate(tables) if t["table_name"] == default_name), 0)
    left, right = st.columns(2)
    with left:
        main = st.selectbox("Bảng chính", tables, index=default_idx, key="main_table_selector",
                            format_func=lambda x: table_labels[x["id"]], help="Hiển thị tên Oracle kèm mô tả từ lookup TABLE_NAME.")
        description = table_labels[main["id"]].partition(" — ")[2]
        if description and description != "Chưa có mô tả":
            st.caption(f"ℹ️ {description}")
        main_cols = tables_repo.get_columns(client, main["id"])
        with st.expander("🔒 Hidden Info: Cột & Bảng liên kết SQL", expanded=False):
            st.markdown(f"**Bảng:** `{main['table_name']}`")
            c_names = [c["column_name"] for c in main_cols]
            st.text_area("Danh sách cột (tiện copy):", value=", ".join(c_names), height=60, key=f"q_hidden_cols_{main['id']}")
            try:
                rels = relations_repo.get_relations_for_table(client, main["table_name"])
                if rels:
                    st.markdown("**Bảng & Cột có thể JOIN trực tiếp:**")
                    for r in rels:
                        is_s = r["source_table"] == main["table_name"]
                        other = r["target_table"] if is_s else r["source_table"]
                        c_this = r.get("source_column") if is_s else r.get("target_column")
                        c_other = r.get("target_column") if is_s else r.get("source_column")
                        st.markdown(f"- **{other}**: `{main['table_name']}.{c_this} = {other}.{c_other}`")
            except Exception:
                pass
        st.caption("Chọn SELECT * hoặc các cột riêng lẻ.")
        select_all_main = st.checkbox("SELECT * (toàn bộ cột bảng chính)", key="select_all_main")
        distinct = st.checkbox("DISTINCT (loại dòng trùng)", key="select_distinct", disabled=select_all_main,
                               help="Chọn một cột để lấy giá trị không trùng. Với nhiều cột, DISTINCT áp dụng cho tổ hợp cột.")
        selected_names = st.multiselect("Các cột hiển thị", [c["column_name"] for c in main_cols], default=[c["column_name"] for c in main_cols], key=f"selected_columns_{main['id']}", disabled=select_all_main)
        ordered_names = selected_names
        if selected_names:
            # Popover giữ giao diện Query gọn; danh sách kéo-thả chỉ hiện khi cần đổi thứ tự.
            with st.popover("↕ Sắp xếp vị trí cột", use_container_width=True):
                if sort_items:
                    ordered_names = sort_items(selected_names, direction="vertical", key=f"column_order_{main['id']}")
                else:
                    st.info("Cài `pip install -r requirements.txt` để bật kéo-thả thứ tự cột.")
        selected = [next(c for c in main_cols if c["column_name"] == name) for name in ordered_names]
        link_count = st.number_input("Số bảng link (JOIN)", 0, 5, 0, step=1)
        links = []
        for i in range(int(link_count)):
            with st.expander(f"Link bảng {i + 1}", expanded=True):
                # Nguồn nối gồm bảng chính và MỌI bảng đã JOIN trước đó,
                # không ép JOIN mới phải nối từ t1 hoặc link liền kề.
                join_sources = [{"alias": "t1", "table": main, "columns": main_cols}]
                for previous_index, previous_link in enumerate(links, start=2):
                    join_sources.append({"alias": f"t{previous_index}", "table": previous_link["table"],
                                         "columns": tables_repo.get_columns(client, previous_link["table"]["id"])})
                source = st.selectbox(
                    "Nối từ bảng đã chọn",
                    join_sources,
                    format_func=lambda x: f"{x['alias']} · {table_labels[x['table']['id']]}",
                    key=f"join_source{i}",
                    help="Có thể chọn bảng chính hoặc bất kỳ bảng JOIN nào xuất hiện trước link này.",
                )
                choices = [t for t in tables if t["id"] != main["id"]]
                join_table = st.selectbox("Bảng cần link", choices, format_func=lambda x: table_labels[x["id"]], key=f"jt{i}")
                join_cols = tables_repo.get_columns(client, join_table["id"])
                join_type = st.selectbox("Loại JOIN", ["LEFT JOIN", "INNER JOIN", "RIGHT JOIN", "FULL OUTER JOIN", "CROSS JOIN"], key=f"jtype{i}")
                source_cols = source["columns"]
                suggest_l, suggest_r = _suggest(source_cols, join_cols)
                left_col = st.selectbox("Cột nối bảng đã chọn", source_cols, index=source_cols.index(suggest_l), format_func=lambda x:x["column_name"], key=f"jl{i}", disabled=join_type == "CROSS JOIN")
                right_col = st.selectbox("Cột nối bảng link", join_cols, index=join_cols.index(suggest_r), format_func=lambda x:x["column_name"], key=f"jr{i}", disabled=join_type == "CROSS JOIN")
                names = st.multiselect("Cột lấy thêm", [c["column_name"] for c in join_cols], key=f"jc{i}")
                links.append({"table": join_table, "join_type": join_type, "left_alias": source["alias"], "left": left_col, "right": right_col, "selected": [c for c in join_cols if c["column_name"] in names]})
    with right:
        all_columns = [(f"t1.{c['column_name']}", c) for c in main_cols]
        for idx, link in enumerate(links, 2): all_columns += [(f"t{idx}.{c['column_name']}", c) for c in tables_repo.get_columns(client, link["table"]["id"])]
        condition_count = st.number_input("Số điều kiện WHERE", 0, 10, 0, step=1)
        conditions = []
        ops = ["=", "!=", ">", "<", ">=", "<=", "LIKE", "IN", "BETWEEN", "IS NULL", "IS NOT NULL"]
        for i in range(int(condition_count)):
            with st.expander(f"Điều kiện {i+1}", expanded=True):
                choice = st.selectbox("Cột", all_columns, format_func=lambda x:x[0], key=f"condcol{i}")
                op = st.selectbox("Toán tử", ops, key=f"op{i}")
                value, value2 = _value_input(i, choice[1], op, lookups, client)
                conditions.append({"ref": choice[0], "op": op, "value": value, "value2": value2, "data_type": choice[1].get("data_type")})
        time_conditions = _time_condition(all_columns)
        if time_conditions:
            conditions.extend(time_conditions)
        group_choices = st.multiselect("GROUP BY", all_columns, format_func=lambda x: x[0], key="group_by_columns")
        having_count = st.number_input("Số điều kiện HAVING", 0, 10, 0, step=1)
        having_conditions = []
        having_columns = all_columns + [("COUNT(*)", {"column_name": "COUNT(*)", "data_type": "NUMBER"})]
        for i in range(int(having_count)):
            with st.expander(f"Điều kiện HAVING {i+1}", expanded=True):
                choice = st.selectbox("Cột / COUNT(*)", having_columns, format_func=lambda x: x[0], key=f"havingcol{i}")
                op = st.selectbox("Toán tử", ops, key=f"havingop{i}")
                value, value2 = _value_input(f"having_{i}", choice[1], op, lookups, client)
                having_conditions.append({"ref": choice[0], "op": op, "value": value, "value2": value2, "data_type": choice[1].get("data_type")})
        limit = st.selectbox("Số lượng", [10, 50, 100, 500, 1000, "Tất cả"], index=5)
        order_choice = st.selectbox("Sắp xếp", ["Không sắp xếp"] + [x[0] for x in all_columns])
        direction = st.selectbox("Chiều sắp xếp", ["ASC", "DESC"])
    state = {"main": main, "selected": selected, "select_all_main": select_all_main, "distinct": distinct, "links": links, "conditions": conditions,
             "group_by": [item[0] for item in group_choices], "having": having_conditions, "limit": limit,
             "order": None if order_choice == "Không sắp xếp" else {"ref": order_choice, "direction": direction}}
    try: generated_sql = build_sql(state)
    except Exception as exc: generated_sql = f"-- Lỗi sinh SQL: {exc}"
    st.divider(); st.subheader("SQL Oracle")
    sql = st.text_area("SQL Oracle (có thể sửa trước khi copy/lưu)", value=generated_sql,
                       height=260, key=f"query_editable_sql_{hash(generated_sql)}")
    a, b = st.columns(2)
    if a.button("📋 Copy SQL", type="primary"):
        # Clipboard thuộc browser để hoạt động cả trên Streamlit Cloud.
        components.html(f"<script>navigator.clipboard.writeText({sql!r});</script>", height=0)
        st.toast("Đã copy vào clipboard")
    name = b.text_input("Tên query để lưu", placeholder="Ví dụ: Đơn hàng Active")
    note = b.text_area("Ghi chú", placeholder="Mục đích sử dụng, điều kiện cần lưu ý...", key="query_history_note", height=80)
    if b.button("💾 Lưu query"):
        if not name: st.warning("Nhập tên query trước khi lưu.")
        else:
            try:
                user_id = getattr(st.session_state.get("user"), "id", None)
                missing_columns = history_repo.save_history(client, name, state, sql, user_id, note=note)
                st.success("Đã lưu vào lịch sử dùng chung.")
                if missing_columns:
                    st.warning("Database chưa có cột " + ", ".join(sorted(missing_columns)) + ". Admin hãy chạy file SQL migration để hoàn tất nâng cấp.")
            except Exception as exc:
                st.error(f"Không thể lưu lịch sử: {exc}")
