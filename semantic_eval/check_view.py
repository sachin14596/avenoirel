"""Compare semantic view results with direct SQL on the marts.

Usage: python semantic_eval/check_view.py dev|preprod|prod
Exit code 1 if any value differs or any query returns no rows.
"""
import os
import re
import sys

import snowflake.connector
import yaml

env = sys.argv[1]
db = f"avenoirel_{env}"
view = f"{db}.semantic.sem_hotel_performance"


def dbt_role(target):
    with open("dags/dbt/profiles.yml", encoding="utf-8") as handle:
        role = yaml.safe_load(handle)["avenoirel"]["outputs"][target]["role"]
    match = re.search(r"env_var\(\s*['\"](\w+)['\"]", role)
    return os.environ[match.group(1)] if match else role


def from_view(dimension, metrics):
    names = [m.split(".")[1] for m in metrics]
    dims = f"DIMENSIONS {dimension}" if dimension else ""
    cols = ([dimension.split(".")[1]] if dimension else []) + names
    return (f"SELECT {', '.join(cols)} FROM SEMANTIC_VIEW({view} {dims} "
            f"METRICS {', '.join(metrics)})")


def daily_sql(group):
    key = f"{group}, " if group else ""
    tail = "GROUP BY 1" if group else ""
    return f"""
        SELECT {key}
            SUM(f.room_revenue_eur) / NULLIF(SUM(f.rooms_available), 0),
            SUM(f.room_revenue_eur) / NULLIF(SUM(f.rooms_sold), 0),
            SUM(f.rooms_sold) / NULLIF(SUM(f.rooms_available), 0)
        FROM {db}.marts.fct_revpar_daily AS f
        LEFT JOIN {db}.marts.dim_property AS h
            ON f.property_key = h.property_key AND h.is_current
        {tail}"""


def booking_sql(group):
    key = f"{group}, " if group else ""
    tail = "GROUP BY 1" if group else ""
    return f"""
        SELECT {key}
            AVG(IFF(b.booking_status <> 'CANCELLED', b.length_of_stay_nights, NULL)),
            COUNT_IF(b.booking_status = 'CANCELLED') / NULLIF(COUNT(*), 0),
            COUNT_IF(b.is_direct_booking) / NULLIF(COUNT(*), 0)
        FROM {db}.marts.fct_bookings AS b
        LEFT JOIN {db}.marts.dim_property AS h
            ON b.property_key = h.property_key AND h.is_current
        WHERE NOT b.is_test_record AND NOT b.is_duplicate_reservation
        {tail}"""


DAILY = ["daily.revpar", "daily.adr", "daily.occupancy_rate"]
BOOKING = ["bookings.alos", "bookings.cancellation_rate", "bookings.direct_booking_ratio"]
MEMBERS_SQL = f"""
    SELECT new_tier, COUNT(*) FROM {db}.marts.fct_tier_movements
    WHERE is_latest_record GROUP BY 1"""

CHECKS = [
    ("daily total", from_view(None, DAILY), daily_sql(None), 0),
    ("daily by hotel tier", from_view("hotels.property_tier", DAILY), daily_sql("h.tier"), 1),
    ("daily by year", from_view("daily.stay_year", DAILY), daily_sql("YEAR(f.stay_date)"), 1),
    ("booking total", from_view(None, BOOKING), booking_sql(None), 0),
    ("booking by hotel tier", from_view("hotels.property_tier", BOOKING), booking_sql("h.tier"), 1),
    ("booking by year", from_view("bookings.check_in_year", BOOKING),
     booking_sql("YEAR(b.check_in_date)"), 1),
    ("members by tier", from_view("members.loyalty_tier", ["members.member_count"]),
     MEMBERS_SQL, 1),
]


def fetch(cur, sql, keys):
    cur.execute(sql)
    rows = {}
    for row in cur.fetchall():
        values = [None if v is None else float(v) for v in row[keys:]]
        rows[str(row[:keys])] = values
    return rows


def same(left, right):
    return all(
        (a is None and b is None) or (a is not None and b is not None and abs(a - b) <= 0.0001)
        for a, b in zip(left, right)
    )


role = dbt_role(env)
print("database:", db, "| role:", role)
conn = snowflake.connector.connect(
    account=os.environ["SNOWFLAKE_ACCOUNT"], user=os.environ["SNOWFLAKE_USER"],
    password=os.environ["SNOWFLAKE_PASSWORD"], role=role, warehouse="AVENOIREL_WH",
)
cur = conn.cursor()
failed = 0
for name, view_query, mart_query, keys in CHECKS:
    got = fetch(cur, view_query, keys)
    want = fetch(cur, mart_query, keys)
    if name == "members by tier":
        got = {k: v for k, v in got.items() if v[0]}
    bad = [k for k in set(got) | set(want)
           if k not in got or k not in want or not same(got[k], want[k])]
    ok = bool(want) and not bad
    failed += 0 if ok else 1
    print(f"{'OK ' if ok else 'FAIL'} {name}: rows={len(want)} mismatches={len(bad)}")
    for k in bad[:3]:
        print("    ", k, "view:", got.get(k), "mart:", want.get(k))
    if name.endswith("total"):
        print("     values:", [round(v, 4) for v in got.get("()", [])])
conn.close()
print("failed checks:", failed)
sys.exit(1 if failed else 0)
