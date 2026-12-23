"""
AVENOIREL Data Generator, raw-v2
================================
Generates a hotel dataset that is correct as hotel data: real room inventory, out of order rooms first,
stays allocated against the remaining rooms, prices in EUR, status as of 2024-12-31.
Produces clean CSVs first, then injects the deliberate messiness M6 to M11 into the raw copy.

Output (raw-v1 in data/clean and data/raw is never touched):
    data/clean_v2/   clean data (ground truth)
    data/raw_v2/     messy data (what dbt will process)
    data/generation_report_v2.json   numbers of the run, M10 report, checksums

Usage:
    python scripts/generate_data_v2.py                 # full dataset
    python scripts/generate_data_v2.py --max-properties 4 --out-root <folder>   # quick test run

The same seed gives identical files on any machine: no timezone dependent calls, no set or hash order,
all randomness from random.Random and numpy default_rng, LF line endings.
"""

import argparse
import hashlib
import json
import math
import random
import sys
import time
import unicodedata
from bisect import bisect_right
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from faker import Faker

ROOT = Path(__file__).resolve().parent.parent
SEEDS = ROOT / "dags" / "dbt" / "seeds"
TABLE_ORDER = ["properties", "room_types", "guests", "avenir_members", "reservations", "folios",
               "cancellations", "room_availability", "avenir_points_transactions", "avenir_tier_history"]


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ------------------------------------------------------------------------------------------------
# Calendar helpers. A day is an integer: 0 = 2022-01-01. Negative values are bookings made before 2022.
# ------------------------------------------------------------------------------------------------

EPOCH = date(2022, 1, 1)
ISO_MIN, ISO_MAX = -500, 1500
ISO = [(EPOCH + timedelta(days=i)).isoformat() for i in range(ISO_MIN, ISO_MAX)]


def iso(d: int) -> str:
    return ISO[d - ISO_MIN]


def day_of(text: str) -> int:
    return (date.fromisoformat(text) - EPOCH).days


class Cfg:
    def __init__(self, path):
        c = yaml.safe_load(open(path, encoding="utf-8"))
        self.c = c
        self.seed = c["seed"]
        self.asof = day_of(c["as_of_date"])               # 1095
        self.nd = day_of(c["data_end_date"]) + 1          # 1096 calendar nights
        assert day_of(c["data_start_date"]) == 0
        self.horizon = c["future_horizon_days"]
        self.fx = c["fx_to_eur"]
        self.span = self.nd + self.horizon + 10
        days = [EPOCH + timedelta(days=i) for i in range(self.span)]
        self.month = [d.month - 1 for d in days]
        self.dow = [d.weekday() for d in days]
        self.year = [min(d.year, 2024) for d in days]


# ------------------------------------------------------------------------------------------------
# Properties, room types
# ------------------------------------------------------------------------------------------------

class RoomType:
    pass


class Prop:
    pass


def largest_remainder(total, shares, minimum=1):
    raw = [s * total for s in shares]
    base = [max(minimum, int(x)) for x in raw]
    while sum(base) > total:
        i = max((j for j in range(len(base)) if base[j] > minimum), key=lambda j: (base[j] - raw[j], -j))
        base[i] -= 1
    order = sorted(range(len(base)), key=lambda j: (-(raw[j] - int(raw[j])), j))
    k = 0
    while sum(base) < total:
        base[order[k % len(order)]] += 1
        k += 1
    return base


def build_properties(cfg: Cfg, R: random.Random, max_properties=None):
    c = cfg.c
    ctry = {x["code"]: x for x in c["countries"]}
    codes = [x["code"] for x in c["countries"]]
    props = []
    for brand in c["brands"]:
        counter = {}
        for i in range(brand["property_count"]):
            cc = codes[i % len(codes)]
            counter[cc] = counter.get(cc, 0) + 1
            n = counter[cc]
            city = ctry[cc]["cities"][(n - 1) % len(ctry[cc]["cities"])]
            rooms = int(R.gauss(brand["avg_rooms"], brand["avg_rooms"] * 0.15))
            rooms = max(len(brand["room_types"]) * 2, min(80, rooms))
            p = Prop()
            p.code = f"{brand['code']}-{cc}-{n:03d}"
            p.name = f"{brand['name']} {city}"
            p.brand, p.brand_cfg, p.country, p.city = brand["code"], brand, cc, city
            p.currency = ctry[cc]["currency"]
            p.country_pf = ctry[cc]["price_factor"]
            p.rooms = rooms
            props.append(p)
    if max_properties:
        # keep the brand mix in a quick test run: every k-th property
        step = max(1, len(props) // max_properties)
        props = props[::step][:max_properties]
    for p in props:
        b = p.brand_cfg
        counts = largest_remainder(p.rooms, [t["share"] for t in b["room_types"]])
        p.rooms = sum(counts)
        p.types = []
        k = 1
        weights = []
        for t, cnt in zip(b["room_types"], counts):
            rt = RoomType()
            rt.code, rt.count, rt.share, rt.mult = t["code"], cnt, t["share"], t["price_mult"]
            rt.id = f"{p.code}-{t['code']}"
            rt.rank = c["room_type_rank"].get(t["code"], 0)
            rt.accessible = t["code"] in c["accessible_codes"]
            rt.maxocc = 2 if ("TWI" in t["code"] or "DBL" in t["code"] or t["code"] == "STD") else 3
            rt.first_k = k
            k += cnt
            p.types.append(rt)
            weights.append(t["share"] * (0.6 if rt.accessible else 1.0))
        p.type_cum = list(np.cumsum(weights))
        # upgrade targets: strictly higher rank, never accessible, nearest rank first
        for i, rt in enumerate(p.types):
            rt.up = []
            if not rt.accessible:
                ups = [j for j, o in enumerate(p.types) if o.rank > rt.rank and not o.accessible]
                rt.up = sorted(ups, key=lambda j: (p.types[j].rank, j))
        norm = sum(t["share"] * t["price_mult"] for t in b["room_types"])
        for rt in p.types:
            rt.pm = rt.mult / norm
    return props


def room_number(k: int, per_floor: int) -> str:
    return str(((k - 1) // per_floor + 1) * 100 + (k - 1) % per_floor + 1)


# ------------------------------------------------------------------------------------------------
# Demand model: target occupancy per property and night, price factors
# ------------------------------------------------------------------------------------------------

def norm_mean1(x):
    x = np.asarray(x, dtype=float)
    return x / x.mean()


def build_demand(cfg: Cfg, props, nprng):
    c = cfg.c
    oc = c["occupancy"]
    span = cfg.span
    season = {k: norm_mean1(v) for k, v in c["season"].items()}
    month = np.array(cfg.month)
    dow = np.array(cfg.dow)
    year = np.array(cfg.year)
    tr = c["trend"]
    amp = c["season_occupancy_amplitude"]
    day_noise = nprng.normal(1.0, oc["day_sd"], span)
    # fixed random shape per year and month: growth is not the same in every month
    mnoise = {y: 1.0 + nprng.normal(0.0, tr["month_noise_sd"], 12) for y in (2022, 2023, 2024)}
    mn = np.array([mnoise[int(y)][m] for y, m in zip(year, month)])
    rec_occ = np.array(tr["recovery_occupancy"])[month]
    rec_price = np.array(tr["recovery_price"])[month]
    for p in props:
        s = season.get(p.country, season["default"])
        s_occ = norm_mean1(1.0 + amp * (s - 1.0))
        w = norm_mean1(p.brand_cfg["weekday"])
        pf = nprng.normal(1.0, oc["property_sd"])
        noise = nprng.normal(1.0, oc["night_sd"], span)
        depth = tr["recovery_depth"]["brand"][p.brand] * tr["recovery_depth"]["country"][p.country]
        y22 = year == 2022
        occ_year = np.where(y22, 1.0 + rec_occ * depth, 1.0)
        price_year = np.where(y22, 1.0 + rec_price * depth, 1.0)
        cum = {2022: 1.0}
        for y in (2023, 2024):
            cum[y] = cum[y - 1] * tr["price_growth_brand"][y][p.brand] * tr["price_growth_country"][y][p.country]
            m_ = year == y
            occ_year = np.where(m_, tr["occupancy_brand"][y][p.brand] * tr["occupancy_country"][y][p.country], occ_year)
            price_year = np.where(m_, cum[y], price_year)
        p.t_raw = p.brand_cfg["occupancy_base"] * s_occ[month] * w[dow] * occ_year * pf * day_noise * noise
        p.price_fac = (s[month] ** c["price_season_power"]) * (w[dow] ** c["price_weekday_power"])
        p.price_fac = p.price_fac / p.price_fac[: cfg.nd].mean() * price_year * mn
        p.adr_base = p.brand_cfg["base_adr_eur"] * p.country_pf * nprng.normal(1.0, 0.03)
    # calibrate one scale factor per year so that the capacity weighted mean target hits the group target of that year
    weights = np.array([p.rooms for p in props], dtype=float)
    mat = np.array([p.t_raw for p in props])
    kyear = {}
    for y, tgt in c["targets"]["group_occupancy"].items():
        cols = (year == int(y)) & (np.arange(span) < cfg.nd)
        want = tgt / oc["fill_efficiency"]
        lo, hi = 0.2, 3.0
        for _ in range(60):
            mid = (lo + hi) / 2
            mean = (np.minimum(mat[:, cols] * mid, oc["max_target"]).mean(axis=1) * weights).sum() / weights.sum()
            lo, hi = (mid, hi) if mean < want else (lo, mid)
        kyear[int(y)] = (lo + hi) / 2
    kvec = np.array([kyear[int(y)] for y in year])      # the 2025 horizon days use the 2024 scale
    for p in props:
        p.target = np.minimum(p.t_raw * kvec, oc["max_target"])
    return kyear


# ------------------------------------------------------------------------------------------------
# Booking draws
# ------------------------------------------------------------------------------------------------

class Booking:
    __slots__ = ("p", "d", "lead", "n", "channel", "rate", "flex", "bb", "cancelled", "noshow", "bt", "adults",
                 "children", "eur", "nightly", "total", "agent", "tars", "gds", "cancel_off", "reason", "at",
                 "room", "future", "status", "conf", "guest", "bd", "co", "member")


def make_rate_tables(cfg: Cfg):
    seed = pd.read_csv(SEEDS / "rate_codes.csv", dtype=str)
    c = cfg.c
    seed = seed[~seed["rate_category"].isin(c["channels"]["excluded_categories"])]
    rt = c["rates"]
    by_channel = {}
    for row in seed.itertuples():
        bb = row.includes_breakfast == "true"
        w = rt["flex_weight"][row.rate_flexibility] * (rt["breakfast_weight"] if bb else 1.0)
        if row.rate_category == "PROMOTIONAL":
            w *= rt["promo_weight"]
        by_channel.setdefault(row.rate_channel, []).append((row.rate_code, row.rate_flexibility, bb, w))
    return by_channel


def make_cancel_reasons():
    seed = pd.read_csv(SEEDS / "cancellation_reasons.csv", dtype=str)
    out = {}
    for row in seed.itertuples():
        out.setdefault(row.reason_group, []).append(row.reason_code)
    return out


class Drawer:
    def __init__(self, cfg: Cfg, R: random.Random):
        self.cfg, self.R = cfg, R
        c = cfg.c
        self.ch = c["channels"]
        self.rates = make_rate_tables(cfg)
        self.reasons = make_cancel_reasons()
        self.channels = list(self.ch["share"])
        self.chcache = {}
        self.lead_default = self.ch["lead"]["default"]
        tot = sum(w for _, _, w in self.lead_default)
        self.pickup_cache = {}
        self.lead_total = tot

    def channel_cum(self, brand):
        if brand not in self.chcache:
            mod = self.ch["brand_modifier"].get(brand, {})
            w = [self.ch["share"][x] * mod.get(x, 1.0) for x in self.channels]
            self.chcache[brand] = list(np.cumsum(w))
        return self.chcache[brand]

    def pickup(self, lead_min):
        """Share of bookings made at least lead_min days ahead (default lead mix)."""
        if lead_min not in self.pickup_cache:
            s = 0.0
            for lo, hi, w in self.lead_default:
                s += w * max(0.0, (hi - max(lo, lead_min) + 1) / (hi - lo + 1))
            self.pickup_cache[lead_min] = s / self.lead_total
        return self.pickup_cache[lead_min]

    def draw_lead(self, channel, lead_min):
        R = self.R
        buckets = self.ch["lead"].get(channel, self.lead_default)
        if lead_min <= 0:
            tot = sum(w for _, _, w in buckets)
            x = R.random() * tot
            for lo, hi, w in buckets:
                x -= w
                if x <= 0:
                    return R.randint(lo, hi)
            return R.randint(buckets[-1][0], buckets[-1][1])
        usable = [(max(lo, lead_min), hi, w * (hi - max(lo, lead_min) + 1) / (hi - lo + 1)) for lo, hi, w in buckets if hi >= lead_min]
        if not usable:
            return lead_min
        tot = sum(w for _, _, w in usable)
        x = R.random() * tot
        for lo, hi, w in usable:
            x -= w
            if x <= 0:
                return R.randint(lo, hi)
        return R.randint(usable[-1][0], usable[-1][1])

    def draw(self, p: Prop, d: int, lead_min=0, force=None) -> Booking:
        R, c = self.R, self.cfg.c
        b = Booking()
        b.p, b.d, b.future, b.guest, b.member = p, d, d > self.cfg.asof, -1, ""
        cum = self.channel_cum(p.brand)
        b.channel = self.channels[bisect_right(cum, R.random() * cum[-1])]
        b.lead = self.draw_lead(b.channel, lead_min)
        brand = p.brand_cfg
        if b.channel in ("GROUP", "EVENT"):
            dist = self.ch["group_nights"]
        else:
            dist = brand["nights"]
        x, n = R.random() * sum(dist.values()), 1
        for k_, w in dist.items():
            x -= w
            n = k_
            if x <= 0:
                break
        b.noshow = force is None and R.random() < c["occupancy"]["no_show_prob"]
        if b.noshow:
            n = 1
        b.n = n
        # rate code: only codes whose conditions hold
        rt = c["rates"]
        cands = [(code, fl, bb, w) for code, fl, bb, w in self.rates[b.channel]
                 if (fl != "ADVANCE_SAVER" or b.lead >= rt["advance_min_lead"])
                 and (code != "HDEALS" or b.lead <= rt["hdeals_max_lead"])
                 and (code != "VPRX3" or n >= rt["vprx3_min_nights"])]
        tot = sum(w for *_, w in cands)
        x = R.random() * tot
        pick = cands[-1]
        for cand in cands:
            x -= cand[3]
            if x <= 0:
                pick = cand
                break
        b.rate, b.flex, b.bb = pick[0], pick[1], pick[2]
        cc = c["cancellation"]
        pc = min(0.6, cc["base_prob"][b.flex] * cc["channel_mult"].get(b.channel, 1.0))
        if force == "live":
            b.cancelled = False
        elif force == "cancel":
            b.cancelled = True
        else:
            b.cancelled = R.random() < pc
        if b.cancelled:
            b.noshow = False
            b.cancel_off = 0
            grp = "group" if b.channel in ("GROUP", "EVENT") else "default"
            wts = cc["reason_weights"][grp]
            xx, rg = R.random() * sum(wts.values()), None
            for g_, w in wts.items():
                xx -= w
                rg = g_
                if xx <= 0:
                    break
            codes = self.reasons[rg]
            b.reason = (codes[R.randrange(len(codes))], rg)
            horizon = b.lead if not b.future else min(b.lead, self.cfg.asof - (d - b.lead))
            b.cancel_off = int(horizon * R.betavariate(1.1, 1.6)) if horizon > 0 else 0
        else:
            b.reason = None
        # room type and party
        tcum = p.type_cum
        b.bt = bisect_right(tcum, R.random() * tcum[-1])
        b.bt = min(b.bt, len(p.types) - 1)
        mo = p.types[b.bt].maxocc
        if mo == 2:
            b.adults, b.children = R.choices([(1, 0), (2, 0), (1, 1)], weights=[45, 40, 15])[0]
        else:
            b.adults, b.children = R.choices([(1, 0), (2, 0), (1, 1), (2, 1), (1, 2)], weights=[30, 30, 10, 20, 10])[0]
        # price in EUR: room type, season and weekday of the nights, flexibility, channel, breakfast, promotion
        if d >= 0:
            pf = p.price_fac[d:d + n].mean()
        else:
            pf = float(np.mean([p.price_fac[x if x >= 0 else x % 7] for x in range(d, d + n)]))
        eur = p.adr_base * p.types[b.bt].pm * pf * rt["flex_mult"][b.flex] * self.ch["price_mult"][b.channel]
        if b.bb:
            eur += brand["breakfast_add_eur"]
        eur *= rt["promo_mult"].get(b.rate, 1.0) * R.gauss(1.0, 0.04)
        b.eur = eur
        fx = self.cfg.fx[p.currency]
        b.nightly = round(eur / fx, 2) if fx != 1.0 else round(eur, 2)
        b.total = round(b.nightly * n, 2)
        ta = self.ch["travel_agents"].get(b.channel)
        b.agent = ta[R.randrange(len(ta))] if ta else ""
        b.tars = f"{R.randint(1000000000, 9999999999)}@{p.code[-3:]}" if b.agent else ""
        b.gds = ""
        if b.channel in ("CORPORATE", "GROUP", "EVENT") and R.random() < 0.6:
            b.gds = "".join(R.choices("ABCDEFGHJKLMNPQRSTUVWXYZ0123456789", k=8))
        b.at, b.room, b.status, b.conf, b.bd, b.co = b.bt, "", "", "", d - b.lead, d + n
        return b


# ------------------------------------------------------------------------------------------------
# Allocation of stays against the room inventory
# ------------------------------------------------------------------------------------------------

def make_ooo(cfg: Cfg, p: Prop, R: random.Random):
    oc = cfg.c["occupancy"]
    pr, lg = oc["ooo_start_prob"], math.log(1 - oc["ooo_start_prob"])
    nd = cfg.nd
    for rt in p.types:
        rt.ooo = []
        rt.busy = [-10**6] * rt.count
        for _ in range(rt.count):
            arr = bytearray(nd + 16)
            d = int(math.log(1 - R.random()) / lg)
            while d < nd:
                ln = R.randint(1, oc["ooo_max_days"])
                arr[d:d + ln] = b"\x01" * ln
                d += ln + 1 + int(math.log(1 - R.random()) / lg)
            rt.ooo.append(arr)
        rt.ooo_count = np.sum([np.frombuffer(bytes(a[:nd]), dtype=np.uint8) for a in rt.ooo], axis=0).astype(np.int64)
    p.cap = sum(rt.count for rt in p.types) - sum(rt.ooo_count for rt in p.types)


def find_room(rt: RoomType, d: int, n: int) -> int:
    best, bu = -1, -10**9
    busy, ooo = rt.busy, rt.ooo
    for ri in range(rt.count):
        bu_ri = busy[ri]
        if bu_ri <= d and bu_ri > bu and (d + n <= 0 or ooo[ri].find(1, max(d, 0), d + n) == -1):
            best, bu = ri, bu_ri
    return best


def simulate_property(cfg: Cfg, p: Prop, drawer: Drawer, R: random.Random, out: list):
    oc = cfg.c["occupancy"]
    nd = cfg.nd
    per_floor = cfg.c["rooms_per_floor"]
    occupied = [0] * (nd + 8)
    types = p.types
    total_rooms = sum(rt.count for rt in types)
    alos = sum(k_ * w for k_, w in p.brand_cfg["nights"].items()) / sum(p.brand_cfg["nights"].values())

    def place(b, d):
        """Allocate a room for the booked stay. Returns True when a room was found."""
        n = b.n
        bt = types[b.bt]
        ri, at = -1, b.bt
        if not b.noshow and bt.up and R.random() < oc["voluntary_upgrade_prob"]:
            for j in bt.up:
                r_ = find_room(types[j], d, n)
                if r_ >= 0:
                    ri, at = r_, j
                    break
        if ri < 0:
            ri = find_room(bt, d, n)
            at = b.bt
        if ri < 0 and not b.noshow:
            for j in bt.up:
                r_ = find_room(types[j], d, n)
                if r_ >= 0:
                    ri, at = r_, j
                    break
        if ri < 0:
            return False
        rt = types[at]
        rt.busy[ri] = d + n
        for x in range(max(d, 0), min(d + n, nd)):
            occupied[x] += 1
        b.at = at
        b.room = "" if b.noshow else room_number(rt.first_k + ri, per_floor)
        out.append(b)
        return True

    # Stays that arrive in the last days of 2021 and are still in house in 2022. Arrivals follow the normal daily
    # rate (target occupancy x rooms / ALOS), only the stays that reach into 2022 are kept.
    for d in range(-cfg.c["warmup_days"], 0):
        n_arr = int(p.target[d % 7] * total_rooms / alos + R.random())
        for _ in range(n_arr):
            b = drawer.draw(p, d, force="live")
            if b.co > 0:
                place(b, d)
    for d in range(nd):
        target = int(p.target[d] * p.cap[d] + R.random())
        need = target - occupied[d]
        fails = 0
        while need > 0 and fails < 8:
            b = drawer.draw(p, d)
            if b.cancelled:
                out.append(b)
                continue
            if place(b, d):
                fails = 0
                need -= 1
            else:
                fails += 1
    # bookings made by the as-of date for arrivals after it, stay CONFIRMED
    for d in range(nd, nd + cfg.horizon):
        lead_min = d - cfg.asof
        arrivals = p.target[d] * total_rooms / alos
        n_live = int(arrivals * drawer.pickup(lead_min) + R.random())
        for _ in range(n_live):
            out.append(drawer.draw(p, d, lead_min=lead_min, force="live"))
        n_cx = int(n_live * cfg.c["cancellation"]["future_ratio"] + R.random())
        for _ in range(n_cx):
            out.append(drawer.draw(p, d, lead_min=lead_min, force="cancel"))


# ------------------------------------------------------------------------------------------------
# Guests
# ------------------------------------------------------------------------------------------------

def ascii_name(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return "".join(ch for ch in s.lower() if ch.isalnum())


def make_pools(cfg: Cfg):
    g = cfg.c["guests"]["name_pool"]
    fake = Faker(["en_GB", "fr_FR", "de_DE", "es_ES"])
    Faker.seed(cfg.seed)
    fake.seed_instance(cfg.seed)
    first = list(dict.fromkeys(fake.first_name() for _ in range(g["first"])))
    last = list(dict.fromkeys(fake.last_name() for _ in range(g["last"])))
    street = list(dict.fromkeys(fake.street_address().replace("\n", ", ") for _ in range(g["street"])))
    return first, last, street


def assign_guests(cfg: Cfg, R: random.Random, bookings: list, props_country: dict):
    gc = cfg.c["guests"]
    nc = [b for b in bookings if not b.cancelled]
    cx = [b for b in bookings if b.cancelled]
    S = len(nc)
    buckets = gc["stay_buckets"]
    tot_w = sum(w for _, _, w in buckets)
    ks = []
    s = 0
    while s < S:
        x = R.random() * tot_w
        lo, hi = buckets[-1][0], buckets[-1][1]
        for l_, h_, w in buckets:
            x -= w
            if x <= 0:
                lo, hi = l_, h_
                break
        k = R.randint(lo, hi)
        k = min(k, S - s)
        ks.append(k)
        s += k
    G = len(ks)
    for b_ in nc:
        b_.guest = -1
    n_mc = sum(1 for b_ in nc if b_.channel == "AVENIR_MEMBER")
    mp = sorted(gc["member_prob"].items())

    def member_prob(k):
        for lim, pr in mp:
            if k <= lim:
                return pr
        return mp[-1][1]

    is_member = [R.random() < member_prob(k) for k in ks]
    nat_i = R.choices(range(len(gc["nationalities"])), weights=gc["nationality_weights"], k=G)
    country_list = sorted(props_country.items())
    all_countries = [c_ for c_, n_ in country_list for _ in range(n_)]
    home = []
    for i in range(G):
        nat = gc["nationalities"][nat_i[i]]
        hc = gc["nationality_home"].get(nat)
        home.append(hc if hc and R.random() < 0.75 else all_countries[R.randrange(len(all_countries))])
    # stays are matched with guests in two phases. A guest keeps a sorted list of its stays, a new stay must not overlap.
    starts = [[] for _ in range(G)]
    ends = [[] for _ in range(G)]
    got = [0] * G

    def is_free(g, ci_, co_):
        st_ = starts[g]
        if not st_:
            return True
        k_ = bisect_right(st_, ci_)
        if k_ > 0 and ends[g][k_ - 1] > ci_:
            return False
        if k_ < len(st_) and st_[k_] < co_:
            return False
        return True

    def give(g, b_):
        b_.guest = g
        got[g] += 1
        k_ = bisect_right(starts[g], b_.d)
        starts[g].insert(k_, b_.d)
        ends[g].insert(k_, b_.co)

    accept = gc["home_country_accept"]
    freq = gc["frequent_min_stays"]
    # phase 1: frequent guests choose their stays first, mostly in their home country
    pool = {}
    for i, b_ in enumerate(nc):
        pool.setdefault((b_.p.country, b_.channel == "AVENIR_MEMBER"), []).append(i)
    countries = sorted({c_ for c_, _ in pool})
    mc_share = n_mc / max(S, 1)
    for g in range(G):
        if ks[g] < freq:
            continue
        for _ in range(ks[g]):
            for _try in range(60):
                cty = home[g] if R.random() > accept else countries[R.randrange(len(countries))]
                want_mc = is_member[g] and R.random() < mc_share
                lst = pool.get((cty, want_mc))
                if not lst:
                    lst = pool.get((countries[R.randrange(len(countries))], want_mc))
                if not lst:
                    continue
                j = R.randrange(len(lst))
                b_ = nc[lst[j]]
                if is_free(g, b_.d, b_.co):
                    lst[j] = lst[-1]
                    lst.pop()
                    give(g, b_)
                    break
    assigned = [b_.guest >= 0 for b_ in nc]
    # phase 2: everything else, in random order, guests with remaining quota
    member_slots = [i for i in range(G) if is_member[i] for _ in range(ks[i] - got[i])]
    other_slots = [i for i in range(G) if not is_member[i] for _ in range(ks[i] - got[i])]
    todo = [i for i in range(S) if not assigned[i]]
    n_mc2 = sum(1 for i in todo if nc[i].channel == "AVENIR_MEMBER")
    if len(todo) != len(member_slots) + len(other_slots):
        raise SystemExit(f"slot count mismatch: {len(todo)} stays, {len(member_slots) + len(other_slots)} slots")
    if n_mc2 > len(member_slots):
        raise SystemExit(f"not enough member slots: {n_mc2} > {len(member_slots)}")
    R.shuffle(member_slots)
    reserved = member_slots[:n_mc2]
    free = member_slots[n_mc2:] + other_slots
    R.shuffle(free)
    R.shuffle(todo)
    for i in todo:
        b = nc[i]
        lst = reserved if b.channel == "AVENIR_MEMBER" else free
        chosen = -1
        L = len(lst)
        for _ in range(40):
            j = R.randrange(L)
            if is_free(lst[j], b.d, b.co):
                chosen = j
                break
        if chosen < 0:
            start = R.randrange(L)
            for off in range(L):
                j = (start + off) % L
                if is_free(lst[j], b.d, b.co):
                    chosen = j
                    break
        if chosen < 0:
            raise SystemExit("guest assignment failed: no free guest for a stay")
        g = lst[chosen]
        lst[chosen] = lst[-1]
        lst.pop()
        give(g, b)
    # cancelled bookings: any guest, weighted by stay count; member channel needs a member
    pool_all = [i for i in range(G) for _ in range(ks[i])]
    pool_mem = [i for i in range(G) if is_member[i] for _ in range(ks[i])]
    for b in cx:
        pool = pool_mem if b.channel == "AVENIR_MEMBER" else pool_all
        b.guest = pool[R.randrange(len(pool))]
    return ks, is_member, nat_i, home


def tier_index(nights, mins):
    return int(np.searchsorted(mins, nights, side="right")) - 1


# ------------------------------------------------------------------------------------------------
# Main generation
# ------------------------------------------------------------------------------------------------

def write_csv(df: pd.DataFrame, path: Path):
    df.to_csv(path, index=False, lineterminator="\n", encoding="utf-8")


def md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def money(a):
    return [f"{x:.2f}" for x in a]


def generate(cfg: Cfg, max_properties=None):
    c = cfg.c
    R = random.Random(cfg.seed)
    nprng = np.random.default_rng(cfg.seed)
    t0 = time.time()
    props = build_properties(cfg, R, max_properties)
    log(f"properties {len(props)}, rooms {sum(p.rooms for p in props)}")
    kscale = build_demand(cfg, props, nprng)
    log("occupancy calibration scale per year " + str({y: round(v, 4) for y, v in kscale.items()}))
    drawer = Drawer(cfg, R)
    bookings = []
    for i, p in enumerate(props):
        make_ooo(cfg, p, R)
        simulate_property(cfg, p, drawer, R, bookings)
        if (i + 1) % 10 == 0 or i + 1 == len(props):
            log(f"  simulated {i + 1}/{len(props)} properties, {len(bookings):,} bookings")

    # ---- status and confirmation numbers ----
    asof = cfg.asof
    for b in bookings:
        if b.cancelled:
            b.status = "CANCELLED"
            if b.future and b.bd + b.cancel_off > asof:
                raise SystemExit("future cancellation after the as-of date")
        elif b.noshow:
            b.status = "NO_SHOW"
        elif b.d > asof:
            b.status = "CONFIRMED"
        elif b.co <= asof:
            b.status = "CHECKED_OUT"
        else:
            b.status = "CHECKED_IN"
    nums = R.sample(range(50_000_000, 500_000_000), len(bookings))
    for b, nn in zip(bookings, nums):
        b.conf = str(nn * 2)
    bookings.sort(key=lambda b: (b.d, b.p.code, b.conf))
    log(f"bookings {len(bookings):,}")

    # ---- guests and members ----
    props_country = {}
    for p in props:
        props_country[p.country] = props_country.get(p.country, 0) + 1
    ks, is_member, nat_i, home = assign_guests(cfg, R, bookings, props_country)
    G = len(ks)
    gc = c["guests"]
    first_b = [10**6] * G
    for b in bookings:
        if b.bd < first_b[b.guest]:
            first_b[b.guest] = b.bd
    log(f"guests {G:,}, members {sum(is_member):,}")
    first_pool, last_pool, street_pool = make_pools(cfg)
    mm = c["messiness"]
    dial = {"GBR": "44", "FRA": "33", "DEU": "49", "ESP": "34", "ITA": "39", "NLD": "31", "BEL": "32", "USA": "1",
            "CHN": "86", "JPN": "81", "KOR": "82", "IND": "91", "AUS": "61", "CAN": "1", "BRA": "55", "ARE": "971"}
    guests, members = [], []
    member_no = {}
    join = {}
    titles = R.choices(gc["titles"], weights=gc["title_weights"], k=G)
    for g in range(G):
        nat = gc["nationalities"][nat_i[g]]
        fn, ln = first_pool[R.randrange(len(first_pool))], last_pool[R.randrange(len(last_pool))]
        has_invalid_name = has_garbled = False
        if R.random() < mm["fake_names_pct"]:
            parts = mm["fake_names"][R.randrange(len(mm["fake_names"]))].split()
            fn, ln, has_invalid_name = parts[0], parts[1] if len(parts) > 1 else parts[0], True
        if not has_invalid_name and R.random() < mm["garbled_names_pct"]:
            parts = mm["garbled_names"][R.randrange(len(mm["garbled_names"]))].split()
            fn, ln, has_garbled = parts[0], parts[1] if len(parts) > 1 else parts[0], True
        has_invalid_email = R.random() < mm["dummy_email_pct"]
        if has_invalid_email:
            email = mm["dummy_emails"][R.randrange(len(mm["dummy_emails"]))]
        else:
            email = f"{ascii_name(fn)}.{ascii_name(ln)}{R.randint(1, 9999)}@{gc['email_domains'][R.randrange(len(gc['email_domains']))]}"
        miss_phone = R.random() < mm["missing_phone_pct"]
        phone = "" if miss_phone else f"+{dial[nat]} {R.randint(100, 999)} {R.randint(1000000, 9999999)}"
        miss_addr = R.random() < mm["missing_address_pct"]
        address = "" if miss_addr else f"{street_pool[R.randrange(len(street_pool))]}"
        if is_member[g]:
            jd = first_b[g] - R.randint(0, gc["member_join_days_before_first_booking"])
            created = jd - R.randint(0, gc["guest_created_days_before_join"])
            member_no[g] = f"ALL-{len(member_no) + 1:010d}"
            join[g] = jd
        else:
            created = first_b[g] - R.randint(0, gc["nonmember_created_days_before_first_booking"])
        guests.append({
            "guest_profile_id": f"GSTPRF-{g + 1:08d}", "title": titles[g], "first_name": fn, "last_name": ln,
            "email": email, "phone": phone, "address": address, "nationality_code": nat,
            "is_avenir_member": is_member[g], "has_invalid_name": has_invalid_name, "has_garbled_name": has_garbled,
            "has_invalid_email": has_invalid_email, "has_missing_phone": miss_phone, "has_missing_address": miss_addr,
            "created_at": iso(created)})
    for b in bookings:
        b.member = member_no.get(b.guest, "")

    # ---- reservations ----
    log("building reservations")
    res_rows = []
    per_floor = c["rooms_per_floor"]
    for b in bookings:
        p = b.p
        rt_at = p.types[b.at]
        rt_bk = p.types[b.bt]
        arrived = b.status in ("CHECKED_IN", "CHECKED_OUT")
        if b.status == "CHECKED_OUT" or b.status == "CHECKED_IN":
            h, mi = R.randint(14, 23), R.choice([0, 15, 30, 45])
            checkin_at = f"{iso(b.d)}T{h:02d}:{mi:02d}:00"
        else:
            checkin_at = ""
        res_rows.append({
            "confirmation_number": b.conf, "property_code": p.code,
            "guest_profile_id": f"GSTPRF-{b.guest + 1:08d}",
            "room_type_id": rt_at.id if arrived else rt_bk.id,
            "room_type_booked": rt_bk.code, "room_type_to_charge": rt_bk.code,
            "was_upgraded": bool(arrived and b.at != b.bt),
            "room_number": b.room if arrived else "",
            "rate_code": b.rate, "rate_channel": b.channel,
            "rate_flexibility": b.flex, "includes_breakfast": b.bb,
            "market_segment": c["channels"]["segment"][b.channel],
            "booking_date": iso(b.bd), "check_in_date": iso(b.d), "check_out_date": iso(b.co), "nights": b.n,
            "adults": b.adults, "children": b.children, "booking_status": b.status,
            "nightly_rate": b.nightly, "total_cost": b.total, "local_currency": p.currency,
            "travel_agent": b.agent, "tars_external_ref": b.tars, "gds_record_locator": b.gds,
            "is_direct_booking": b.agent == "", "member_number": b.member, "actual_checkin_at": checkin_at,
            "is_duplicate_reservation": False, "is_test_record": False, "has_invalid_date_sequence": False})
    reservations = pd.DataFrame(res_rows)
    # an upgraded stay was allocated to a higher room, make sure no stay lost its room number
    assert (reservations.loc[reservations.booking_status.isin(["CHECKED_IN", "CHECKED_OUT"]), "room_number"] != "").all()

    # ---- folios ----
    log("building folios")
    fx = cfg.fx
    fc = c["folios"]
    folios = []
    fid = 1
    for b, row in zip(bookings, res_rows):
        if b.status not in ("CHECKED_OUT", "CHECKED_IN", "NO_SHOW"):
            continue
        cur = b.p.currency
        f = fx[cur]
        method = R.choices(fc["payment_methods"], weights=fc["payment_weights"])[0]
        card = f"{R.randint(1000, 9999)}" if method in ("MasterCard", "Visa", "Amex") else ""
        payee = fc["payee_by_agent"].get(b.agent, "Guest")
        cdate = iso(b.co) if b.status == "CHECKED_OUT" else (iso(asof) if b.status == "CHECKED_IN" else iso(b.d))

        def line(num, ctype, desc, local, who):
            return {"folio_id": f"FOL-{fid:010d}", "confirmation_number": b.conf, "window_number": num,
                    "charge_type": ctype, "charge_description": desc, "amount_local": local, "currency_code": cur,
                    "amount_eur": round(local * f, 2), "payment_method": method, "card_last4": card, "payee": who,
                    "charge_date": cdate}
        folios.append(line(1, "ROOM", "Room Charge", b.total, payee))
        fid += 1
        if b.status == "NO_SHOW":
            continue
        if R.random() < fc["fb_prob"]:
            lo_, hi_ = b.p.brand_cfg["fb_per_night_eur"]
            amt = round(R.uniform(lo_, hi_) * b.n / f, 2)
            folios.append(line(2, "FB", R.choice(["Breakfast", "Restaurant", "Room Service", "Minibar"]), amt, "Guest"))
            fid += 1
        if R.random() < fc["other_prob"]:
            amt = round(R.uniform(*fc["other_eur"]) / f, 2)
            folios.append(line(3, "OTHER", R.choice(fc["other_descriptions"]), amt, "Guest"))
            fid += 1
    folios = pd.DataFrame(folios)

    # ---- cancellations ----
    log("building cancellations")
    canc = []
    cid = 1
    for b in bookings:
        if b.status == "CANCELLED":
            cd = b.bd + b.cancel_off
            code, grp = b.reason
        elif b.status == "NO_SHOW":
            cd, code, grp = b.d, "16", "NO_SHOW"
        else:
            continue
        dbc = b.d - cd
        win = "SAME_DAY" if dbc == 0 else "LAST_MINUTE" if dbc <= 3 else "SHORT" if dbc <= 14 else "MEDIUM" if dbc <= 30 else "ADVANCE"
        canc.append({"cancellation_id": f"CXL-{cid:010d}", "confirmation_number": b.conf, "cancellation_date": iso(cd),
                     "reason_code": code, "reason_group": grp, "days_before_checkin": dbc, "cancellation_window": win,
                     "revenue_at_risk": b.total, "currency_code": b.p.currency})
        cid += 1
    cancellations = pd.DataFrame(canc)

    # ---- loyalty: points, members, tier history, all derived from the stays ----
    log("building loyalty tables")
    lo = c["loyalty"]
    tiers = list(lo["tier_min_nights"])
    mins = np.array([lo["tier_min_nights"][t] for t in tiers])
    room_eur = {r["confirmation_number"]: r["amount_eur"] for r in folios.to_dict("records") if r["charge_type"] == "ROOM"} if len(folios) else {}
    stays_by_member = {}
    for b in bookings:
        if b.status == "CHECKED_OUT" and b.member:
            stays_by_member.setdefault(b.member, []).append(b)
    earn = {}
    history = []
    final_tier = {}
    hid = 1
    review_days = []
    y_ = lo["review_first_year"]
    while day_of(f"{y_ + 1}-01-01") <= asof:
        review_days.append((y_, day_of(f"{y_ + 1}-01-01")))
        y_ += 1
    year_of = {}
    for g in sorted(member_no):
        mno = member_no[g]
        stays = sorted(stays_by_member.get(mno, []), key=lambda x: (x.co, x.conf))
        nights_in_year = {}
        for b in stays:
            yr = int(iso(b.co)[:4])
            year_of[b.conf] = yr
            nights_in_year[yr] = nights_in_year.get(yr, 0) + b.n
        t, cum_sp, ytd = 0, 0, {}
        last = join[g]
        evs = [("NEW_MEMBER", "", "CLASSIC", join[g], 0)]

        def emit(kind, prev_t, new_t, natural, sp):
            nonlocal_last = max(natural, evs[-1][3] + 1)
            evs.append((kind, tiers[prev_t], tiers[new_t], nonlocal_last, sp))

        items = [(b.co, 1, b.conf, b) for b in stays]
        items += [(rd, 0, "", yr) for yr, rd in review_days if join[g] < rd]
        items.sort(key=lambda x: (x[0], x[1], x[2]))
        for date_, kind, _, obj in items:
            if kind == 0:
                q = tier_index(nights_in_year.get(obj, 0), mins)
                if t >= 1:
                    if q < t:
                        emit("DOWNGRADE", t, q, date_, cum_sp)
                        t = q
                    else:
                        emit("RETAINED", t, t, date_, cum_sp)
            else:
                b = obj
                eur = room_eur[b.conf]
                sp = b.n * lo["status_rate"][tiers[t]] + math.floor(eur * lo["spend_status_bonus"] + 1e-9)
                rp = math.floor(eur * lo["reward_rate"][tiers[t]] / 10 + 1e-9)
                earn[b.conf] = (tiers[t], sp, rp)
                cum_sp += sp
                yr = year_of[b.conf]
                ytd[yr] = ytd.get(yr, 0) + b.n
                q = tier_index(ytd[yr], mins)
                if q > t:
                    emit("UPGRADE", t, q, b.co, cum_sp)
                    t = q
        final_tier[mno] = tiers[t]
        for kind, prev, new, dt, sp in evs:
            history.append({"history_id": f"TH-{hid:010d}", "member_number": mno, "previous_tier": prev,
                            "new_tier": new, "change_type": kind, "effective_date": iso(dt),
                            "status_points_at_change": sp})
            hid += 1
    points = []
    tid = 1
    lifetime_sp, lifetime_rp, lifetime_n = {}, {}, {}
    co_of = {}
    d_lo, d_hi = lo["stay_points_delay_days"]
    for b in bookings:
        if b.status != "CHECKED_OUT" or not b.member:
            continue
        tier, sp, rp = earn[b.conf]
        lifetime_n[b.member] = lifetime_n.get(b.member, 0) + b.n
        pdate = b.co + R.randint(d_lo, d_hi)
        if pdate <= asof:
            points.append({"transaction_id": f"TXN-{tid:010d}", "member_number": b.member, "confirmation_number": b.conf,
                           "transaction_type": "STAY", "transaction_date": iso(pdate), "status_points": sp,
                           "reward_points": rp, "tier_at_earn": tier, "property_code": b.p.code, "has_early_points": False})
            co_of[tid] = b.co
            tid += 1
            lifetime_sp[b.member] = lifetime_sp.get(b.member, 0) + sp
            lifetime_rp[b.member] = lifetime_rp.get(b.member, 0) + rp
        if R.random() < lo["extra_txn_prob"]:
            edate = b.co + R.randint(*lo["extra_txn_delay_days"])
            typ = lo["extra_types"][R.randrange(len(lo["extra_types"]))]
            esp, erp = R.randint(10, 100), R.randint(5, 50)
            if edate <= asof:
                points.append({"transaction_id": f"TXN-{tid:010d}", "member_number": b.member, "confirmation_number": b.conf,
                               "transaction_type": typ, "transaction_date": iso(edate), "status_points": esp,
                               "reward_points": erp, "tier_at_earn": tier, "property_code": b.p.code, "has_early_points": False})
                tid += 1
                lifetime_sp[b.member] = lifetime_sp.get(b.member, 0) + esp
                lifetime_rp[b.member] = lifetime_rp.get(b.member, 0) + erp
    points = pd.DataFrame(points)
    stay_co = {}
    for b in bookings:
        if b.status == "CHECKED_OUT" and b.member:
            stay_co[b.conf] = b.co
    for g in sorted(member_no):
        mno = member_no[g]
        n_ = lifetime_n.get(mno, 0)
        members.append({"member_number": mno, "guest_profile_id": f"GSTPRF-{g + 1:08d}",
                        "current_tier": final_tier[mno], "join_date": iso(join[g]), "lifetime_nights": n_,
                        "lifetime_status_points": lifetime_sp.get(mno, 0), "current_reward_points": lifetime_rp.get(mno, 0),
                        "created_at": iso(join[g])})
    members = pd.DataFrame(members)
    history = pd.DataFrame(history)
    guests = pd.DataFrame(guests)

    # ---- properties, room types, availability ----
    prop_rows, rt_rows = [], []
    for p in props:
        b_ = p.brand_cfg
        prop_rows.append({"property_code": p.code, "property_name": p.name, "brand_code": p.brand, "brand_name": b_["name"],
                          "tier": b_["tier"], "star_rating": b_["star_rating"], "city": p.city, "country_code": p.country,
                          "local_currency": p.currency, "total_rooms": p.rooms,
                          "has_restaurant": b_["tier"] in ("LUXURY", "PREMIUM", "MIDSCALE"), "has_parking": True,
                          "has_spa": b_["tier"] in ("LUXURY", "PREMIUM"), "created_at": "2021-01-01"})
        for rt in p.types:
            rt_rows.append({"room_type_id": rt.id, "property_code": p.code, "room_type_code": rt.code,
                            "room_type_name": c["room_type_names"][rt.code], "is_accessible": rt.accessible,
                            "total_rooms": rt.count, "max_occupancy": rt.maxocc, "created_at": "2021-01-01"})
    properties = pd.DataFrame(prop_rows)
    room_types = pd.DataFrame(rt_rows)
    nd = cfg.nd
    av_parts = []
    for p in props:
        for rt in p.types:
            av_parts.append(pd.DataFrame({
                "property_code": p.code, "room_type_id": rt.id, "stay_date": ISO[-ISO_MIN:-ISO_MIN + nd],
                "total_rooms": rt.count, "ooo_rooms": rt.ooo_count, "rooms_available": rt.count - rt.ooo_count}))
    avail = pd.concat(av_parts, ignore_index=True)
    avail.insert(0, "availability_id", [f"AVL-{i + 1:010d}" for i in range(len(avail))])

    clean = {"properties": properties, "room_types": room_types, "guests": guests, "avenir_members": members,
             "reservations": reservations, "folios": folios, "cancellations": cancellations,
             "room_availability": avail, "avenir_points_transactions": points, "avenir_tier_history": history}
    # money as fixed two decimals
    for t, cols in (("reservations", ["nightly_rate", "total_cost"]), ("folios", ["amount_local", "amount_eur"]),
                    ("cancellations", ["revenue_at_risk"])):
        for col in cols:
            clean[t][col] = money(clean[t][col])
    log(f"clean tables built in {time.time() - t0:.0f}s")
    ctx = dict(props=props, bookings=bookings, co_of=co_of, stay_co=stay_co)
    return clean, ctx


# ------------------------------------------------------------------------------------------------
# Messiness injection into the raw copy (M6 to M11). M1 to M5 are in the guests table of both.
# ------------------------------------------------------------------------------------------------

def inject(cfg: Cfg, clean: dict, ctx: dict):
    mm = cfg.c["messiness"]
    R = random.Random(cfg.seed + 1)
    raw = {k: v.copy() for k, v in clean.items()}
    res = raw["reservations"]
    N = len(res)
    n6 = int(N * mm["duplicate_reservation_pct"])
    n1 = N + n6
    n7 = int(n1 * mm["test_record_pct"])
    n8 = int(n1 * mm["invalid_date_sequence_pct"])
    n11 = int(n1 * mm["wrong_cancel_pct"])
    status = res["booking_status"].to_numpy()
    out_idx = [i for i in range(N) if status[i] == "CHECKED_OUT"]
    s11 = R.sample(out_idx, n11)
    used = set(s11)
    rest = [i for i in range(N) if i not in used]
    s7 = R.sample(rest, n7)
    used |= set(s7)
    rest = [i for i in range(N) if i not in used]
    s8 = R.sample(rest, n8)
    used |= set(s8)
    rest = [i for i in range(N) if i not in used]
    s6 = R.sample(rest, n6)
    # M7 test records
    res.loc[s7, "rate_code"] = [mm["test_rate_codes"][R.randrange(len(mm["test_rate_codes"]))] for _ in s7]
    res.loc[s7, "is_test_record"] = True
    # M8 invalid date sequence: check_out one day before check_in
    ci_dates = pd.to_datetime(res.loc[s8, "check_in_date"], format="%Y-%m-%d")
    res.loc[s8, "check_out_date"] = (ci_dates - pd.DateOffset(days=1)).dt.strftime("%Y-%m-%d")
    res.loc[s8, "has_invalid_date_sequence"] = True
    # M11 wrongly cancelled stays: status flipped, cancellation row never existed, folio and points remain
    res.loc[s11, "booking_status"] = "CANCELLED"
    res.loc[s11, "is_duplicate_reservation"] = True
    # M6 duplicate reservations: copy with confirmation number + 1 (clean numbers are even, so no collision)
    dup = res.loc[s6].copy()
    dup["confirmation_number"] = (dup["confirmation_number"].astype("int64") + 1).astype(str)
    dup["is_duplicate_reservation"] = True
    res = pd.concat([res, dup], ignore_index=True)
    res = res.sort_values(["check_in_date", "property_code", "confirmation_number"], kind="mergesort").reset_index(drop=True)
    raw["reservations"] = res
    log(f"  M6 {n6} duplicates, M7 {n7} test records, M8 {n8} invalid dates, M11 {n11} wrongly cancelled")

    # M9 early points on STAY transactions, 1.5%
    pts = raw["avenir_points_transactions"]
    stay_idx = pts.index[pts["transaction_type"] == "STAY"].tolist()
    n9 = int(len(stay_idx) * mm["early_points_pct"])
    s9 = R.sample(stay_idx, n9)
    co_by_conf = ctx["stay_co"]
    new_dates = []
    for i in s9:
        co = co_by_conf[pts.at[i, "confirmation_number"]]
        new_dates.append(iso(co - R.randint(1, 3)))
    pts.loc[s9, "transaction_date"] = new_dates
    pts.loc[s9, "has_early_points"] = True
    log(f"  M9 {n9} early points")

    # M10 impossible occupancy: ooo_rooms above total, rooms_available -1. Sampling is constrained so that
    # sold rooms still fit the remaining rooms of the property night (the dbt occupancy test stays green).
    av = raw["room_availability"]
    n10 = int(len(av) * mm["impossible_occupancy_pct"])
    nd = cfg.nd
    pix = {p.code: i for i, p in enumerate(ctx["props"])}
    sold_p = np.zeros((len(pix), nd + 1), dtype=np.int64)
    for b in ctx["bookings"]:
        if b.status in ("CHECKED_IN", "CHECKED_OUT", "NO_SHOW"):
            if b.co > 0:
                sold_p[pix[b.p.code], max(b.d, 0)] += 1
                sold_p[pix[b.p.code], min(b.co, nd)] -= 1
    sold_p = np.cumsum(sold_p, axis=1)[:, :nd]
    total = av["total_rooms"].to_numpy()
    ooo = av["ooo_rooms"].to_numpy()
    pi = av["property_code"].map(pix).to_numpy()
    dd = np.tile(np.arange(nd), len(av) // nd)
    avail_p = np.zeros((len(pix), nd), dtype=np.int64)
    np.add.at(avail_p, (pi, dd), total - ooo)
    order = list(range(len(av)))
    R.shuffle(order)
    chosen, taken, report = [], set(), []
    for i in order:
        if len(chosen) == n10:
            break
        key = (pi[i], dd[i])
        if key in taken:
            continue
        k = R.randint(1, 5)
        s = sold_p[key]
        a_before = avail_p[key]
        a_after = a_before - (total[i] - ooo[i]) - k
        if s <= a_after:
            chosen.append((i, k))
            taken.add(key)
            report.append((s, a_before, a_after))
    if len(chosen) < n10:
        raise SystemExit("M10: not enough eligible rows")
    for i, k in chosen:
        av.iat[i, av.columns.get_loc("ooo_rooms")] = int(total[i]) + k
        av.iat[i, av.columns.get_loc("rooms_available")] = -1
    before = np.array([s / a if a else 0 for s, a, _ in report])
    after = np.array([s / a if a else 0 for s, _, a in report])
    m10 = {"rows": n10, "property_nights": len(taken),
           "occupancy_before": {"min": float(before.min()), "mean": float(before.mean()), "max": float(before.max())},
           "occupancy_after": {"min": float(after.min()), "mean": float(after.mean()), "max": float(after.max())},
           "nights_above_100_after": int((after > 1.0).sum())}
    log(f"  M10 {n10} rows, occupancy before mean {before.mean():.3f}, after mean {after.mean():.3f}, max after {after.max():.3f}")
    return raw, m10, dict(n6=n6, n7=n7, n8=n8, n9=n9, n10=n10, n11=n11)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "scripts" / "generator_config_v2.yaml"))
    ap.add_argument("--out-root", default=str(ROOT / "data"))
    ap.add_argument("--max-properties", type=int, default=None)
    args = ap.parse_args()
    cfg = Cfg(args.config)
    out = Path(args.out_root)
    if out.resolve() in (ROOT / "data" / "raw", ROOT / "data" / "clean"):
        raise SystemExit("raw-v1 is frozen, refusing to write into data/raw or data/clean")
    clean_dir, raw_dir = out / "clean_v2", out / "raw_v2"
    clean_dir.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    clean, ctx = generate(cfg, args.max_properties)
    for name in TABLE_ORDER:
        write_csv(clean[name], clean_dir / f"{name}.csv")
        log(f"  clean {name}: {len(clean[name]):,} rows")
    log("injecting messiness")
    raw, m10, counts = inject(cfg, clean, ctx)
    for name in TABLE_ORDER:
        write_csv(raw[name], raw_dir / f"{name}.csv")
        log(f"  raw {name}: {len(raw[name]):,} rows")
    report = {"seed": cfg.seed, "rows_clean": {n: len(clean[n]) for n in TABLE_ORDER},
              "rows_raw": {n: len(raw[n]) for n in TABLE_ORDER}, "injected": counts, "m10": m10,
              "md5_clean": {n: md5(clean_dir / f"{n}.csv") for n in TABLE_ORDER},
              "md5_raw": {n: md5(raw_dir / f"{n}.csv") for n in TABLE_ORDER}}
    (out / "generation_report_v2.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    log(f"done in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
