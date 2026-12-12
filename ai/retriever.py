"""Meaning, keyword and hybrid search over the stored chunks.

python ai/retriever.py   compare the three methods on the ground truth
"""
import math
import re
import sys
from collections import Counter

import yaml
from sentence_transformers import SentenceTransformer

from build_index import embed, open_client
from documents import REPO_ROOT, load_config
from retrieval_check import is_hit

CANDIDATES = 50  # how many chunks each method contributes
RRF_K = 60       # standard constant of reciprocal rank fusion
K1, B = 1.5, 0.75  # standard BM25 settings


def words(text):
    # Keep stg_x as one word and also add its parts, so "revpar" finds revpar_eur.
    tokens = []
    for word in re.findall(r"[a-z0-9_]+", text.lower()):
        tokens.append(word)
        if "_" in word:
            tokens += [part for part in word.split("_") if part]
    return tokens


class Retriever:
    def __init__(self, config):
        self.model = SentenceTransformer(config["embedding"]["model"])
        self.collection = open_client(config).get_collection(
            config["store"]["collection"], embedding_function=None
        )
        data = self.collection.get(include=["documents", "metadatas"])
        self.chunks = dict(zip(data["ids"], zip(data["documents"], data["metadatas"])))
        self.counts = {i: Counter(words(t)) for i, (t, _) in self.chunks.items()}
        self.lengths = {i: sum(c.values()) for i, c in self.counts.items()}
        self.average = sum(self.lengths.values()) / len(self.lengths)
        self.doc_freq = Counter(w for c in self.counts.values() for w in c)

    def meaning(self, question):
        result = self.collection.query(
            query_embeddings=embed(self.model, [question]), n_results=CANDIDATES
        )
        return result["ids"][0]

    def keyword(self, question):
        total = len(self.chunks)
        scores = {}
        for word in set(words(question)):
            df = self.doc_freq.get(word, 0)
            if not df:
                continue
            idf = math.log(1 + (total - df + 0.5) / (df + 0.5))
            for chunk_id, count in self.counts.items():
                tf = count.get(word, 0)
                if tf:
                    norm = K1 * (1 - B + B * self.lengths[chunk_id] / self.average)
                    gain = idf * tf * (K1 + 1) / (tf + norm)
                    scores[chunk_id] = scores.get(chunk_id, 0.0) + gain
        ranked = sorted(scores, key=lambda i: (-scores[i], i))
        return ranked[:CANDIDATES]

    def hybrid(self, question):
        scores = {}
        for ranking in (self.meaning(question), self.keyword(question)):
            for rank, chunk_id in enumerate(ranking, 1):
                scores[chunk_id] = scores.get(chunk_id, 0.0) + 1 / (RRF_K + rank)
        return sorted(scores, key=lambda i: (-scores[i], i))[:CANDIDATES]

    def first_hit(self, ranking, rules, depth=10):
        for rank, chunk_id in enumerate(ranking[:depth], 1):
            text, meta = self.chunks[chunk_id]
            if is_hit(text, meta, rules):
                return rank
        return None


def main():
    retriever = Retriever(load_config())
    gold_path = REPO_ROOT / "ai" / "retrieval_questions.yaml"
    gold = yaml.safe_load(gold_path.read_text(encoding="utf-8"))
    if "--paraphrased" in sys.argv:
        path = REPO_ROOT / "ai" / "retrieval_paraphrases.yaml"
        rewrites = yaml.safe_load(path.read_text(encoding="utf-8"))
        for q in gold["questions"]:
            q["question"] = rewrites[q["id"]]
    methods = ("meaning", "keyword", "hybrid")
    ranks = {m: [] for m in methods}

    print("first hit rank (- means not in top 10)")
    print("id    " + "".join(f"{m:>9}" for m in methods))
    for q in gold["questions"]:
        row = q["id"] + "   "
        for method in methods:
            ranking = getattr(retriever, method)(q["question"])
            rank = retriever.first_hit(ranking, q["expect"])
            ranks[method].append(rank)
            row += f"{rank or '-':>9}"
        print(row)

    print("\nsummary")
    for k in (1, 3, 5, 10):
        row = f"hit@{k:<3}"
        for method in methods:
            hits = sum(1 for r in ranks[method] if r and r <= k)
            row += f"{hits:>9}"
        print(row)


if __name__ == "__main__":
    main()
