-- Chạy script này trong Supabase SQL Editor để tạo bảng lưu lịch sử AI Chat Box:
create table if not exists public.ai_chat_history (
  id bigserial primary key,
  title text not null,
  messages_json jsonb not null default '[]'::jsonb,
  created_by uuid,
  created_at timestamptz default now(),
  updated_at timestamptz default now()
);

alter table public.ai_chat_history disable row level security;
notify pgrst, 'reload schema';
