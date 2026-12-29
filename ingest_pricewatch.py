"""抓取消委會超市價格。只在價格或優惠有變時新增紀錄。
用法：DATABASE_URL=... python ingest_pricewatch.py [本機json檔]"""
import json, os, sys, urllib.request
from datetime import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo
import psycopg

URL = "https://online-price-watch.consumer.org.hk/opw/opendata/pricewatch.json"
SHOPS = {"WELLCOME": "惠康", "PARKNSHOP": "百佳", "JASONS": "Market Place",
         "WATSONS": "屈臣氏", "MANNINGS": "萬寧", "AEON": "AEON",
         "DCHFOOD": "大昌食品", "SASA": "莎莎", "LUNGFUNG": "龍豐"}
MAX_CHANGE = Decimal("0.5")   # 升跌超過 50% 須人手檢查
MIN_COVERAGE = 0.7            # 資料量少於上次的 70% 即中止

def zh(obj):
    return ((obj or {}).get("zh-Hant") or (obj or {}).get("en") or "").strip()

def parse(data):
    rows, skipped = {}, 0
    for p in data:
        code = str(p.get("code") or "").strip()
        name = " ".join(x for x in (zh(p.get("brand")), zh(p.get("name"))) if x)
        offers = {}
        for o in p.get("offers") or []:
            if zh(o):
                offers.setdefault(o.get("supermarketCode"), []).append(zh(o))
        for q in p.get("prices") or []:
            shop = q.get("supermarketCode")
            try:
                price = Decimal(str(q.get("price")))
            except InvalidOperation:
                price = None
            if not (code and name and shop in SHOPS and price is not None
                    and price.is_finite() and price > 0):
                skipped += 1
                continue
            rows[(code, shop)] = (code, SHOPS[shop], name, price,
                                  " / ".join(offers.get(shop, [])) or None)
    return list(rows.values()), skipped

SQL = """
insert into providers (country_code, name)
  select distinct 'HK', shop from feed on conflict do nothing;

insert into items (country_code, category, provider_id, external_code, name,
                   value_type, currency, unit, conditions)
  select 'HK', 'shopping', p.id, f.code, f.name, 'money', 'HKD', 'per_item',
         jsonb_build_object('product_code', f.code)
  from feed f join providers p on p.country_code = 'HK' and p.name = f.shop
  on conflict (country_code, provider_id, external_code) where external_code is not null
  do update set name = excluded.name where items.name <> excluded.name;

create temp table diff on commit drop as
  select i.id as item_id, f.price, f.offer, last.id as last_id,
         last.value is not distinct from f.price
           and last.offer_text is not distinct from f.offer as unchanged,
         good.value as good_value
  from feed f
  join providers p on p.country_code = 'HK' and p.name = f.shop
  join items i on i.country_code = 'HK' and i.provider_id = p.id and i.external_code = f.code
  left join lateral (select id, value, offer_text from observations
    where item_id = i.id order by checked_at desc limit 1) last on true
  left join lateral (select value from observations
    where item_id = i.id and status = 'verified' order by checked_at desc limit 1) good on true;

update observations set last_seen_at = now()
  where id in (select last_id from diff where unchanged);
"""

INSERT = """
insert into observations (item_id, source_id, value, offer_text, source_url, effective_date,
                          verification_method, status, verified_at)
select item_id, %(source)s, price, offer, %(url)s, %(day)s, 'auto',
       case when odd then 'pending' else 'verified' end,
       case when odd then null else now() end
from (select *, coalesce(abs(price - good_value) / good_value > %(max)s, false) as odd
      from diff where unchanged is not true) d
returning status
"""

def ingest(conn, data):
    rows, skipped = parse(data)
    with conn.transaction(), conn.cursor() as cur:
        source = cur.execute("select id from sources where url = %s", (URL,)).fetchone()[0]
        previous = cur.execute(
            """select count(distinct i.id) from items i join observations o on o.item_id = i.id
               where o.source_id = %s and o.last_seen_at >
                 (select max(last_seen_at) from observations where source_id = %s) - interval '1 hour'
            """, (source, source)).fetchone()[0]
        if not rows or len(rows) < previous * MIN_COVERAGE:
            raise SystemExit(f"中止：只有 {len(rows)} 筆（上次 {previous}），請檢查來源")
        cur.execute("""create temp table feed
            (code text, shop text, name text, price numeric, offer text) on commit drop""")
        with cur.copy("copy feed from stdin") as copy:
            for row in rows:
                copy.write_row(row)
        cur.execute(SQL)
        cur.execute(INSERT, {"source": source, "url": URL, "max": MAX_CHANGE,
                             "day": datetime.now(ZoneInfo("Asia/Hong_Kong")).date()})
        statuses = [r[0] for r in cur.fetchall()]
    return {"rows": len(rows), "new": statuses.count("verified"),
            "needs_review": statuses.count("pending"), "skipped": skipped}

if __name__ == "__main__":
    if len(sys.argv) > 1:
        with open(sys.argv[1], encoding="utf-8-sig") as f:
            data = json.load(f)
    else:
        req = urllib.request.Request(URL, headers={"User-Agent": "price-ingest/0.1"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.loads(r.read().decode("utf-8-sig"))
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        print(ingest(conn, data))
