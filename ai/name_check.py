"""Name check: does every model, table or column name in the answers really exist?

python ai/name_check.py ai/eval/eval_baseline.txt

Every snake_case word in an answer (a word with an underscore, like fct_bookings)
gets one of three labels:
  dbt      a model, seed, snapshot, test, source table or column of the dbt project
  docs     not a dbt object, but the word is written in the stored documents (a role, a value)
  MISSING  found nowhere: a possible invented name
The check shows that a name exists somewhere in the project. It does not show that
a column belongs to the model that is named next to it.
"""
import json
import re
import sys

from build_index import open_client
from documents import REPO_ROOT, load_config

WORD = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+")


def source_path(config, kind):
    for item in config["sources"]:
        if item["type"] == kind:
            return REPO_ROOT / item["path"]
    raise SystemExit(f"no source of type {kind} in ai/corpus.yaml")


def dbt_names(config):
    manifest = json.loads(source_path(config, "dbt_manifest").read_text(encoding="utf-8"))
    catalog = json.loads(source_path(config, "dbt_catalog").read_text(encoding="utf-8"))
    names = set()
    for node in manifest["nodes"].values():
        names.add(node["name"].lower())
        names.update(column.lower() for column in node.get("columns", {}))
    for source in manifest["sources"].values():
        names.add(source["name"].lower())
        names.add(source["identifier"].lower())
    for unit_test in manifest.get("unit_tests", {}).values():
        names.add(unit_test["name"].lower())
    for group in ("nodes", "sources"):
        for entry in catalog[group].values():
            names.update(column.lower() for column in entry["columns"])
    return names


def doc_words(config):
    name = config["store"]["collection"]
    collection = open_client(config).get_collection(name, embedding_function=None)
    words = set()
    for text in collection.get(include=["documents"])["documents"]:
        words.update(WORD.findall(text.lower()))
    return words


def read_answers(path):
    answers = {}
    current = None
    collecting = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("=== "):
            current = line.split()[1]
            answers[current] = []
            collecting = False
        elif line.startswith("A: ") and current:
            collecting = True
            answers[current].append(line[3:])
        elif line.startswith("refused:"):
            collecting = False
        elif collecting:
            answers[current].append(line)
    return {key: "\n".join(value) for key, value in answers.items()}


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: python ai/name_check.py <evaluation results file>")
    config = load_config()
    known = dbt_names(config)
    documented = doc_words(config)
    answers = read_answers(REPO_ROOT / sys.argv[1])

    counts = {"dbt": 0, "docs": 0, "MISSING": 0}
    for qid, text in answers.items():
        parts = []
        for word in sorted(set(WORD.findall(text.lower()))):
            status = "dbt" if word in known else "docs" if word in documented else "MISSING"
            counts[status] += 1
            parts.append(f"{word}={status}")
        print(f"{qid}: " + (", ".join(parts) if parts else "(no snake_case names)"))
    print(f"\nanswers checked: {len(answers)}")
    print(f"names: dbt {counts['dbt']} | docs only {counts['docs']} | MISSING {counts['MISSING']}")
    if counts["MISSING"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
