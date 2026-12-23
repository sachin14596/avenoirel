"""
AVENOIREL raw-v2 profile: rows, occupancy, ADR, RevPAR, status and channel mix.
Uses the dbt definitions: sold = CHECKED_IN, CHECKED_OUT, NO_SHOW nights, available = total - out of order,
room revenue = ROOM folio EUR spread evenly over the nights, inside the availability calendar.

Usage: python scripts/profile_data_v2.py [folder]      (default data/clean_v2)
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
folder = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "clean_v2"
pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 30)

t = {n: pd.read_csv(folder / f"{n}.csv", dtype=str, keep_default_na=False) for n in
     ["properties", "room_types", "guests", "avenir_members", "reservations", "folios", "cancellations",
      "room_availability", "avenir_points_transactions", "avenir_tier_history"]}
print("ROWS PER TABLE")
print(pd.Series({n: len(d) for n, d in t.items()}).to_string())

prop, r, av, fo = t["properties"], t["reservations"], t["room_availability"], t["folios"]
D0 = np.datetime64("2022-01-01", "D")
ND = 1096
r["ci"] = (pd.to_datetime(r["check_in_date"]).to_numpy().astype("datetime64[D]") - D0).astype(int)
r["co"] = (pd.to_datetime(r["check_out_date"]).to_numpy().astype("datetime64[D]") - D0).astype(int)
r["bd"] = (pd.to_datetime(r["booking_date"]).to_numpy().astype("datetime64[D]") - D0).astype(int)
r["nights"] = r["nights"].astype(int)
r["nightly"] = r["nightly_rate"].astype(float)
fx = {"EUR": 1.0, "GBP": 1.17, "AED": 0.25}
r["nightly_eur"] = r["nightly"] * r["local_currency"].map(fx)
room = fo[fo["charge_type"] == "ROOM"].set_index("confirmation_number")["amount_eur"].astype(float)
r["rev"] = r["confirmation_number"].map(room).fillna(0.0)
pb = prop.set_index("property_code")
r["brand"] = r["property_code"].map(pb["brand_code"])
r["country"] = r["property_code"].map(pb["country_code"])
sold = r[r["booking_status"].isin(["CHECKED_IN", "CHECKED_OUT", "NO_SHOW"])]

pcodes = list(prop["property_code"])
pix = {c: i for i, c in enumerate(pcodes)}
a = np.clip(sold["ci"].to_numpy(), 0, ND)
b = np.clip(sold["co"].to_numpy(), 0, ND)
pi = sold["property_code"].map(pix).to_numpy()
per_night = (sold["rev"] / sold["nights"]).to_numpy()
sd = np.zeros((len(pcodes), ND + 1))
rv = np.zeros((len(pcodes), ND + 1))
np.add.at(sd, (pi, a), 1)
np.add.at(sd, (pi, b), -1)
np.add.at(rv, (pi, a), per_night)
np.add.at(rv, (pi, b), -per_night)
sold_p = np.cumsum(sd, axis=1)[:, :ND]
rev_p = np.cumsum(rv, axis=1)[:, :ND]
avl = np.zeros((len(pcodes), ND))
avn = av.assign(avail=av["total_rooms"].astype(int) - av["ooo_rooms"].astype(int))
d_idx = (pd.to_datetime(avn["stay_date"]).to_numpy().astype("datetime64[D]") - D0).astype(int)
np.add.at(avl, (avn["property_code"].map(pix).to_numpy(), d_idx), avn["avail"].to_numpy())

dates = D0 + np.arange(ND)
year = dates.astype("datetime64[Y]").astype(int) + 1970
month = dates.astype("datetime64[M]").astype(int) % 12 + 1
dow = (np.arange(ND) + 5) % 7           # 2022-01-01 is a Saturday, Monday = 0
brand_of = np.array([pb.loc[c, "brand_code"] for c in pcodes])
country_of = np.array([pb.loc[c, "country_code"] for c in pcodes])


def kpi(mask_p, mask_d):
    s = sold_p[np.ix_(mask_p, mask_d)].sum()
    v = avl[np.ix_(mask_p, mask_d)].sum()
    rev = rev_p[np.ix_(mask_p, mask_d)].sum()
    return pd.Series({"occ_%": 100 * s / v, "ADR_eur": rev / s if s else np.nan, "RevPAR_eur": rev / v})


allp = np.ones(len(pcodes), bool)
print("\nGROUP KPIs BY YEAR")
print(pd.DataFrame({int(y): kpi(allp, year == y) for y in (2022, 2023, 2024)}).T.round(2).to_string())
print("\nGROUP KPIs BY MONTH (all years)")
print(pd.DataFrame({m: kpi(allp, month == m) for m in range(1, 13)}).T.round(2).to_string())
quarter = (month - 1) // 3 + 1
print("\nGROUP KPIs BY YEAR AND QUARTER")
print(pd.DataFrame({f"{int(y)} Q{q}": kpi(allp, (year == y) & (quarter == q)) for y in (2022, 2023, 2024) for q in (1, 2, 3, 4)}).T.round(2).to_string())
print("\n2022 BY BRAND AND QUARTER")
print(pd.DataFrame({(br, f"Q{q}"): kpi(brand_of == br, (year == 2022) & (quarter == q)) for br in ["LUX", "PRE", "MID", "ECO"] for q in (1, 2, 3, 4)}).T.round(2).to_string())
print("\nGROUP OCCUPANCY BY YEAR AND MONTH (%)")
print(pd.DataFrame({int(y): {m: kpi(allp, (year == y) & (month == m))["occ_%"] for m in range(1, 13)} for y in (2022, 2023, 2024)}).round(1).to_string())
print("\nBY BRAND AND YEAR: occupancy % | ADR EUR | RevPAR EUR")
rows = {}
for br in ["LUX", "PRE", "MID", "ECO"]:
    for y in (2022, 2023, 2024):
        rows[(br, y)] = kpi(brand_of == br, year == y)
print(pd.DataFrame(rows).T.round(2).to_string())
print("\nBY COUNTRY (all years)")
print(pd.DataFrame({c: kpi(country_of == c, np.ones(ND, bool)) for c in sorted(set(country_of))}).T.round(2).to_string())
print("\nBY WEEKDAY (all years, Mon=0)")
print(pd.DataFrame({d: kpi(allp, dow == d) for d in range(7)}).T.round(2).to_string())
nightly_occ = sold_p.sum(axis=0) / avl.sum(axis=0)
print(f"\nGroup occupancy first 14 nights of 2022 (%): {np.round(nightly_occ[:14] * 100, 1).tolist()}, mean of the next 14: {nightly_occ[14:28].mean() * 100:.1f}, last 7 of 2024: {np.round(nightly_occ[-7:] * 100, 1).tolist()}")
per_prop = sold_p / np.where(avl > 0, avl, 1)
print(f"Property night occupancy: max {per_prop.max() * 100:.1f}%, nights above 100%: {(per_prop > 1).sum()}, nights above 95%: {(per_prop > 0.95).sum()} of {per_prop.size}")
print("ADR by hotel (min / max per brand):")
adr_h = pd.Series(rev_p.sum(axis=1) / np.where(sold_p.sum(axis=1) > 0, sold_p.sum(axis=1), 1), index=pcodes)
print(pd.DataFrame({"min": adr_h.groupby(brand_of).min(), "max": adr_h.groupby(brand_of).max()}).round(1).to_string())

print("\nSTATUS MIX (%)")
print((r["booking_status"].value_counts(normalize=True) * 100).round(2).to_string())
print("\nCHANNEL MIX (%), total", round(r["rate_channel"].value_counts(normalize=True).sum() * 100, 4))
print((r["rate_channel"].value_counts(normalize=True) * 100).round(2).to_string())
print("\nMARKET SEGMENT (%)")
print((r["market_segment"].value_counts(normalize=True) * 100).round(2).to_string())
print("\nOTHER FIGURES")
live = r[r["booking_status"] != "CANCELLED"]
print(f"  cancellation rate {100 * (r['booking_status'] == 'CANCELLED').mean():.2f}%, no show {100 * (r['booking_status'] == 'NO_SHOW').mean():.2f}%")
print(f"  ALOS (non cancelled) {live['nights'].mean():.2f}, by brand {live.groupby('brand')['nights'].mean().round(2).to_dict()}")
print(f"  lead time mean {(r['ci'] - r['bd']).mean():.1f} days, share booked before 2022: {100 * (r['bd'] < 0).mean():.2f}%")
print(f"  upgrades among arrived stays {100 * (r.loc[r['booking_status'].isin(['CHECKED_IN', 'CHECKED_OUT']), 'was_upgraded'] == 'True').mean():.2f}%")
print(f"  arrivals (all bookings): 2022-01-01 {int((r['ci'] == 0).sum())}, average per day Jan 2-31 2022 {(r['ci'].between(1, 30)).sum() / 30:.0f}, 2024-12-31 {int((r['ci'] == ND - 1).sum())}, arrivals in Dec 2021 (still in house on 1 Jan) {int((r['ci'] < 0).sum())}")
ns = r[r["booking_status"] == "NO_SHOW"]
print(f"  NO_SHOW: {len(ns):,} bookings, nights booked {int(ns['nights'].sum()):,}, nights charged (ROOM charge / nightly rate) {int(round((ns['rev'] / ns['nightly_eur']).sum())):,}, nights the dbt logic counts as sold {int((ns['co'] - ns['ci']).sum()):,}")
print(f"  CONFIRMED (arrival 2025): {int((r['booking_status'] == 'CONFIRMED').sum()):,}, CHECKED_IN on 2024-12-31: {int((r['booking_status'] == 'CHECKED_IN').sum()):,}")
print(f"  nightly rate EUR, UAE hotels mean: {r.loc[r['country'] == 'AE', 'nightly_eur'].mean():.1f}, UK mean {r.loc[r['country'] == 'UK', 'nightly_eur'].mean():.1f}")
g = r[r["booking_status"] != "CANCELLED"].groupby("guest_profile_id").size()
print(f"  guests {len(t['guests']):,}, stays per guest: mean {g.mean():.2f}, median {g.median():.0f}, p95 {g.quantile(.95):.0f}, max {g.max()}, guests with 10+ stays {(g >= 10).sum():,}")
m = t["avenir_members"]
m["ln"] = m["lifetime_nights"].astype(int)
print(f"  members {len(m):,} ({100 * len(m) / len(t['guests']):.1f}% of guests)")
ts = m.groupby("current_tier").agg(members=("member_number", "size"), mean_nights=("ln", "mean"), max_nights=("ln", "max"))
ts["share_%"] = (100 * ts["members"] / len(m)).round(2)
print(ts.reindex(["CLASSIC", "SILVER", "GOLD", "PLATINUM", "DIAMOND"]).round(1).to_string())
print("  tier history change types:", t["avenir_tier_history"]["change_type"].value_counts().to_dict())
