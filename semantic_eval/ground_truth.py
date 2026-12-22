"""Run the reference SQL of every test question and save the answers."""
import json
import os
import sys
from pathlib import Path

import snowflake.connector
import yaml

HERE = Path(__file__).parent


def main():
    spec = yaml.safe_load((HERE / "questions.yaml").read_text(encoding="utf-8"))
    conn = snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.environ["SNOWFLAKE_USER"],
        password=os.environ["SNOWFLAKE_PASSWORD"],
        role="PROD_ROLE",
        warehouse="AVENOIREL_WH",
        database="AVENOIREL_PROD",
    )
    cur = conn.cursor()
    answers, empty = {}, []
    for item in spec["questions"]:
        if "sql" not in item:
            continue
        cur.execute(spec["prefix"] + item["sql"])
        rows = [list(row) for row in cur.fetchall()]
        if not rows or any(all(v is None for v in row) for row in rows):
            empty.append(item["id"])
        answers[item["id"]] = rows
        print(item["id"], json.dumps(rows, default=str))
    conn.close()
    out = HERE / "ground_truth.json"
    out.write_text(json.dumps(answers, indent=2, default=str) + "\n", encoding="utf-8", newline="\n")
    print("questions:", len(spec["questions"]), "answered:", len(answers), "empty:", empty)
    sys.exit(1 if empty else 0)


if __name__ == "__main__":
    main()
