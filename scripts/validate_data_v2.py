"""
AVENOIREL Data Validation, raw-v2
=================================
Checks the clean and the raw files of dataset raw-v2 against hotel logic.

Clean data must have 0 violations. Raw data may break a rule only on rows that one of the
deliberate messiness injections M6 to M11 explains, and the number of injected rows must be exact.
For raw data every rule runs on a reconstruction of the clean reservations (duplicates dropped,
wrongly cancelled stays restored, invalid dates restored), the injections are checked separately.

Usage:
    python scripts/validate_data_v2.py                      # data/clean_v2 and data/raw_v2
    python scripts/validate_data_v2.py clean --dir data/clean   # another folder, for example raw-v1
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
CFG = yaml.safe_load(open(ROOT / "scripts" / "generator_config_v2.yaml", encoding="utf-8"))
SEEDS = ROOT / "dags" / "dbt" / "seeds"

TABLES = ["properties", "room_types", "guests", "avenir_members", "reservations", "folios",
          "cancellations", "room_availability", "avenir_points_transactions", "avenir_tier_history"]
BOOL_COLS = {
    "properties": ["has_restaurant", "has_parking", "has_spa"],
    "room_types": ["is_accessible"],
    "guests": ["is_avenir_member", "has_invalid_name", "has_garbled_name", "has_invalid_email",
               "has_missing_phone", "has_missing_address"],
    "reservations": ["was_upgraded", "includes_breakfast", "is_direct_booking",
                     "is_duplicate_reservation", "is_test_record", "has_invalid_date_sequence"],
    "avenir_points_transactions": ["has_early_points"],
}
TIERS = list(CFG["loyalty"]["tier_min_nights"])
TIER_MIN = np.array([CFG["loyalty"]["tier_min_nights"][t] for t in TIERS])
FX = CFG["fx_to_eur"]
SOLD = ("CHECKED_IN", "CHECKED_OUT", "NO_SHOW")
NON_CANCELLED = ("CONFIRMED", "CHECKED_IN", "CHECKED_OUT", "NO_SHOW")


def days(series: pd.Series) -> np.ndarray:
    """ISO date strings to days since 1970-01-01. Bad values become a very small number."""
    parsed = pd.to_datetime(series, format="%Y-%m-%d", errors="coerce")
    return parsed.to_numpy().astype("datetime64[D]").astype(np.int64)


def day(text: str) -> int:
    return int(np.datetime64(text, "D").astype(np.int64))


ASOF = day(CFG["as_of_date"])
D0 = day(CFG["data_start_date"])
D1 = day(CFG["data_end_date"])
ND = D1 - D0 + 1


def load(folder: Path) -> dict:
    tables = {}
    for name in TABLES:
        df = pd.read_csv(folder / f"{name}.csv", dtype=str, keep_default_na=False)
        for col in BOOL_COLS.get(name, []):
            df[col] = df[col] == "True"
        tables[name] = df
    return tables


class Report:
    def __init__(self):
        self.rows = []

    def check(self, rule, defect, text, bad, ids=None):
        """bad is a boolean array (one entry per row) or an integer count."""
        if isinstance(bad, (int, np.integer)):
            n, sample = int(bad), ""
        else:
            bad = np.asarray(bad, dtype=bool)
            n = int(bad.sum())
            sample = ""
            if n and ids is not None:
                sample = ", ".join(str(x) for x in np.asarray(ids)[bad][:3])
        self.rows.append((rule, defect, text, n, sample))

    def show(self, title):
        print(f"\n{title}")
        print(f"{'rule':<7}{'defect':<8}{'violations':>11}  description")
        for rule, defect, text, n, sample in self.rows:
            flag = "ok " if n == 0 else "BAD"
            extra = f"   e.g. {sample}" if sample else ""
            print(f"{rule:<7}{defect:<8}{n:>11}  {flag} {text}{extra}")
        bad = sum(1 for r in self.rows if r[3])
        print(f"-> {len(self.rows)} rules, {bad} with violations, {sum(r[3] for r in self.rows)} violating rows in total")
        return bad == 0


def tier_index(nights: np.ndarray) -> np.ndarray:
    return np.searchsorted(TIER_MIN, nights, side="right") - 1


def expected_room_numbers(room_types: pd.DataFrame):
    """Rule: the k-th room of a hotel (k from 1, room types in file order) is floor*100+position."""
    per_floor = CFG["rooms_per_floor"]
    out = {}
    for prop, g in room_types.groupby("property_code", sort=False):
        counts = g["total_rooms"].astype(int).to_numpy()
        codes = g["room_type_id"].to_numpy()
        out[prop] = (np.cumsum(counts), codes, per_floor)
    return out


def run(t: dict, mode: str) -> Report:
    rep = Report()
    prop, rt, gu, me = t["properties"], t["room_types"], t["guests"], t["avenir_members"]
    fo, ca, av, pt, th = t["folios"], t["cancellations"], t["room_availability"], t["avenir_points_transactions"], t["avenir_tier_history"]
    rawr = t["reservations"].copy()
    N_raw = len(rawr)

    # ---- raw mode: identify the injected rows and reconstruct the clean reservations ----
    conf_i = rawr["confirmation_number"].astype("int64")
    is_dup = rawr["is_duplicate_reservation"].to_numpy()
    m6 = is_dup & (conf_i.to_numpy() % 2 == 1)
    m11 = is_dup & (conf_i.to_numpy() % 2 == 0)
    m7 = rawr["is_test_record"].to_numpy()
    m8 = rawr["has_invalid_date_sequence"].to_numpy()
    r = rawr[~m6].copy()
    keep = ~m6
    m7, m8, m11 = m7[keep], m8[keep], m11[keep]
    r["bd"], r["ci"], r["co"] = days(r["booking_date"]), days(r["check_in_date"]), days(r["check_out_date"])
    for c in ("nights", "adults", "children"):
        r[c] = r[c].astype(int)
    r["nightly_rate"], r["total_cost"] = r["nightly_rate"].astype(float), r["total_cost"].astype(float)
    if mode == "raw":
        r.loc[m11, "booking_status"] = "CHECKED_OUT"
        r.loc[m8, "co"] = r.loc[m8, "ci"] + r.loc[m8, "nights"]
    else:
        m7 = np.zeros(len(r), bool)
    conf = r["confirmation_number"].to_numpy()
    st = r["booking_status"].to_numpy()
    n_res = len(r)
    rid = conf

    # ---- master data ----
    exp_props = sum(b["property_count"] for b in CFG["brands"])
    rep.check("P01", "", "50 properties, unique codes", int(len(prop) != exp_props) + int(prop["property_code"].duplicated().sum()))
    brand_cfg = {b["code"]: b for b in CFG["brands"]}
    bad = np.array([(b not in brand_cfg) or prop_t != brand_cfg[b]["tier"] or int(s) != brand_cfg[b]["star_rating"]
                    for b, prop_t, s in zip(prop["brand_code"], prop["tier"], prop["star_rating"])])
    rep.check("P02", "", "brand, tier and star rating agree", bad, prop["property_code"])
    ctry = {c["code"]: c["currency"] for c in CFG["countries"]}
    bad = np.array([ctry.get(c) != cur for c, cur in zip(prop["country_code"], prop["local_currency"])])
    rep.check("P03", "", "currency matches country", bad, prop["property_code"])
    rep.check("P04", "", "4 brands and 8 countries", int(prop["brand_code"].nunique() != 4) + int(prop["country_code"].nunique() != 8))
    rep.check("P05", "", "room_type_id is property_code-room_type_code, unique, property exists",
              int(rt["room_type_id"].duplicated().sum())
              + int((rt["room_type_id"] != rt["property_code"] + "-" + rt["room_type_code"]).sum())
              + int((~rt["property_code"].isin(prop["property_code"])).sum()))
    tot = rt.assign(n=rt["total_rooms"].astype(int)).groupby("property_code")["n"].sum()
    bad = prop["property_code"].map(tot).fillna(-1).to_numpy() != prop["total_rooms"].astype(int).to_numpy()
    rep.check("P06", "1", "properties.total_rooms equals the sum of its room types", bad, prop["property_code"])
    rep.check("P07", "1", "no property below 1 room per type", int((rt["total_rooms"].astype(int) < 1).sum()))
    max_occ_rule = np.where(rt["room_type_code"].str.contains("TWI|DBL") | (rt["room_type_code"] == "STD"), 2, 3)
    rep.check("P08", "9", "max_occupancy follows the room type", rt["max_occupancy"].astype(int).to_numpy() != max_occ_rule, rt["room_type_id"])
    acc = rt["room_type_code"].isin(CFG["accessible_codes"]).to_numpy()
    rep.check("P09", "", "is_accessible only for accessible codes", rt["is_accessible"].to_numpy() != acc, rt["room_type_id"])
    rep.check("P10", "", "total rooms in range of the target",
              int(abs(prop["total_rooms"].astype(int).sum() - CFG["targets"]["rooms_total_approx"])
                  > CFG["targets"]["rooms_total_approx"] * CFG["targets"]["rooms_total_tolerance"]))

    # ---- keys and foreign keys ----
    rep.check("K01", "", "confirmation_number unique and 9 digits",
              int(r["confirmation_number"].duplicated().sum()) + int((r["confirmation_number"].str.len() != 9).sum()))
    rep.check("K02", "", "guest_profile_id, member_number, folio_id, cancellation_id, transaction_id, history_id unique",
              int(gu["guest_profile_id"].duplicated().sum()) + int(me["member_number"].duplicated().sum())
              + int(fo["folio_id"].duplicated().sum()) + int(ca["cancellation_id"].duplicated().sum())
              + int(pt["transaction_id"].duplicated().sum()) + int(th["history_id"].duplicated().sum()))
    rep.check("K03", "", "reservation foreign keys resolve (property, guest, room type)",
              int((~r["property_code"].isin(prop["property_code"])).sum()) + int((~r["guest_profile_id"].isin(gu["guest_profile_id"])).sum())
              + int((~r["room_type_id"].isin(rt["room_type_id"])).sum()))
    rep.check("K04", "", "other foreign keys resolve",
              int((~me["guest_profile_id"].isin(gu["guest_profile_id"])).sum()) + int((~fo["confirmation_number"].isin(r["confirmation_number"])).sum())
              + int((~ca["confirmation_number"].isin(r["confirmation_number"])).sum()) + int((~pt["member_number"].isin(me["member_number"])).sum())
              + int((~pt["confirmation_number"].isin(r["confirmation_number"])).sum()) + int((~th["member_number"].isin(me["member_number"])).sum())
              + int((~av["room_type_id"].isin(rt["room_type_id"])).sum()))
    room_prop = r["room_type_id"].map(rt.set_index("room_type_id")["property_code"])
    rep.check("K05", "10", "room_type_id belongs to the reservation's property", (room_prop.to_numpy() != r["property_code"].to_numpy()), rid)

    # ---- dates and status as of 2024-12-31 ----
    bd, ci, co, nights = r["bd"].to_numpy(), r["ci"].to_numpy(), r["co"].to_numpy(), r["nights"].to_numpy()
    rep.check("D01", "2", "booking_date <= check_in_date < check_out_date", (bd > ci) | (co <= ci), rid)
    rep.check("D02", "", "nights = check_out - check_in", nights != (co - ci), rid)
    rep.check("D03", "2", "no booking_date after the as-of date", bd > ASOF, rid)
    rep.check("D04", "2", "check_in_date from 2022-01-01 to as-of + horizon (no clamping); earlier only for December 2021 stays still in house on 1 January",
              (ci > ASOF + CFG["future_horizon_days"]) | ((ci < D0) & ((co <= D0) | (ci < D0 - CFG["warmup_days"]) | ~np.isin(st, ["CHECKED_OUT", "CHECKED_IN"]))), rid)
    last_day = (ci == ASOF) & np.isin(st, ["CHECKED_IN", "CHECKED_OUT", "NO_SHOW", "CANCELLED", "CONFIRMED"])
    dec = (ci >= ASOF - 30) & (ci < ASOF)
    mean_dec = max(dec.sum() / 30.0, 1.0)
    rep.check("D05", "2", "arrivals on the last day are not a clamping pile up (<= 2.5x the December average)",
              int(last_day.sum() > 2.5 * mean_dec))
    rep.check("S01", "5", "CONFIRMED only for arrivals after the as-of date", (st == "CONFIRMED") & (ci <= ASOF), rid)
    rep.check("S02", "5", "arrival after the as-of date is CONFIRMED or CANCELLED", (ci > ASOF) & ~np.isin(st, ["CONFIRMED", "CANCELLED"]), rid)
    rep.check("S03", "5", "CHECKED_IN means arrived and not yet departed", (st == "CHECKED_IN") & ~((ci <= ASOF) & (co > ASOF)), rid)
    rep.check("S04", "5", "CHECKED_OUT means departed by the as-of date", (st == "CHECKED_OUT") & (co > ASOF), rid)
    rep.check("S05", "4", "NO_SHOW arrival not after the as-of date and 1 night booking", (st == "NO_SHOW") & ((ci > ASOF) | (nights != 1)), rid)
    rep.check("S06", "", "booking_status in the allowed list", ~np.isin(st, ["CONFIRMED", "CHECKED_IN", "CHECKED_OUT", "CANCELLED", "NO_SHOW"]), rid)
    rep.check("S07", "", "arrived stay with a past departure is not left open (no CONFIRMED/CHECKED_IN after departure)",
              np.isin(st, ["CONFIRMED", "CHECKED_IN"]) & (co <= ASOF), rid)
    rep.check("S08", "", "actual_checkin_at only for CHECKED_IN and CHECKED_OUT, on the arrival date",
              (r["actual_checkin_at"].to_numpy() != "") != np.isin(st, ["CHECKED_IN", "CHECKED_OUT"])
              | ((r["actual_checkin_at"].str[:10].to_numpy() != r["check_in_date"].to_numpy()) & (r["actual_checkin_at"].to_numpy() != "")), rid)

    # ---- cancellations ----
    cmap = ca.drop_duplicates("confirmation_number").set_index("confirmation_number")
    has_row = r["confirmation_number"].isin(ca["confirmation_number"]).to_numpy()
    need_row = np.isin(st, ["CANCELLED", "NO_SHOW"])
    rep.check("C01", "15", "every CANCELLED and NO_SHOW has exactly one cancellation row, no other status has", (need_row != has_row) | (r["confirmation_number"].map(ca["confirmation_number"].value_counts()).fillna(1).to_numpy() > 1), rid)
    cj = ca.assign(cd=days(ca["cancellation_date"]), dbc=ca["days_before_checkin"].astype(int), rar=ca["revenue_at_risk"].astype(float))
    cj = cj.merge(r[["confirmation_number", "bd", "ci", "total_cost", "local_currency", "booking_status"]], on="confirmation_number", how="inner")
    rep.check("C02", "15", "cancellation_date between booking_date and check_in_date", (cj["cd"] < cj["bd"]) | (cj["cd"] > cj["ci"]), cj["confirmation_number"])
    rep.check("C03", "2", "no cancellation_date after the as-of date", cj["cd"] > ASOF, cj["confirmation_number"])
    rep.check("C04", "", "days_before_checkin and window follow the dates",
              (cj["dbc"] != cj["ci"] - cj["cd"]) | (cj["cancellation_window"] != np.select(
                  [cj["dbc"] == 0, cj["dbc"] <= 3, cj["dbc"] <= 14, cj["dbc"] <= 30], ["SAME_DAY", "LAST_MINUTE", "SHORT", "MEDIUM"], "ADVANCE")), cj["confirmation_number"])
    rep.check("C05", "", "revenue_at_risk equals total_cost, currency equals reservation currency",
              (abs(cj["rar"] - cj["total_cost"]) > 0.011) | (cj["currency_code"] != cj["local_currency"]), cj["confirmation_number"])
    seed_c = pd.read_csv(SEEDS / "cancellation_reasons.csv", dtype=str)
    pairs = set(zip(seed_c["reason_code"], seed_c["reason_group"]))
    rep.check("C06", "", "(reason_code, reason_group) exists in the seed",
              np.array([(a, b) not in pairs for a, b in zip(ca["reason_code"], ca["reason_group"])]), ca["cancellation_id"])
    rep.check("C07", "", "NO_SHOW rows use group NO_SHOW on the arrival day",
              (cj["booking_status"] == "NO_SHOW") & ((cj["reason_group"] != "NO_SHOW") | (cj["cd"] != cj["ci"])), cj["confirmation_number"])

    # ---- money, currency, rates ----
    pcur = r["property_code"].map(prop.set_index("property_code")["local_currency"])
    rep.check("M01", "3", "reservation currency equals the property currency", pcur.to_numpy() != r["local_currency"].to_numpy(), rid)
    fx = r["local_currency"].map(FX).fillna(np.nan).to_numpy()
    nightly_eur = r["nightly_rate"].to_numpy() * fx
    brand = r["property_code"].map(prop.set_index("property_code")["brand_code"]).to_numpy()
    lo = np.array([CFG["targets"]["adr_eur"].get(b, [0, 0])[0] for b in brand]) * 0.3
    hi = np.array([CFG["targets"]["adr_eur"].get(b, [0, 0])[1] for b in brand]) * 5
    rep.check("M02", "3", "nightly rate in EUR is plausible for the brand (AED priced as EUR then converted)", (nightly_eur < lo) | (nightly_eur > hi) | np.isnan(nightly_eur), rid)
    rep.check("M03", "", "total_cost = nightly_rate x nights", abs(r["total_cost"].to_numpy() - np.round(r["nightly_rate"].to_numpy() * nights, 2)) > 0.011, rid)
    seed = pd.read_csv(SEEDS / "rate_codes.csv", dtype=str).set_index("rate_code")
    inseed = r["rate_code"].isin(seed.index).to_numpy()
    sc = r["rate_code"].map(seed["rate_channel"]).to_numpy()
    sf = r["rate_code"].map(seed["rate_flexibility"]).to_numpy()
    sb = r["rate_code"].map(seed["includes_breakfast"]).to_numpy() == "true"
    scat = r["rate_code"].map(seed["rate_category"]).to_numpy()
    rep.check("R01", "8", "rate_code exists in the rate_codes seed", ~inseed & ~m7, rid)
    rep.check("R02", "8", "rate_channel, rate_flexibility, includes_breakfast equal the seed",
              (inseed & ((sc != r["rate_channel"].to_numpy()) | (sf != r["rate_flexibility"].to_numpy()) | (sb != r["includes_breakfast"].to_numpy()))) & ~m7, rid)
    rep.check("R03", "17", "no test, house use or day use rate code", np.isin(scat, CFG["channels"]["excluded_categories"]) & ~m7, rid)
    lead = ci - bd
    rep.check("R04", "7", "ADVANCE_SAVER only 21 or more days ahead", (r["rate_flexibility"].to_numpy() == "ADVANCE_SAVER") & (lead < CFG["rates"]["advance_min_lead"]), rid)
    rep.check("R05", "7", "HDEALS only up to 3 days ahead, VPRX3 only from 3 nights",
              ((r["rate_code"].to_numpy() == "HDEALS") & (lead > CFG["rates"]["hdeals_max_lead"])) | ((r["rate_code"].to_numpy() == "VPRX3") & (nights < CFG["rates"]["vprx3_min_nights"])), rid)
    seg = r["rate_channel"].map(CFG["channels"]["segment"]).to_numpy()
    rep.check("R06", "", "market_segment follows the channel", seg != r["market_segment"].to_numpy(), rid)
    ta = r["travel_agent"].to_numpy()
    rep.check("R07", "", "is_direct_booking, tars_external_ref agree with travel_agent",
              (r["is_direct_booking"].to_numpy() != (ta == "")) | ((r["tars_external_ref"].to_numpy() != "") != (ta != "")) , rid)
    ch_sold = r["rate_channel"].to_numpy()

    # ---- party and rooms ----
    mo = rt.set_index("room_type_id")["max_occupancy"].astype(int)
    party = r["adults"].to_numpy() + r["children"].to_numpy()
    rep.check("G01", "9", "party (adults + children) <= max_occupancy of the assigned room type and >= 1 adult",
              (party > r["room_type_id"].map(mo).fillna(0).to_numpy()) | (r["adults"].to_numpy() < 1), rid)
    code_assigned = pd.Series([a[len(p) + 1:] for a, p in zip(r["room_type_id"], r["property_code"])], index=r.index).to_numpy()
    booked = r["room_type_booked"].to_numpy()
    rank = CFG["room_type_rank"]
    rk_a = np.array([rank.get(c, 0) for c in code_assigned])
    rk_b = np.array([rank.get(c, 0) for c in booked])
    rep.check("G02", "10", "room_type_to_charge equals room_type_booked", r["room_type_to_charge"].to_numpy() != booked, rid)
    rep.check("G03", "10", "was_upgraded exactly when the assigned room type code differs from the booked one",
              r["was_upgraded"].to_numpy() != (code_assigned != booked), rid)
    rep.check("G04", "10", "an upgrade goes to a strictly higher rank, never to or from an accessible room",
              (code_assigned != booked) & ((rk_a <= rk_b) | (rk_a == 0) | (rk_b == 0)), rid)
    rep.check("G05", "10", "only arrived stays are upgraded (before arrival assigned = booked)",
              (code_assigned != booked) & ~np.isin(st, ["CHECKED_IN", "CHECKED_OUT"]), rid)
    rn = r["room_number"].to_numpy()
    arrived = np.isin(st, ["CHECKED_IN", "CHECKED_OUT"])
    rep.check("G06", "11", "room_number only for CHECKED_IN and CHECKED_OUT", (rn != "") != arrived, rid)
    # room number belongs to the hotel inventory and to the block of the assigned room type
    inv = expected_room_numbers(rt)
    bad_room = np.zeros(n_res, bool)
    props_arr = r["property_code"].to_numpy()
    rtid_arr = r["room_type_id"].to_numpy()
    for p, (cum, codes, per_floor) in inv.items():
        idx = np.where((props_arr == p) & arrived)[0]
        if not len(idx):
            continue
        nums = pd.to_numeric(pd.Series(rn[idx]), errors="coerce").fillna(-1).astype(int).to_numpy()
        floor, pos = nums // 100, nums % 100
        k = (floor - 1) * per_floor + pos
        valid = (nums > 0) & (pos >= 1) & (pos <= per_floor) & (k >= 1) & (k <= cum[-1])
        block = np.searchsorted(cum, np.where(valid, k, 1), side="left")
        bad_room[idx] = ~valid | (codes[np.clip(block, 0, len(codes) - 1)] != rtid_arr[idx])
    rep.check("G07", "11", "room_number is a room of the hotel and sits in the block of room_type_id", bad_room, rid)
    # no two stays in one room on one night
    s = pd.DataFrame({"p": props_arr, "rn": rn, "ci": ci, "co": co})[arrived & ~m8]
    s = s.assign(id=rid[arrived & ~m8]).sort_values(["p", "rn", "ci"], kind="mergesort")
    same = (s["p"].to_numpy()[1:] == s["p"].to_numpy()[:-1]) & (s["rn"].to_numpy()[1:] == s["rn"].to_numpy()[:-1])
    ovl = np.zeros(len(s), bool)
    ovl[1:] = same & (s["ci"].to_numpy()[1:] < s["co"].to_numpy()[:-1])
    rep.check("G08", "11", "no two stays share a room on one night", ovl, s["id"].to_numpy())

    # ---- inventory per room type and night ----
    av_t = av.copy()
    av_t["d"] = days(av_t["stay_date"]) - D0
    for c in ("total_rooms", "ooo_rooms", "rooms_available"):
        av_t[c] = av_t[c].astype(int)
    types = rt["room_type_id"].to_numpy()
    tix = pd.Series(np.arange(len(types)), index=types)
    rep.check("A01", "1", "availability covers every room type and every night exactly once",
              int(len(av_t) != len(types) * ND) + int(av_t.duplicated(["room_type_id", "d"]).sum()) + int(((av_t["d"] < 0) | (av_t["d"] >= ND)).sum()))
    rttot = rt.set_index("room_type_id")["total_rooms"].astype(int)
    rep.check("A02", "1", "availability total_rooms equals room_types.total_rooms, property matches",
              (av_t["total_rooms"].to_numpy() != av_t["room_type_id"].map(rttot).to_numpy())
              | (av_t["property_code"].to_numpy() != av_t["room_type_id"].map(rt.set_index("room_type_id")["property_code"]).to_numpy()), av_t["availability_id"])
    m10 = (av_t["rooms_available"].to_numpy() == -1) if mode == "raw" else np.zeros(len(av_t), bool)
    rep.check("A03", "1", "0 <= ooo_rooms <= total_rooms and rooms_available = total - ooo",
              ~m10 & ((av_t["ooo_rooms"] < 0) | (av_t["ooo_rooms"] > av_t["total_rooms"]) | (av_t["rooms_available"] != av_t["total_rooms"] - av_t["ooo_rooms"])), av_t["availability_id"])
    cap = np.zeros((len(types), ND), dtype=np.int64)
    ti = av_t["room_type_id"].map(tix).to_numpy()
    ok = (av_t["d"].to_numpy() >= 0) & (av_t["d"].to_numpy() < ND) & ~np.isnan(ti.astype(float))
    cap[ti[ok].astype(int), av_t["d"].to_numpy()[ok]] = (av_t["total_rooms"] - av_t["ooo_rooms"]).to_numpy()[ok]
    skip = np.zeros_like(cap, dtype=bool)
    skip[ti[ok & m10].astype(int), av_t["d"].to_numpy()[ok & m10]] = True
    sold_rows = np.isin(st, SOLD) & ~m8
    a = np.clip(ci - D0, 0, ND)
    b = np.clip(co - D0, 0, ND)
    tr = r["room_type_id"].map(tix).to_numpy()
    sel = sold_rows & ~np.isnan(tr.astype(float))
    diff = np.zeros((len(types), ND + 1), dtype=np.int64)
    np.add.at(diff, (tr[sel].astype(int), a[sel]), 1)
    np.add.at(diff, (tr[sel].astype(int), b[sel]), -1)
    sold_t = np.cumsum(diff, axis=1)[:, :ND]
    over = (sold_t > cap) & ~skip
    rep.check("A04", "1", "sold rooms per room type and night never exceed total minus out of order (NO_SHOW uses inventory)", int(over.sum()))
    # property level, as the dbt model sees it
    pcodes = prop["property_code"].to_numpy()
    pix = pd.Series(np.arange(len(pcodes)), index=pcodes)
    pr = r["property_code"].map(pix).to_numpy()
    dbt_sold = np.isin(st if mode == "clean" else rawr["booking_status"].to_numpy()[keep], SOLD) & ~r["is_test_record"].to_numpy() & ~r["is_duplicate_reservation"].to_numpy() & (co > ci)
    dsel = dbt_sold & ~np.isnan(pr.astype(float))
    pd_diff = np.zeros((len(pcodes), ND + 1), dtype=np.int64)
    np.add.at(pd_diff, (pr[dsel].astype(int), a[dsel]), 1)
    np.add.at(pd_diff, (pr[dsel].astype(int), b[dsel]), -1)
    sold_p = np.cumsum(pd_diff, axis=1)[:, :ND]
    av_p = av_t.assign(avail=av_t["total_rooms"] - av_t["ooo_rooms"])
    av_p["pi"] = av_p["property_code"].map(pix)
    avail_p = np.zeros((len(pcodes), ND), dtype=np.int64)
    np.add.at(avail_p, (av_p["pi"].to_numpy()[ok].astype(int), av_p["d"].to_numpy()[ok]), av_p["avail"].to_numpy()[ok])
    with np.errstate(divide="ignore", invalid="ignore"):
        occ_p = np.where(avail_p > 0, sold_p / avail_p, np.where(sold_p > 0, 9.0, 0.0))
    first14 = sold_p[:, 1:14].sum() / avail_p[:, 1:14].sum()
    first1 = sold_p[:, 0].sum() / avail_p[:, 0].sum()
    arr_first = int((ci == D0).sum())
    arr_jan = ((ci > D0) & (ci <= D0 + 30)).sum() / 30.0
    rep.check("N01", "2", "1 January 2022 looks like a normal day: arrivals within 1.3x of the January daily average, no occupancy ramp",
              int(arr_first > 1.3 * arr_jan) + int(first1 < 0.85 * first14))
    rep.check("A05", "1", "no property night above 100% occupancy (dbt definition, includes M10 rows)", int((occ_p > 1.0).sum()))

    # ---- folios ----
    fo2 = fo.assign(al=fo["amount_local"].astype(float), ae=fo["amount_eur"].astype(float), cd=days(fo["charge_date"]), wn=fo["window_number"].astype(int))
    fo2 = fo2.merge(r[["confirmation_number", "booking_status", "local_currency", "ci", "co"]], on="confirmation_number", how="left")
    room = fo2[fo2["charge_type"] == "ROOM"]
    rcount = room.groupby("confirmation_number").size()
    ramt = room.groupby("confirmation_number")["al"].sum()
    stayed = np.isin(st, SOLD)
    c_room = r["confirmation_number"].map(rcount).fillna(0).to_numpy()
    rep.check("F01", "4", "every CHECKED_IN, CHECKED_OUT and NO_SHOW has exactly one ROOM charge", stayed & (c_room != 1), rid)
    anyf = r["confirmation_number"].isin(fo2["confirmation_number"]).to_numpy()
    rep.check("F02", "16", "no folio for CONFIRMED or CANCELLED", ~stayed & anyf, rid)
    rep.check("F03", "", "ROOM charge equals total_cost (money = rate x nights)", stayed & (abs(r["confirmation_number"].map(ramt).fillna(-1).to_numpy() - r["total_cost"].to_numpy()) > 0.011), rid)
    fxf = fo2["currency_code"].map(FX).to_numpy()
    rep.check("F04", "3", "amount_eur = amount_local x fx rate", abs(fo2["ae"].to_numpy() - np.round(fo2["al"].to_numpy() * fxf, 2)) > 0.011, fo2["folio_id"])
    rep.check("F05", "", "folio currency equals reservation currency", fo2["currency_code"].to_numpy() != fo2["local_currency"].to_numpy(), fo2["folio_id"])
    wn_ok = fo2["charge_type"].map({"ROOM": 1, "FB": 2, "OTHER": 3}).to_numpy()
    rep.check("F06", "", "charge_type and window_number agree, at most one line per window", (wn_ok != fo2["wn"].to_numpy()) | fo2.duplicated(["confirmation_number", "wn"]).to_numpy(), fo2["folio_id"])
    exp_date = np.select([fo2["booking_status"] == "CHECKED_OUT", fo2["booking_status"] == "CHECKED_IN", fo2["booking_status"] == "NO_SHOW"], [fo2["co"], ASOF, fo2["ci"]], -1)
    rep.check("F07", "5", "charge_date follows the status and is never after the as-of date", (fo2["cd"].to_numpy() != exp_date) | (fo2["cd"].to_numpy() > ASOF), fo2["folio_id"])
    rep.check("F08", "4", "NO_SHOW has only a ROOM charge", (fo2["booking_status"] == "NO_SHOW") & (fo2["charge_type"] != "ROOM"), fo2["folio_id"])

    # ---- guests, members ----
    ges = gu.set_index("guest_profile_id")
    mem_of_guest = me.drop_duplicates("guest_profile_id").set_index("guest_profile_id")["member_number"]
    rep.check("L01", "13", "guest.is_avenir_member exactly when a member record exists, one record per guest",
              (gu["is_avenir_member"].to_numpy() != gu["guest_profile_id"].isin(me["guest_profile_id"]).to_numpy()) | gu["guest_profile_id"].isin(me["guest_profile_id"][me["guest_profile_id"].duplicated()]).to_numpy(), gu["guest_profile_id"])
    exp_member = r["guest_profile_id"].map(mem_of_guest).fillna("").to_numpy()
    rep.check("L02", "13", "reservation member_number equals the member number of the guest (blank for non members)", exp_member != r["member_number"].to_numpy(), rid)
    rep.check("L03", "", "AVENIR_MEMBER channel only for members", (ch_sold == "AVENIR_MEMBER") & (r["member_number"].to_numpy() == ""), rid)
    mj = me.assign(jd=days(me["join_date"]), cr=days(me["created_at"]), ln=me["lifetime_nights"].astype(int), lsp=me["lifetime_status_points"].astype(int), crp=me["current_reward_points"].astype(int))
    first_b = pd.Series(bd, index=r["member_number"].to_numpy())[r["member_number"].to_numpy() != ""].groupby(level=0).min()
    jd = mj.set_index("member_number")["jd"]
    rep.check("L04", "13", "member join_date <= first booking of the member (never booked as member before joining)",
              (mj["member_number"].map(first_b).fillna(10**9).to_numpy() < mj["jd"].to_numpy()) , mj["member_number"])
    gcr = days(gu.set_index("guest_profile_id").loc[me["guest_profile_id"], "created_at"].reset_index(drop=True))
    rep.check("L05", "13", "guest profile created on or before the member join date, member created_at = join_date", (gcr > mj["jd"].to_numpy()) | (mj["cr"].to_numpy() != mj["jd"].to_numpy()), mj["member_number"])
    # points and nights derived from stays
    out = r[(st == "CHECKED_OUT") & (r["member_number"].to_numpy() != "")][["confirmation_number", "member_number", "nights", "co", "property_code"]].copy()
    eur_room = room.groupby("confirmation_number")["ae"].sum()
    out["eur"] = out["confirmation_number"].map(eur_room).fillna(0.0)
    out = out.sort_values(["member_number", "co", "confirmation_number"], kind="mergesort")
    lo_ = CFG["loyalty"]
    nights_by = out.groupby("member_number")["nights"].sum()
    # Recompute every member's chain. Tier moves up when the nights of the calendar year to date reach a higher
    # threshold (UPGRADE). On 1 January the tier is reviewed against the nights of the year that ended: SILVER and
    # above get a DOWNGRADE (lower qualifying tier) or RETAINED. Each event is dated at least 1 day after the last one.
    join_by = mj.set_index("member_number")["jd"].to_dict()
    out_year = out["co"].to_numpy().astype("datetime64[D]").astype("datetime64[Y]").astype(int) + 1970
    stays_of = {}
    for m_, c_, k_, n_, e_, y_ in zip(out["member_number"], out["co"], out["confirmation_number"], out["nights"], out["eur"], out_year):
        stays_of.setdefault(m_, []).append((int(c_), k_, int(n_), float(e_), int(y_)))
    reviews = []
    y_ = lo_["review_first_year"]
    while day(f"{y_ + 1}-01-01") <= ASOF:
        reviews.append((y_, day(f"{y_ + 1}-01-01")))
        y_ += 1
    exp_rows, per_stay, final_tier = [], {}, {}
    for m_, jd_ in join_by.items():
        sts = stays_of.get(m_, [])
        by_year = {}
        for c_, k_, n_, e_, y_ in sts:
            by_year[y_] = by_year.get(y_, 0) + n_
        t_, cum_sp, ytd = 0, 0, {}
        evs = [("NEW_MEMBER", "", "CLASSIC", jd_, 0)]
        items = [(c_, 1, k_, (n_, e_, y_)) for c_, k_, n_, e_, y_ in sts] + [(rd, 0, "", y_) for y_, rd in reviews if jd_ < rd]
        items.sort(key=lambda x: (x[0], x[1], x[2]))
        for dt_, kind_, key_, obj in items:
            if kind_ == 0:
                q_ = int(tier_index(np.array([by_year.get(obj, 0)]))[0])
                if t_ >= 1:
                    if q_ < t_:
                        evs.append(("DOWNGRADE", TIERS[t_], TIERS[q_], max(dt_, evs[-1][3] + 1), cum_sp))
                        t_ = q_
                    else:
                        evs.append(("RETAINED", TIERS[t_], TIERS[t_], max(dt_, evs[-1][3] + 1), cum_sp))
            else:
                n_, e_, y_ = obj
                sp_ = n_ * lo_["status_rate"][TIERS[t_]] + int(np.floor(e_ * lo_["spend_status_bonus"] + 1e-9))
                rp_ = int(np.floor(e_ * lo_["reward_rate"][TIERS[t_]] / 10 + 1e-9))
                per_stay[key_] = (t_, sp_, rp_)
                cum_sp += sp_
                ytd[y_] = ytd.get(y_, 0) + n_
                q_ = int(tier_index(np.array([ytd[y_]]))[0])
                if q_ > t_:
                    evs.append(("UPGRADE", TIERS[t_], TIERS[q_], max(dt_, evs[-1][3] + 1), cum_sp))
                    t_ = q_
        final_tier[m_] = TIERS[t_]
        for kind_, prev_, new_, ed_, sp_ in evs:
            exp_rows.append((m_, kind_, prev_, new_, ed_, sp_))
    out["tb"] = out["confirmation_number"].map({k: v[0] for k, v in per_stay.items()})
    out["sp"] = out["confirmation_number"].map({k: v[1] for k, v in per_stay.items()})
    out["rp"] = out["confirmation_number"].map({k: v[2] for k, v in per_stay.items()})
    rep.check("L06", "13", "lifetime_nights equals the nights of the member's CHECKED_OUT stays", mj["member_number"].map(nights_by).fillna(0).astype(int).to_numpy() != mj["ln"].to_numpy(), mj["member_number"])
    rep.check("L07", "14", "current_tier equals the tier of the recomputed chain after the last review",
              mj["member_number"].map(final_tier).to_numpy() != mj["current_tier"].to_numpy(), mj["member_number"])
    ptx = pt.assign(sp=pt["status_points"].astype(int), rp=pt["reward_points"].astype(int), td=days(pt["transaction_date"]))
    sums = ptx.groupby("member_number")[["sp", "rp"]].sum()
    rep.check("L08", "13", "lifetime_status_points and current_reward_points equal the sum of the member's transactions",
              (mj["member_number"].map(sums["sp"]).fillna(0).astype(int).to_numpy() != mj["lsp"].to_numpy()) | (mj["member_number"].map(sums["rp"]).fillna(0).astype(int).to_numpy() != mj["crp"].to_numpy()), mj["member_number"])
    # points transactions
    stay_t = ptx[ptx["transaction_type"] == "STAY"].merge(out[["confirmation_number", "member_number", "co", "sp", "rp", "tb", "property_code"]], on="confirmation_number", how="left", suffixes=("", "_s"))
    rep.check("L09", "16", "STAY points only for CHECKED_OUT member stays, one per stay, member and property match",
              stay_t["co"].isna().to_numpy() | stay_t.duplicated("confirmation_number").to_numpy() | (stay_t["member_number"] != stay_t["member_number_s"]).to_numpy() | (stay_t["property_code"] != stay_t["property_code_s"]).to_numpy(), stay_t["transaction_id"])
    early_flag = stay_t["has_early_points"].to_numpy() if mode == "raw" else np.zeros(len(stay_t), bool)
    dly = stay_t["td"] - stay_t["co"]
    rep.check("L10", "16", "STAY points are dated 1 to 7 days after departure and not after the as-of date", ~early_flag & ((dly < lo_["stay_points_delay_days"][0]) | (dly > lo_["stay_points_delay_days"][1]) | (stay_t["td"] > ASOF)), stay_t["transaction_id"])
    rep.check("L11", "", "STAY points and tier_at_earn follow the formula", ((stay_t["sp"] != stay_t["sp_s"]) | (stay_t["rp"] != stay_t["rp_s"]) | (stay_t["tier_at_earn"] != np.array(TIERS)[stay_t["tb"].fillna(0).astype(int).to_numpy()])).to_numpy() & ~stay_t["co"].isna().to_numpy(), stay_t["transaction_id"])
    missing = out[(out["co"] + lo_["stay_points_delay_days"][1] <= ASOF) & ~out["confirmation_number"].isin(stay_t["confirmation_number"])]
    rep.check("L12", "16", "every member stay that left 7 or more days before the as-of date has STAY points", len(missing))
    extra = ptx[ptx["transaction_type"] != "STAY"].merge(out[["confirmation_number", "member_number", "co", "property_code"]], on="confirmation_number", how="left", suffixes=("", "_s"))
    xd = extra["td"] - extra["co"]
    rep.check("L13", "16", "DINING, PARTNER, SHOPPING points belong to a CHECKED_OUT member stay, 1 to 30 days after departure",
              extra["co"].isna().to_numpy() | (extra["member_number"] != extra["member_number_s"]).to_numpy() | (xd < 1) | (xd > lo_["extra_txn_delay_days"][1]) | (extra["td"] > ASOF), extra["transaction_id"])
    # tier history, recomputed from the stays
    thx = th.assign(ed=days(th["effective_date"]), sp=th["status_points_at_change"].astype(int)).sort_values(["member_number", "ed", "history_id"], kind="mergesort")
    first = thx.groupby("member_number").head(1)
    rep.check("L14", "14", "every member's history starts with one NEW_MEMBER on the join date at CLASSIC with 0 points",
              int((~me["member_number"].isin(first["member_number"]).to_numpy()).sum())
              + int(((first["change_type"] != "NEW_MEMBER") | (first["previous_tier"] != "") | (first["new_tier"] != "CLASSIC") | (first["sp"] != 0)
                     | (first["ed"].to_numpy() != first["member_number"].map(jd).to_numpy())).sum())
              + int((thx["change_type"].eq("NEW_MEMBER").groupby(thx["member_number"]).sum() != 1).sum()))
    prev_new = thx.groupby("member_number")["new_tier"].shift()
    chain_bad = prev_new.notna() & (thx["previous_tier"] != prev_new)
    rep.check("L15", "14", "no broken chain: previous_tier equals the last new_tier", chain_bad.to_numpy(), thx["history_id"])
    last = thx.groupby("member_number").tail(1).set_index("member_number")["new_tier"]
    rep.check("L16", "14", "last new_tier equals current_tier", mj["member_number"].map(last).to_numpy() != mj["current_tier"].to_numpy(), mj["member_number"])
    rep.check("L17", "14", "no event before the join date or after the as-of date, change types allowed", int((thx["ed"] < thx["member_number"].map(jd)).sum()) + int((thx["ed"] > ASOF).sum()) + int((~thx["change_type"].isin(["NEW_MEMBER", "UPGRADE", "DOWNGRADE", "RETAINED"])).sum()))
    exp_ev = pd.DataFrame(exp_rows, columns=["member_number", "change_type", "previous_tier", "new_tier", "ed", "sp"])
    keys = ["member_number", "change_type", "previous_tier", "new_tier", "ed", "sp"]
    cmp = exp_ev.merge(thx[keys], how="outer", on=keys, indicator=True)
    rep.check("L18", "14", "tier history equals the events recomputed from the stays (NEW_MEMBER, UPGRADE, DOWNGRADE, RETAINED)", int((cmp["_merge"] != "both").sum()))
    nxt = thx.groupby("member_number")["ed"].shift()
    rep.check("L19", "14", "events of a member are dated strictly one after the other (latest event is unambiguous)", (nxt.notna() & (thx["ed"] <= nxt)).to_numpy(), thx["history_id"])
    rank_ = {t_: i for i, t_ in enumerate(TIERS)}
    pr_ = thx["previous_tier"].map(rank_)
    nw_ = thx["new_tier"].map(rank_)
    kind_bad = ((thx["change_type"] == "UPGRADE") & ~(nw_ > pr_)) | ((thx["change_type"] == "DOWNGRADE") & ~(nw_ < pr_)) | ((thx["change_type"] == "RETAINED") & ~((nw_ == pr_) & (pr_ >= 1)))
    rep.check("L20", "14", "UPGRADE goes up, DOWNGRADE goes down, RETAINED stays and only from SILVER", kind_bad.to_numpy(), thx["history_id"])
    rep.check("L21", "14", "all four change types occur", int(len({"NEW_MEMBER", "UPGRADE", "DOWNGRADE", "RETAINED"} - set(thx["change_type"]))))

    # ---- guest rules ----
    s2 = pd.DataFrame({"g": r["guest_profile_id"].to_numpy(), "ci": ci, "co": co, "id": rid})[np.isin(st, NON_CANCELLED) & ~m8].sort_values(["g", "ci"], kind="mergesort")
    cm = s2.groupby("g")["co"].cummax()
    prevmax = cm.groupby(s2["g"]).shift()
    rep.check("H01", "12", "no guest has two overlapping stays", (s2["ci"] < prevmax).fillna(False).to_numpy(), s2["id"].to_numpy())
    mm = CFG["messiness"]
    fpairs = {(x.split()[0], x.split()[1] if len(x.split()) > 1 else x.split()[0]) for x in mm["fake_names"]}
    in_fake = np.array([(a, b) in fpairs for a, b in zip(gu["first_name"], gu["last_name"])])
    rep.check("H02", "", "guest message flags agree with the values (M1 to M5)",
              int((gu["has_missing_phone"] != (gu["phone"] == "")).sum()) + int((gu["has_missing_address"] != (gu["address"] == "")).sum())
              + int((gu["has_invalid_email"] != gu["email"].isin(mm["dummy_emails"])).sum())
              + int((gu["has_invalid_name"].to_numpy() != in_fake).sum()))
    # ---- channels and loyalty distribution (defect 17 and the tier goal) ----
    share = pd.Series(ch_sold).value_counts(normalize=True)
    allowed = set(CFG["channels"]["share"])
    rep.check("X01", "17", "every channel of the design is present with at least 1.5%, no other channel, shares add up to 100%",
              int(len(allowed - set(share.index))) + int(len(set(share.index) - allowed)) + int((share < 0.015).sum()) + int(abs(share.sum() - 1) > 1e-9))
    tier_share = pd.Series(mj["current_tier"]).value_counts(normalize=True)
    rep.check("X02", "13", "all five loyalty tiers present, each at least 0.2% of members", int(len(set(TIERS) - set(tier_share.index))) + int((tier_share < 0.002).sum()))

    prof = dict(r=r, occ_p=occ_p, sold_p=sold_p, avail_p=avail_p, prop=prop, share=share, tier_share=tier_share, mj=mj, brand=brand, nights=nights, fx=fx)
    rep.profile = prof

    # ---- targets ----
    tg = CFG["targets"]
    yrs = (D0 + np.arange(ND)).astype("datetime64[D]").astype("datetime64[Y]").astype(int) + 1970
    mon = (D0 + np.arange(ND)).astype("datetime64[D]").astype("datetime64[M]").astype(int)
    bad_year = 0
    for y in np.unique(yrs):
        m = yrs == y
        occ = sold_p[:, m].sum() / max(avail_p[:, m].sum(), 1)
        bad_year += int(abs(occ - tg["group_occupancy"][int(y)]) > tg["occupancy_year_tolerance"])
    rep.check("T01", "", "group occupancy per year within its target (2022 recovery, then growth)", bad_year)
    q = (mon % 12) // 3
    m1, m4 = (yrs == 2022) & (q == 0), (yrs == 2022) & (q == 3)
    occ_q1_22 = sold_p[:, m1].sum() / avail_p[:, m1].sum()
    occ_q4_22 = sold_p[:, m4].sum() / avail_p[:, m4].sum()
    rep.check("T07", "", "2022 first quarter occupancy is below the fourth quarter (recovery)", int(occ_q1_22 >= occ_q4_22))
    bad_m = 0
    for mo_ in np.unique(mon):
        m = mon == mo_
        occ = sold_p[:, m].sum() / max(avail_p[:, m].sum(), 1)
        bad_m += int(occ < tg["month_occupancy_min"] or occ > tg["month_occupancy_max"])
    rep.check("T02", "", "group occupancy per month between 50% and 85%", bad_m)
    rev = room.groupby("confirmation_number")["ae"].sum()
    srow = r[np.isin(st, SOLD) & (nights > 0)]
    adr_bad = 0
    sbrand = brand[np.isin(st, SOLD) & (nights > 0)]
    sdate = pd.to_datetime(srow["check_in_date"])
    srev = srow["confirmation_number"].map(rev).to_numpy()
    snights = srow["nights"].to_numpy()
    syear = sdate.dt.year.to_numpy()
    sq = (sdate.dt.month.to_numpy() - 1) // 3
    for b_, (lo2, hi2) in tg["adr_eur"].items():
        for y in (2022, 2023, 2024):
            sel_ = (sbrand == b_) & (syear == y)
            adr = srev[sel_].sum() / max(snights[sel_].sum(), 1)
            adr_bad += int(not (lo2 <= adr <= hi2))
    rep.check("T03", "", "ADR in EUR per brand inside the target band in every year", adr_bad)
    adr_y = {y: srev[syear == y].sum() / snights[syear == y].sum() for y in (2022, 2023, 2024)}
    g_bad = 0
    for y in (2023, 2024):
        g_bad += int(abs(adr_y[y] / adr_y[y - 1] - 1 - tg["adr_growth"][y]) > tg["adr_growth_tolerance"])
    rep.check("T05", "", "group ADR growth 2023 (+10%) and 2024 (+4%) within tolerance", g_bad)
    q_adr = [srev[(syear == 2022) & (sq == k)].sum() / snights[(syear == 2022) & (sq == k)].sum() for k in range(4)]
    rep.check("T06", "", "2022 ADR starts lower in the first quarter and recovers (Q1 < Q2 < Q4)", int(not (q_adr[0] < q_adr[1] and q_adr[0] < q_adr[3])))
    rep.check("T04", "", "reservation count near the target", int(abs(n_res - tg["reservations_approx"]) > tg["reservations_approx"] * tg["reservations_tolerance"]))

    # ---- raw mode: the injections ----
    if mode == "raw":
        n = n_res
        n6 = int(n * mm["duplicate_reservation_pct"])
        n1 = n + n6
        rep.check("I06", "M6", f"duplicate reservations: exactly {n6}", int(m6.sum() != n6))
        # each duplicate is a copy of the row with the previous number
        d = rawr[m6]
        base = rawr.set_index("confirmation_number")
        prev = (d["confirmation_number"].astype("int64") - 1).astype(str)
        cols = ["property_code", "guest_profile_id", "check_in_date", "check_out_date", "booking_status", "rate_code", "room_number", "nights", "total_cost"]
        cp = base.reindex(prev)[cols].reset_index(drop=True)
        rep.check("I06b", "M6", "every duplicate copies the row with number-1", int(((cp.to_numpy() != d[cols].reset_index(drop=True).to_numpy()) | cp.isna().to_numpy()).any(axis=1).sum()))
        rep.check("I07", "M7", f"test records: exactly {int(n1 * mm['test_record_pct'])}, all with a test rate code",
                  int(m7.sum() != int(n1 * mm["test_record_pct"])) + int((~r.loc[m7, "rate_code"].isin(mm["test_rate_codes"])).sum()) + int(r.loc[~m7, "rate_code"].isin(mm["test_rate_codes"]).sum()))
        rep.check("I08", "M8", f"invalid date sequences: exactly {int(n1 * mm['invalid_date_sequence_pct'])}", int(m8.sum() != int(n1 * mm["invalid_date_sequence_pct"])))
        ro = rawr[keep]
        d8 = days(ro["check_out_date"])[m8] - days(ro["check_in_date"])[m8]
        rep.check("I08b", "M8", "invalid dates are exactly -1 day, and only flagged rows have check_out <= check_in", int((d8 != -1).sum()) + int(((days(ro["check_out_date"]) <= days(ro["check_in_date"])) & ~m8).sum()))
        no_row = ~ro["confirmation_number"].isin(ca["confirmation_number"]).to_numpy()
        rep.check("I11", "M11", f"wrongly cancelled stays: exactly {int(n1 * mm['wrong_cancel_pct'])}, CANCELLED, flagged, no cancellation row, with folio",
                  int(m11.sum() != int(n1 * mm["wrong_cancel_pct"])) + int((ro["booking_status"].to_numpy()[m11] != "CANCELLED").sum()) + int((~no_row[m11]).sum())
                  + int((no_row & (ro["booking_status"].to_numpy() == "CANCELLED")).sum() - m11.sum()))
        n10 = int(len(av) * mm["impossible_occupancy_pct"])
        m10_all = (av["rooms_available"].astype(int) == -1).to_numpy()
        rep.check("I10", "M10", f"impossible occupancy rows: exactly {n10}, ooo_rooms above total_rooms, rooms_available -1",
                  int(m10_all.sum() != n10) + int((av["ooo_rooms"].astype(int)[m10_all] <= av["total_rooms"].astype(int)[m10_all]).sum()))
        n_stay = int((ptx["transaction_type"] == "STAY").sum())
        n9 = int(n_stay * mm["early_points_pct"])
        flagged = stay_t["has_early_points"].to_numpy()
        rep.check("I09", "M9", f"early points: exactly {n9} STAY transactions, flagged, dated before departure",
                  int(flagged.sum() != n9) + int((flagged & ((stay_t["td"] >= stay_t["co"]).to_numpy())).sum()) + int((~flagged & (stay_t["td"] < stay_t["co"]).to_numpy()).sum()))
        sets = [m6, m7, m8, m11]
        overlap = 0
        ids6 = set(rawr.loc[m6, "confirmation_number"].astype("int64") - 1)
        src_flagged = ro.loc[m7 | m8 | m11, "confirmation_number"].astype("int64")
        overlap = len(ids6 & set(src_flagged))
        rep.check("I00", "", "injection sets M6 sources, M7, M8, M11 are disjoint", overlap + int((m7 & m8).sum() + (m7 & m11).sum() + (m8 & m11).sum()))
    return rep


def profile(rep: Report, label: str):
    p = rep.profile
    r = p["r"]
    print(f"\nProfile ({label}): reservations {len(r):,}")
    print("  status:", r["booking_status"].value_counts(normalize=True).round(4).to_dict())
    print("  channel share:", (p["share"] * 100).round(2).to_dict(), "sum", round(p["share"].sum() * 100, 6))
    print("  loyalty tier share of members:", (p["tier_share"] * 100).round(2).to_dict())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("which", nargs="?", choices=["clean", "raw", "both"], default="both")
    ap.add_argument("--dir", default=None)
    args = ap.parse_args()
    jobs = []
    if args.which in ("clean", "both"):
        jobs.append(("clean", Path(args.dir) if args.dir and args.which == "clean" else ROOT / "data" / "clean_v2"))
    if args.which in ("raw", "both"):
        jobs.append(("raw", Path(args.dir) if args.dir and args.which == "raw" else ROOT / "data" / "raw_v2"))
    ok = True
    for mode, folder in jobs:
        print(f"\nLoading {mode} data from {folder} ...")
        rep = run(load(folder), mode)
        ok &= rep.show(f"=== {mode} ({folder}) ===")
        profile(rep, mode)
    print("\nRESULT:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
