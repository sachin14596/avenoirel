"""Turn the sources listed in ai/corpus.yaml into documents.

A document is a dict with four keys:
  id        stable identifier, the same on every run
  header    one short line that the chunker repeats at the top of every chunk
  text      the body; the chunker packs its lines into chunks
  metadata  source, doc_type, name, layer, path (str values only, ChromaDB needs that)
Splitting long documents into chunks happens later, in ai/chunker.py.
"""
import csv
import json
import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
NO_DESCRIPTION = "(no description)"
NOT_DECLARED = "(not declared in dbt yml)"
FENCE = "`" * 3  # built from parts so this file never contains a literal code fence
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def load_config():
    with open(REPO_ROOT / "ai" / "corpus.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def read_json(relative_path):
    with open(REPO_ROOT / relative_path, encoding="utf-8") as f:
        return json.load(f)


def expand(pattern):
    paths = sorted(REPO_ROOT.glob(pattern))
    if not paths:
        raise FileNotFoundError(f"corpus pattern matches no files: {pattern}")
    return paths


def relative(path):
    return path.relative_to(REPO_ROOT).as_posix()


def clean(text):
    # Collapse newlines and repeated spaces from YAML descriptions into one line.
    return " ".join((text or "").split())


def short_name(unique_id):
    # "model.avenoirel.stg_x" -> "stg_x"; "source.avenoirel.avenoirel_raw.folios" -> "avenoirel_raw.folios"
    parts = unique_id.split(".")
    if parts[0] == "source":
        return ".".join(parts[-2:])
    return parts[-1]


def warehouse_columns(catalog_entry):
    # Columns of one catalog entry, in warehouse order.
    return sorted(catalog_entry.get("columns", {}).values(), key=lambda col: col["index"])


# ---------- dbt models and sources (manifest + catalog) ----------

def tests_by_model(manifest):
    # Generic dbt tests grouped by the model they are attached to: {model unique_id: {test type: [columns]}}
    grouped = {}
    for node in manifest["nodes"].values():
        if node["resource_type"] != "test" or not node.get("attached_node"):
            continue
        kind = (node.get("test_metadata") or {}).get("name")
        if not kind:
            continue
        column = node.get("column_name") or "the whole model"
        grouped.setdefault(node["attached_node"], {}).setdefault(kind, []).append(column)
    return grouped


def test_summary(by_kind):
    # One line, for example: "not_null on a, b; unique on c"
    if not by_kind:
        return "no dbt data tests declared"
    return "; ".join(f"{kind} on {', '.join(sorted(columns))}" for kind, columns in sorted(by_kind.items()))


def model_document(node, catalog_nodes, source_name, tests):
    layer = node["fqn"][1]
    parents = [short_name(p) for p in node["depends_on"].get("nodes", [])]
    lines = [
        f"Materialized: {node['config'].get('materialized')}",
        f"Description: {clean(node['description']) or NO_DESCRIPTION}",
        "Parents: " + (", ".join(parents) or "none"),
        "Tests: " + test_summary(tests.get(node["unique_id"], {})),
        "Columns:",
    ]
    # The warehouse (catalog) is the truth for which columns exist.
    # The dbt YAML (manifest) is the truth for what they mean.
    yml_columns = {name.lower(): col for name, col in node["columns"].items()}
    seen = set()
    for col in warehouse_columns(catalog_nodes.get(node["unique_id"], {})):
        name = col["name"].lower()
        seen.add(name)
        if name in yml_columns:
            description = clean(yml_columns[name]["description"]) or NO_DESCRIPTION
        else:
            description = NOT_DECLARED
        lines.append(f"- {name} ({col['type']}): {description}")
    # Columns declared in YAML but missing from the warehouse: keep them visible.
    for name, col in yml_columns.items():
        if name not in seen:
            lines.append(f"- {name} (unknown): {clean(col['description']) or NO_DESCRIPTION}")
    # A semantic view keeps its tables, dimensions and metric formulas in the model code.
    if node['config'].get('materialized') == 'semantic_view':
        lines.append('Definition (tables, dimensions and metric formulas):')
        lines.append(node.get('raw_code', '').strip())
    return {
        "id": f"{source_name}:{node['unique_id']}",
        "header": f"Model: {node['name']} (layer: {layer})",
        "text": "\n".join(lines),
        "metadata": {
            "source": source_name,
            "doc_type": "model",
            "name": node["name"],
            "layer": layer,
            "path": node["original_file_path"].replace("\\", "/"),
        },
    }


def model_documents(manifest, catalog, source_name):
    models = [n for n in manifest["nodes"].values() if n["resource_type"] == "model"]
    models.sort(key=lambda n: n["unique_id"])  # fixed order, so ids are the same on every run
    tests = tests_by_model(manifest)
    return [model_document(n, catalog["nodes"], source_name, tests) for n in models]


def source_documents(manifest, catalog, source_name):
    sources = sorted(manifest["sources"].values(), key=lambda s: s["unique_id"])
    documents = []
    groups = {}
    for s in sources:
        lines = [f"Description: {clean(s['description']) or NO_DESCRIPTION}"]
        if s.get("loader"):
            lines.append(f"Loader: {s['loader']}")
        lines.append("Columns (not declared in dbt, listed from the warehouse):")
        for col in warehouse_columns(catalog["sources"].get(s["unique_id"], {})):
            lines.append(f"- {col['name'].lower()} ({col['type']})")
        documents.append({
            "id": f"{source_name}:{s['unique_id']}",
            "header": f"Raw source table: {s['name']} (source group {s['source_name']})",
            "text": "\n".join(lines),
            "metadata": {
                "source": source_name,
                "doc_type": "source_table",
                "name": s["name"],
                "layer": "raw",
                "path": s["original_file_path"].replace("\\", "/"),
            },
        })
        groups.setdefault(s["source_name"], []).append(s)
    for group, members in groups.items():
        lines = [
            f"Description: {clean(members[0]['source_description']) or NO_DESCRIPTION}",
            "Tables: " + ", ".join(s["name"] for s in members),
        ]
        documents.append({
            "id": f"{source_name}:source_group:{group}",
            "header": f"Raw source group: {group}",
            "text": "\n".join(lines),
            "metadata": {
                "source": source_name,
                "doc_type": "source_group",
                "name": group,
                "layer": "raw",
                "path": members[0]["original_file_path"].replace("\\", "/"),
            },
        })
    return documents


# ---------- dbt seeds (CSV files) ----------

def seed_documents(pattern, source_name):
    documents = []
    for path in expand(pattern):
        with open(path, encoding="utf-8-sig", newline="") as f:
            rows = [row for row in csv.reader(f) if row]  # csv keeps every value as text
        header_row, data_rows = rows[0], rows[1:]
        lines = ["Reference data loaded with dbt seed. One row per line, values in the column order above."]
        lines += [" | ".join(row) for row in data_rows]
        documents.append({
            "id": f"{source_name}:{path.name}",
            "header": f"Seed table: {path.stem} | columns: " + " | ".join(header_row),
            "text": "\n".join(lines),
            "metadata": {
                "source": source_name,
                "doc_type": "seed",
                "name": path.stem,
                "layer": "seed",
                "path": relative(path),
            },
        })
    return documents


# ---------- markdown files ----------

def markdown_sections(text):
    # Returns a list of (heading_path, body). Headings inside code fences are ignored.
    sections = []
    stack = []  # (level, title) of the headings we are currently inside
    body = []
    in_fence = False

    def flush():
        content = "\n".join(body).strip()
        if content:
            sections.append((" > ".join(title for _, title in stack), content))

    for line in text.splitlines():
        if line.strip().startswith(FENCE):
            in_fence = not in_fence
        match = None if in_fence else HEADING.match(line)
        if match:
            flush()
            body.clear()
            level = len(match.group(1))
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, match.group(2)))
        else:
            body.append(line)
    flush()
    return sections


def markdown_documents(pattern, source_name):
    documents = []
    for path in expand(pattern):
        rel = relative(path)
        text = path.read_text(encoding="utf-8-sig")
        for index, (heading_path, body) in enumerate(markdown_sections(text)):
            documents.append({
                "id": f"{source_name}:{rel}:{index}",
                "header": f"Document: {rel}" + (f" > {heading_path}" if heading_path else ""),
                "text": body,
                "metadata": {
                    "source": source_name,
                    "doc_type": "markdown",
                    "name": heading_path or path.stem,
                    "layer": "docs",
                    "path": rel,
                },
            })
    return documents


# ---------- one entry point for all sources ----------

def build_documents(config):
    catalog_source = next(s for s in config["sources"] if s["type"] == "dbt_catalog")
    documents = []
    for source in config["sources"]:
        kind = source["type"]
        if kind == "dbt_manifest":
            manifest = read_json(source["path"])
            catalog = read_json(catalog_source["path"])
            documents += model_documents(manifest, catalog, source["name"])
            documents += source_documents(manifest, catalog, source["name"])
        elif kind == "dbt_catalog":
            continue  # merged into the model and source documents, not a document source on its own
        elif kind == "csv_seed":
            documents += seed_documents(source["path"], source["name"])
        elif kind == "markdown":
            documents += markdown_documents(source["path"], source["name"])
        else:
            raise ValueError(f"unknown source type: {kind} ({source['name']})")
    return documents


def show(doc, max_lines=8):
    print("\n" + "=" * 60)
    print(doc["id"])
    print(doc["header"])
    print("\n".join(doc["text"].splitlines()[:max_lines]))


if __name__ == "__main__":
    from collections import Counter

    docs = build_documents(load_config())
    by_type = lambda kind: [d for d in docs if d["metadata"]["doc_type"] == kind]
    column_lines = lambda kind: sum(
        1 for d in by_type(kind) for line in d["text"].splitlines() if line.startswith("- ")
    )
    print("documents by type:", dict(Counter(d["metadata"]["doc_type"] for d in docs)))
    print("markdown documents by source:", dict(Counter(d["metadata"]["source"] for d in by_type("markdown"))))
    print("ids unique:", len({d["id"] for d in docs}) == len(docs))
    print("model layers:", dict(Counter(d["metadata"]["layer"] for d in by_type("model"))))
    print("model columns:", column_lines("model"))
    print("declared but no description:", sum(d["text"].count(NO_DESCRIPTION) for d in by_type("model")))
    print("not declared in yml:", sum(d["text"].count(NOT_DECLARED) for d in by_type("model")))
    print("columns with unknown type:", sum(d["text"].count("(unknown)") for d in by_type("model")))
    print("source columns:", column_lines("source_table"))
    print("seed rows:", sum(len(d["text"].splitlines()) - 1 for d in by_type("seed")))
    longest = max(docs, key=lambda d: len(d["header"]) + len(d["text"]))
    print("longest document:", longest["id"], len(longest["text"]), "characters")
    print("documents with text under 40 characters:", sum(1 for d in docs if len(d["text"]) < 40))
    for kind, name in (("model", "fct_cancellations"), ("source_table", "properties"),
                       ("seed", "cancellation_reasons"), ("source_group", "avenoirel_raw")):
        show(next(d for d in by_type(kind) if d["metadata"]["name"] == name))
    show(next(d for d in by_type("markdown") if d["metadata"]["source"] == "conventions"))
