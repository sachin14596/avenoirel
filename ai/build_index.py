"""Build the ChromaDB index for the documentation assistant and verify it.

python ai/build_index.py          embed all chunks and write the index
python ai/build_index.py --check  reload the index from disk and verify it
"""
import sys

import chromadb
from chromadb.config import Settings
from sentence_transformers import SentenceTransformer

from chunker import build_chunks
from documents import REPO_ROOT, build_documents, load_config


def open_client(config):
    path = REPO_ROOT / config["store"]["path"]
    return chromadb.PersistentClient(
        path=str(path), settings=Settings(anonymized_telemetry=False)
    )


def make_chunks(config, model):
    documents = build_documents(config)
    chunks = build_chunks(documents, config, model)
    return documents, chunks


def embed(model, texts):
    vectors = model.encode(
        texts, normalize_embeddings=True, show_progress_bar=False
    )
    return vectors.tolist()


def build(config, model):
    documents, chunks = make_chunks(config, model)
    client = open_client(config)
    name = config["store"]["collection"]
    # Full rebuild every time, so removed documents never stay behind.
    existing = [getattr(c, "name", c) for c in client.list_collections()]
    if name in existing:
        client.delete_collection(name)
    collection = client.create_collection(
        name=name,
        metadata={"hnsw:space": config["embedding"]["distance"]},
        embedding_function=None,
    )
    texts = [c["text"] for c in chunks]
    collection.add(
        ids=[c["id"] for c in chunks],
        documents=texts,
        metadatas=[c["metadata"] for c in chunks],
        embeddings=embed(model, texts),
    )
    print("documents:", len(documents))
    print("chunks built:", len(chunks))
    print("stored in collection:", collection.count())


def check(config, model):
    _, chunks = make_chunks(config, model)
    expected = {c["id"]: c["text"] for c in chunks}
    client = open_client(config)
    collection = client.get_collection(
        config["store"]["collection"], embedding_function=None
    )
    stored = collection.get(include=["documents", "embeddings"])
    texts = dict(zip(stored["ids"], stored["documents"]))
    vectors = dict(zip(stored["ids"], stored["embeddings"]))
    dimensions = sorted({len(v) for v in vectors.values()})
    space = (collection.metadata or {}).get("hnsw:space")
    missing = set(expected) - set(texts)
    extra = set(texts) - set(expected)
    changed = [i for i in expected if i in texts and texts[i] != expected[i]]

    # Search with one stored vector and recompute cosine distance by hand.
    probe = [float(x) for x in vectors[chunks[0]["id"]]]
    result = collection.query(query_embeddings=[probe], n_results=5)
    gaps = []
    for found_id, distance in zip(result["ids"][0], result["distances"][0]):
        dot = sum(a * float(b) for a, b in zip(probe, vectors[found_id]))
        gaps.append(abs(distance - (1 - dot)))

    print("count:", collection.count(), "| expected:", len(expected))
    print("dimensions:", dimensions)
    print("distance setting:", space)
    print("missing:", len(missing), "| extra:", len(extra),
          "| text changed:", len(changed))
    print("top result is the probe itself:",
          result["ids"][0][0] == chunks[0]["id"])
    print("largest gap from hand-made cosine:", f"{max(gaps):.6f}")

    passed = (
        collection.count() == len(expected)
        and dimensions == [384]
        and space == "cosine"
        and not missing and not extra and not changed
        and max(gaps) < 0.001
    )
    print("RESULT:", "PASS" if passed else "FAIL")
    if not passed:
        sys.exit(1)


def main():
    config = load_config()
    model = SentenceTransformer(config["embedding"]["model"])
    if "--check" in sys.argv:
        check(config, model)
    else:
        build(config, model)


if __name__ == "__main__":
    main()
