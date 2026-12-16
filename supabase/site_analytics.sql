-- Daily site counts with opt-in browser collection.
create schema if not exists transferlab_analytics;
revoke all on schema transferlab_analytics from public, anon, authenticated;

create table public.transferlab_traffic_events (
  event_day date not null default (timezone('Europe/Moscow', now())::date),
  event text not null,
  channel text not null check (channel in ('tiktok', 'youtube', 'other', 'direct')),
  subject text not null,
  constraint transferlab_valid_traffic_event check (
    (event = 'visit' and subject = '') or
    (event = 'profile' and subject ~ '^[A-Za-z0-9_-]{1,100}$') or
    (event = 'tool' and subject in ('hidden_gems', 'statistical_twins', 'smart_transfers', 'valuation_comparison'))
  )
);

alter table public.transferlab_traffic_events enable row level security;
revoke all on table public.transferlab_traffic_events from public, anon, authenticated;
grant insert (event, channel, subject) on table public.transferlab_traffic_events to anon, authenticated;
create policy accept_current_day_traffic
  on public.transferlab_traffic_events for insert to anon, authenticated
  with check (event_day = timezone('Europe/Moscow', now())::date);

create index transferlab_traffic_event_day_idx
  on public.transferlab_traffic_events (event_day);

create view transferlab_analytics.daily_events with (security_invoker = true) as
  select event_day, event, channel, subject, count(*) as event_count
  from public.transferlab_traffic_events
  group by event_day, event, channel, subject;

create view transferlab_analytics.daily_registrations with (security_invoker = true) as
  select timezone('Europe/Moscow', created_at)::date as registration_day,
         count(*) as registered_accounts,
         count(*) filter (where email_confirmed_at is not null) as email_confirmed_accounts
  from auth.users
  group by timezone('Europe/Moscow', created_at)::date;

revoke all on transferlab_analytics.daily_events from public, anon, authenticated;
revoke all on transferlab_analytics.daily_registrations from public, anon, authenticated;
