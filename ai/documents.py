"""Turn the sources listed in ai/corpus.yaml into documents.

A document is one self-contained piece of text plus metadata.
Splitting long documents into chunks happens later, in ai/chunker.py.
"""
import json
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
NO_DESCRIPTION = "(no description)"
NOT_DECLARED = "(not declared in dbt yml)"


def load_config():
    with open(REPO_ROOT / "ai" / "corpus.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def read_json(relative_path):
    with open(REPO_ROOT / relative_path, encoding="utf-8") as f:
        return json.load(f)


def clean(text):
    # Collapse newlines and repeated spaces from YAML descriptions into one line.
    return " ".join((text or "").split())


def short_name(unique_id):
    # "model.avenoirel.stg_x" -> "stg_x"; "source.avenoirel.avenoirel_raw.folios" -> "avenoirel_raw.folios"
    parts = unique_id.split(".")
    if parts[0] == "source":
        return ".".join(parts[-2:])
    return parts[-1]


def model_document(node, catalog_nodes, source_name):
    layer = node["fqn"][1]
    parents = [short_name(p) for p in node["depends_on"].get("nodes", [])]
    lines = [
        f"Model: {node['name']}",
        f"Layer: {layer}",
        f"Materialized: {node['config'].get('materialized')}",
        f"Description: {clean(node['description']) or NO_DESCRIPTION}",
        "Parents: " + (", ".join(parents) or "none"),
        "Columns:",
    ]
    # The warehouse (catalog) is the truth for which columns exist.
    # The dbt YAML (manifest) is the truth for what they mean.
    yml_columns = {name.lower(): col for name, col in node["columns"].items()}
    warehouse_columns = sorted(
        catalog_nodes.get(node["unique_id"], {}).get("columns", {}).values(),
        key=lambda col: col["index"],
    )
    seen = set()
    for col in warehouse_columns:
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
    return {
        "id": f"{source_name}:{node['unique_id']}",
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
    return [model_document(n, catalog["nodes"], source_name) for n in models]


def build_documents(config):
    catalog_source = next(s for s in config["sources"] if s["type"] == "dbt_catalog")
    documents = []
    for source in config["sources"]:
        if source["type"] == "dbt_manifest":
            manifest = read_json(source["path"])
            catalog = read_json(catalog_source["path"])
            documents += model_documents(manifest, catalog, source["name"])
        elif source["type"] == "dbt_catalog":
            continue  # merged into the model documents, not a document source on its own
        else:
            print(f"skipped (not built yet): {source['name']} ({source['type']})")
    return documents


if __name__ == "__main__":
    from collections import Counter

    docs = build_documents(load_config())
    models = [d for d in docs if d["metadata"]["doc_type"] == "model"]
    print("model documents:", len(models))
    print("by layer:", dict(Counter(d["metadata"]["layer"] for d in models)))
    print("total columns:", sum(d["text"].count("\n- ") + d["text"].startswith("- ") for d in models))
    print("declared but no description:", sum(d["text"].count(NO_DESCRIPTION) for d in models))
    print("not declared in yml:", sum(d["text"].count(NOT_DECLARED) for d in models))
    print("columns with unknown type:", sum(d["text"].count("(unknown)") for d in models))
    print("ids unique:", len({d["id"] for d in docs}) == len(docs))
    doc = next(d for d in models if d["metadata"]["name"] == "fct_cancellations")
    print("\n" + "=" * 60)
    print(doc["id"], doc["metadata"])
    print(doc["text"])
