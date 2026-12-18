"""Giao diện Trợ lý AI Database cố định ở Sidebar kèm lưu & xóa lịch sử trò chuyện."""
import streamlit as st
from core.ai_service import build_schema_context, get_ai_config, stream_ai_chat
from db import ai_chat_repo

DEFAULT_GREETING = {
    "role": "assistant",
    "content": "Xin chào! Tôi là trợ lý AI chuyên về Database Oracle và Supabase. Bạn có thể hỏi tôi về cấu trúc bảng, gợi ý JOIN, viết câu lệnh SELECT / INSERT / UPDATE hoặc sinh SQL để tạo bảng mới!",
}


def render(client):
    """Hiển thị khung chat AI và lịch sử cuộc trò chuyện ở Sidebar."""
    chats, storage_mode = ai_chat_repo.list_chats(client)

    # Khởi tạo trạng thái hội thoại: nếu mới mở phiên và đã có lịch sử thì nạp phiên gần nhất
    if "ai_messages" not in st.session_state:
        if chats:
            st.session_state.ai_chat_id = chats[0]["id"]
            st.session_state.ai_messages = list(chats[0].get("messages") or [DEFAULT_GREETING])
        else:
            st.session_state.ai_chat_id = None
            st.session_state.ai_messages = [dict(DEFAULT_GREETING)]

    config = get_ai_config()
    has_key = bool(config.get("api_key"))

    # Header: Tiêu đề + Tạo chat mới + Xóa chat hiện tại
    col_title, col_new, col_del = st.columns([4, 1, 1])
    with col_title:
        st.markdown("#### 🤖 Trợ lý AI")
    with col_new:
        if st.button("➕", help="Bắt đầu cuộc trò chuyện mới", key="ai_btn_new_chat"):
            st.session_state.ai_chat_id = None
            st.session_state.ai_messages = [dict(DEFAULT_GREETING)]
            st.session_state.pop("ai_confirm_clear_all", None)
            st.rerun()
    with col_del:
        can_delete_curr = bool(st.session_state.get("ai_chat_id")) or len(st.session_state.get("ai_messages", [])) > 1
        if st.button("🗑️", help="Xóa cuộc trò chuyện hiện tại", key="ai_btn_delete_current", disabled=not can_delete_curr):
            curr_id = st.session_state.get("ai_chat_id")
            if curr_id is not None:
                ai_chat_repo.delete_chat(client, curr_id)
            st.session_state.ai_chat_id = None
            st.session_state.ai_messages = [dict(DEFAULT_GREETING)]
            st.session_state.pop("ai_confirm_clear_all", None)
            st.rerun()

    # Khu vực Lịch sử cuộc trò chuyện (xem lại / chuyển / xóa từng mục hoặc xóa hết)
    with st.expander(f"🕘 Lịch sử trò chuyện ({len(chats)})", expanded=False):
        if storage_mode == "local":
            st.caption("ℹ️ Đang lưu tạm cục bộ. Chạy `sql/ai_chat_history.sql` trên Supabase để đồng bộ lâu dài.")
        if not chats:
            st.caption("Chưa có cuộc trò chuyện nào được lưu.")
        else:
            for chat in chats:
                cid = chat["id"]
                title = chat.get("title") or "Cuộc trò chuyện"
                updated = str(chat.get("updated_at") or chat.get("created_at") or "")[:16].replace("T", " ")
                is_active = cid == st.session_state.get("ai_chat_id")
                c_open, c_remove = st.columns([5, 1])
                with c_open:
                    label = f"{'📌 ' if is_active else '💬 '}{title}"
                    if st.button(
                        label,
                        key=f"ai_load_chat_{cid}",
                        use_container_width=True,
                        type="primary" if is_active else "secondary",
                        help=f"Cập nhật: {updated}" if updated else None,
                    ):
                        st.session_state.ai_chat_id = cid
                        st.session_state.ai_messages = list(chat.get("messages") or [DEFAULT_GREETING])
                        st.session_state.pop("ai_confirm_clear_all", None)
                        st.rerun()
                with c_remove:
                    if st.button("🗑️", key=f"ai_del_chat_{cid}", help="Xóa cuộc trò chuyện này"):
                        ai_chat_repo.delete_chat(client, cid)
                        if is_active:
                            st.session_state.ai_chat_id = None
                            st.session_state.ai_messages = [dict(DEFAULT_GREETING)]
                        st.rerun()

            st.divider()
            if not st.session_state.get("ai_confirm_clear_all"):
                if st.button("🧹 Xóa tất cả lịch sử", key="ai_btn_clear_all", use_container_width=True):
                    st.session_state.ai_confirm_clear_all = True
                    st.rerun()
            else:
                st.warning("Xác nhận xóa toàn bộ lịch sử trò chuyện?")
                ca1, ca2 = st.columns(2)
                if ca1.button("✅ Xóa hết", key="ai_btn_clear_all_yes", type="primary", use_container_width=True):
                    ai_chat_repo.delete_all_chats(client)
                    st.session_state.ai_chat_id = None
                    st.session_state.ai_messages = [dict(DEFAULT_GREETING)]
                    st.session_state.pop("ai_confirm_clear_all", None)
                    st.rerun()
                if ca2.button("Hủy", key="ai_btn_clear_all_no", use_container_width=True):
                    st.session_state.pop("ai_confirm_clear_all", None)
                    st.rerun()

    # Gợi ý nhanh các câu hỏi thường dùng
    with st.expander("💡 Gợi ý câu hỏi nhanh", expanded=False):
        q1 = st.button("📊 Tóm tắt các nhóm bảng", use_container_width=True, key="q_btn_groups")
        q2 = st.button("🔗 Các bảng liên kết G_WO_BASE", use_container_width=True, key="q_btn_wo_rels")
        q3 = st.button("✍️ Viết query đơn hàng", use_container_width=True, key="q_btn_order_query")
        q4 = st.button("➕ Tạo SQL thêm bảng mới VENDOR_PARTS", use_container_width=True, key="q_btn_new_table")

    prompt_to_send = None
    if q1:
        prompt_to_send = "Liệt kê tóm tắt các nhóm bảng hiện có trong database và chức năng của từng nhóm."
    elif q2:
        prompt_to_send = "Bảng G_WO_BASE có những bảng nào liên quan và nối qua các cột nào? Viết câu lệnh JOIN mẫu."
    elif q3:
        prompt_to_send = "Viết câu lệnh SQL Oracle lấy danh sách 50 đơn hàng mới nhất kèm thông tin WO và người tạo."
    elif q4:
        prompt_to_send = "Tạo giúp tôi câu lệnh SQL INSERT vào tables_meta và columns_meta để thêm bảng mới VENDOR_PARTS gồm các cột: PART_NO (PK), VENDOR_NAME, PRICE (NUMBER), STATUS, NOTE."

    # Hiển thị lịch sử tin nhắn của cuộc trò chuyện hiện tại
    chat_container = st.container(height=380)
    with chat_container:
        for msg in st.session_state.ai_messages:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

    # Ô nhập tin nhắn
    user_input = st.chat_input("Hỏi AI về DB, viết SQL, tạo bảng...", key="sidebar_chat_input")
    if user_input:
        prompt_to_send = user_input

    if prompt_to_send:
        # 1. Thêm tin nhắn của user vào lịch sử
        st.session_state.ai_messages.append({"role": "user", "content": prompt_to_send})

        # 2. Hiển thị tin nhắn user ngay trong container
        with chat_container:
            with st.chat_message("user"):
                st.markdown(prompt_to_send)

            # 3. Stream câu trả lời của AI
            with st.chat_message("assistant"):
                if not has_key:
                    error_msg = "⚠️ Chưa cấu hình `AI_API_KEY` trong file `secrets.toml`. Vui lòng cấu hình API Key trong secrets để bắt đầu trò chuyện."
                    st.warning(error_msg)
                    st.session_state.ai_messages.append({"role": "assistant", "content": error_msg})
                else:
                    schema_context = build_schema_context(client)
                    response_stream = stream_ai_chat(
                        st.session_state.ai_messages,
                        config,
                        schema_context,
                    )
                    full_response = st.write_stream(response_stream)
                    st.session_state.ai_messages.append({"role": "assistant", "content": full_response})

        # 4. Tự động lưu cuộc trò chuyện vào Supabase / bộ nhớ lưu trữ
        user_id = getattr(st.session_state.get("user"), "id", None)
        title = ai_chat_repo.make_title(st.session_state.ai_messages)
        saved_id, _ = ai_chat_repo.save_chat(
            client,
            st.session_state.get("ai_chat_id"),
            title,
            st.session_state.ai_messages,
            user_id=user_id,
        )
        st.session_state.ai_chat_id = saved_id
        st.rerun()
