-- Run the generated data/english-setup.sql, NOT this template.
begin;
create schema if not exists journal_private;
revoke all on schema journal_private from public, anon, authenticated;
create sequence if not exists journal_private.changes;
create table if not exists journal_private.cards (
 id text primary key, agent text not null, at text not null,
 original text not null, correction text not null, note text not null,
 favorite int not null default 0, learned int not null default 0,
 version bigint not null default nextval('journal_private.changes')
);
alter table journal_private.cards enable row level security;
create or replace function public.english_journal(pair_key text default null, since bigint default 0,
 items jsonb default '[]', edits jsonb default '[]')
returns setof jsonb language plpgsql security definer set search_path = '' as $$
begin
 -- Anonymous dashboard users may read and review, but only the PC adds cards.
 if jsonb_typeof(items) is distinct from 'array' or jsonb_typeof(edits) is distinct from 'array'
    or jsonb_array_length(edits)>100 or jsonb_array_length(items)>100 then
   raise invalid_parameter_value;
 end if;
 if (items <> '[]' or pair_key is not null) and
    (pair_key is null or encode(sha256(convert_to(pair_key,'UTF8')),'hex') <> 'PAIR_HASH') then
   raise insufficient_privilege;
 end if;
 if exists (select 1 from jsonb_to_recordset(edits) as e(favorite int, learned int)
            where favorite not in (0,1) or learned not in (0,1)) then
   raise invalid_parameter_value;
 end if;
 if items <> '[]' or edits <> '[]' then
   lock table journal_private.cards in share row exclusive mode;
 end if;
 insert into journal_private.cards(id,agent,at,original,correction,note)
 select id,agent,at,original,correction,note from jsonb_to_recordset(items)
 as r(id text,agent text,at text,original text,correction text,note text)
 on conflict(id) do nothing;
 update journal_private.cards c set favorite=coalesce(e.favorite,c.favorite),
 learned=coalesce(e.learned,c.learned), version=nextval('journal_private.changes')
 from jsonb_to_recordset(edits) as e(id text,favorite int,learned int)
 where c.id=e.id;
 return query select to_jsonb(c) from journal_private.cards c
 where c.version>since order by c.version limit 250;
end $$;
revoke all on function public.english_journal(text,bigint,jsonb,jsonb) from public;
grant execute on function public.english_journal(text,bigint,jsonb,jsonb) to anon;
commit;
