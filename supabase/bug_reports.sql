-- Private bug inbox. Apply in the project's SQL editor before enabling direct reports.
create table if not exists public.bug_reports (
  id uuid primary key default gen_random_uuid(),
  created_at timestamptz not null default now(),
  category text not null check (category in ('statistics','club_position','index_value','hidden_gems','portrait','ui_performance','other')),
  player text not null default '' check (char_length(player)<=160),
  observed text not null check (char_length(observed) between 5 and 1300),
  expected text not null default '' check (char_length(expected)<=700),
  source text not null default '' check (char_length(source)<=400),
  page text not null check (char_length(page)<=300)
);
create index if not exists bug_reports_created_idx on public.bug_reports(created_at);
alter table public.bug_reports enable row level security;
revoke all on public.bug_reports from public, anon, authenticated;
-- No public read/write policies. A narrow function is the only visitor entry point.
create or replace function public.submit_bug_report(p_category text,p_player text,p_observed text,p_expected text,p_source text,p_page text)
returns uuid language plpgsql security definer set search_path = '' as $$
declare rid uuid;
begin
  p_player:=trim(coalesce(p_player,'')); p_observed:=trim(coalesce(p_observed,''));
  p_expected:=trim(coalesce(p_expected,'')); p_source:=trim(coalesce(p_source,''));
  if p_category is null or p_category not in ('statistics','club_position','index_value','hidden_gems','portrait','ui_performance','other')
     or char_length(p_observed) not between 5 and 1300 or char_length(p_player)>160
     or char_length(p_expected)>700 or char_length(p_source)>400
     or p_page is null or char_length(p_page)>300 or p_page not like 'https://gosha-tech.github.io/transferlab/%'
     or (p_source<>'' and p_source !~* '^https?://') then
    raise exception 'Invalid report' using errcode='22023';
  end if;
  -- Serialize submissions to make the small-beta global spam cap effective.
  perform pg_catalog.pg_advisory_xact_lock(417206721);
  select id into rid from public.bug_reports where created_at>now()-interval '10 minutes'
    and category=p_category and player=p_player and observed=p_observed and expected=p_expected and source=p_source and page=p_page
    limit 1;
  if rid is not null then return rid; end if;
  if (select count(*) from public.bug_reports where created_at>now()-interval '10 minutes')>=60 then
    raise exception 'Report limit reached, try again later' using errcode='P0001';
  end if;
  insert into public.bug_reports(category,player,observed,expected,source,page)
    values(p_category,p_player,p_observed,p_expected,p_source,p_page) returning id into rid;
  return rid;
end $$;
revoke all on function public.submit_bug_report(text,text,text,text,text,text) from public;
grant execute on function public.submit_bug_report(text,text,text,text,text,text) to anon, authenticated;
