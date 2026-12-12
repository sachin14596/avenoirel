"""Measure retrieval against the ground truth, without any language model.

python ai/retrieval_check.py
"""
import yaml

from build_index import embed, open_client
from documents import REPO_ROOT, load_config
from sentence_transformers import SentenceTransformer

SEARCH_DEPTH = 10
SHOW = 5


def is_hit(text, meta, rules):
    return any(
        all(
            value.lower() in text.lower() if key == "contains"
            else meta[key] == value
            for key, value in rule.items()
        )
        for rule in rules
    )


def search(collection, model, question):
    result = collection.query(
        query_embeddings=embed(model, [question]), n_results=SEARCH_DEPTH
    )
    return list(zip(
        result["ids"][0], result["documents"][0],
        result["metadatas"][0], result["distances"][0],
    ))


def short(chunk_id):
    return chunk_id.replace("dbt_manifest:model.avenoirel.", "model:")


def main():
    config = load_config()
    model = SentenceTransformer(config["embedding"]["model"])
    collection = open_client(config).get_collection(
        config["store"]["collection"], embedding_function=None
    )
    gold_path = REPO_ROOT / "ai" / "retrieval_questions.yaml"
    gold = yaml.safe_load(gold_path.read_text(encoding="utf-8"))

    ranks = []
    for q in gold["questions"]:
        found = search(collection, model, q["question"])
        flags = [is_hit(text, meta, q["expect"]) for _, text, meta, _ in found]
        rank = flags.index(True) + 1 if True in flags else None
        ranks.append(rank)
        print(f"\n{q['id']} {q['question']}")
        print(f"   first hit rank: {rank or 'not in top ' + str(SEARCH_DEPTH)}")
        for i, (chunk_id, _, _, distance) in enumerate(found[:SHOW]):
            mark = "HIT" if flags[i] else "   "
            print(f"   {i + 1}. {1 - distance:.3f} {mark} {short(chunk_id)}")

    print("\n--- out of scope (top score only) ---")
    for question in gold["out_of_scope"]:
        chunk_id, _, _, distance = search(collection, model, question)[0]
        print(f"   {1 - distance:.3f} {question} -> {short(chunk_id)}")

    print("\n--- summary ---")
    for k in (1, 3, 5, SEARCH_DEPTH):
        hits = sum(1 for r in ranks if r and r <= k)
        print(f"hit@{k}: {hits}/{len(ranks)}")


if __name__ == "__main__":
    main()
