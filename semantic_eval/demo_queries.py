"""Run the 5 demo questions as semantic view queries and compare with ground truth.

The queries are written by hand. No natural language service is involved.
Writes semantic_eval/demo_results.md. Exit code 1 if any answer differs.
"""
import json
import os
import sys

import snowflake.connector
import yaml

VIEW = "avenoirel_prod.semantic.sem_hotel_performance"
QUERIES = {
    "q01": f"SELECT revpar FROM SEMANTIC_VIEW({VIEW} METRICS daily.revpar\n"
           "  WHERE daily.stay_year = 2023)",
    "q04": f"SELECT brand_name, revpar FROM SEMANTIC_VIEW({VIEW}\n"
           "  DIMENSIONS hotels.brand_name METRICS daily.revpar WHERE daily.stay_year = 2023)",
    "q12": f"SELECT cancellation_rate FROM SEMANTIC_VIEW({VIEW}\n"
           "  METRICS bookings.cancellation_rate WHERE bookings.check_in_year = 2023)",
    "q15": f"SELECT check_in_year, direct_booking_ratio FROM SEMANTIC_VIEW({VIEW}\n"
           "  DIMENSIONS bookings.check_in_year METRICS bookings.direct_booking_ratio)",
    "q17": f"SELECT loyalty_tier, member_count FROM SEMANTIC_VIEW({VIEW}\n"
           "  DIMENSIONS members.loyalty_tier METRICS members.member_count)",
}


def find(node, key):
    """Return the question dict with this id, or the value stored under this key."""
    if isinstance(node, dict):
        if node.get("id") == key:
            return node
        if key in node:
            return node[key]
        children = node.values()
    elif isinstance(node, list):
        children = node
    else:
        return None
    for child in children:
        found = find(child, key)
        if found is not None:
            return found
    return None


def normalise(rows):
    out = []
    for row in rows:
        cells = []
        for value in row:
            try:
                cells.append(round(float(value), 4))
            except (TypeError, ValueError):
                cells.append(str(value))
        out.append(cells)
    return sorted(out, key=str)


with open("semantic_eval/questions.yaml", encoding="utf-8") as handle:
    questions = yaml.safe_load(handle)
with open("semantic_eval/ground_truth.json", encoding="utf-8") as handle:
    truth = json.load(handle)

conn = snowflake.connector.connect(
    account=os.environ["SNOWFLAKE_ACCOUNT"], user=os.environ["SNOWFLAKE_USER"],
    password=os.environ["SNOWFLAKE_PASSWORD"], role="ANALYST_ROLE", warehouse="AVENOIREL_WH",
)
cur = conn.cursor()
cur.execute("USE SECONDARY ROLES NONE")
cur.execute("SELECT DISTINCT brand_name, brand_code FROM avenoirel_prod.marts.dim_property")
brand_codes = dict(cur.fetchall())

lines = [
    "# Semantic view demo results",
    "",
    "Five business questions answered from the production semantic view with the analyst role.",
    "The queries are written by hand: the natural language layer is not connected (limitation).",
    "Expected values come from SQL written before the view was built.",
    "",
]
passed = 0
for qid, query in QUERIES.items():
    cur.execute(query)
    rows = [list(r) for r in cur.fetchall()]
    if qid == "q04":
        rows = [[brand_codes[r[0]], r[1]] for r in rows]
    if qid == "q17":
        rows = [r for r in rows if r[1]]
    got, want = normalise(rows), normalise(find(truth, qid))
    ok = bool(want) and got == want
    passed += ok
    print(qid, "PASS" if ok else "FAIL", "" if ok else f"got={got} want={want}")
    lines += [
        f"## {qid}: {find(questions, qid)['question']}",
        "",
        "```sql",
        query,
        "```",
        "",
        f"- Answer: `{got}`",
        f"- Expected: `{want}`",
        f"- Result: {'PASS' if ok else 'FAIL'}",
        "",
    ]
conn.close()
lines.append(f"Total: {passed} of {len(QUERIES)} match.")
with open("semantic_eval/demo_results.md", "w", encoding="utf-8", newline="\n") as handle:
    handle.write("\n".join(lines) + "\n")
print(f"passed {passed} of {len(QUERIES)}")
sys.exit(0 if passed == len(QUERIES) else 1)
