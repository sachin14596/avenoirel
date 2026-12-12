"""Split documents into chunks that fit the embedding model.

Every chunk starts with the document header, so a chunk from the middle of a
long document still says which model, table or section it belongs to.
Lines are never cut in the middle. The one exception is a single line that is
longer than the whole budget (a long paragraph), which is split on word boundaries.
"""
from sentence_transformers import SentenceTransformer

from documents import build_documents, load_config


def count_tokens(tokenizer, text):
    return len(tokenizer(text, add_special_tokens=False)["input_ids"])


def split_long_line(tokenizer, line, budget):
    if count_tokens(tokenizer, line) <= budget:
        return [line]
    pieces, words, used = [], [], 0
    for word in line.split(" "):
        n = count_tokens(tokenizer, word)
        if words and used + n > budget:
            pieces.append(" ".join(words))
            words, used = [], 0
        words.append(word)
        used += n
    if words:
        pieces.append(" ".join(words))
    return pieces


def overlap_tail(tokenizer, lines, overlap_tokens):
    # The last whole lines of a chunk that fit in overlap_tokens, repeated at the start of the next chunk.
    tail, used = [], 0
    for line in reversed(lines):
        n = count_tokens(tokenizer, line)
        if not line.strip() or used + n > overlap_tokens:
            break
        tail.insert(0, line)
        used += n
    return tail, used


def chunk_document(tokenizer, doc, chunk_tokens, overlap_tokens):
    budget = chunk_tokens - count_tokens(tokenizer, doc["header"])
    if budget < 50:
        raise ValueError(f"header leaves too little room ({budget} tokens): {doc['id']}")
    pieces = []
    for line in doc["text"].splitlines():
        pieces += split_long_line(tokenizer, line, budget)
    groups, current, used = [], [], 0
    for piece in pieces:
        n = count_tokens(tokenizer, piece)
        if current and used + n > budget:
            groups.append(current)
            current, used = overlap_tail(tokenizer, current, overlap_tokens)
            if used + n > budget:
                current, used = [], 0
        current.append(piece)
        used += n
    if current:
        groups.append(current)
    groups = [g for g in groups if any(p.strip() for p in g)]
    if not groups:
        raise ValueError(f"document has no text: {doc['id']}")
    return [
        {
            "id": f"{doc['id']}#{index}",
            "text": doc["header"] + "\n" + "\n".join(group).strip(),
            "metadata": {**doc["metadata"], "chunk": index, "chunks_in_doc": len(groups)},
        }
        for index, group in enumerate(groups)
    ]


def build_chunks(documents, config, model):
    chunking = config["chunking"]
    chunks = []
    for doc in documents:
        chunks += chunk_document(model.tokenizer, doc, chunking["chunk_tokens"], chunking["overlap_tokens"])
    # Hard guard: the model silently cuts everything beyond max_seq_length.
    for chunk in chunks:
        n = len(model.tokenizer(chunk["text"])["input_ids"])
        if n > model.max_seq_length:
            raise ValueError(f"chunk is {n} tokens, model limit is {model.max_seq_length}: {chunk['id']}")
    return chunks


if __name__ == "__main__":
    import hashlib
    from collections import Counter

    config = load_config()
    model = SentenceTransformer(config["chunking"]["tokenizer_model"])
    docs = build_documents(config)
    chunks = build_chunks(docs, config, model)
    again = build_chunks(docs, config, model)
    digest = lambda cs: hashlib.sha256("".join(c["id"] + c["text"] for c in cs).encode("utf-8")).hexdigest()[:12]
    sizes = [len(model.tokenizer(c["text"])["input_ids"]) for c in chunks]
    print("documents:", len(docs), "| chunks:", len(chunks))
    print("chunks by type:", dict(Counter(c["metadata"]["doc_type"] for c in chunks)))
    print("tokens per chunk (with 2 special tokens): min", min(sizes), "| max", max(sizes), "| average", round(sum(sizes) / len(sizes)))
    print("model limit:", model.max_seq_length, "| chunks over the limit:", sum(1 for s in sizes if s > model.max_seq_length))
    print("chunks under 30 tokens:", sum(1 for s in sizes if s < 30))
    print("documents split into several chunks:", sum(1 for c in chunks if c["metadata"]["chunk"] == 0 and c["metadata"]["chunks_in_doc"] > 1))
    print("ids unique:", len({c["id"] for c in chunks}) == len(chunks))
    print("same result on a second run:", digest(chunks) == digest(again))
    for chunk_id in ("seeds:rate_codes.csv#0", "seeds:rate_codes.csv#1", "dbt_manifest:model.avenoirel.fct_cancellations#1"):
        chunk = next(c for c in chunks if c["id"] == chunk_id)
        print("\n" + "=" * 60)
        print(chunk["id"], "| chunks_in_doc:", chunk["metadata"]["chunks_in_doc"])
        print("\n".join(chunk["text"].splitlines()[:6]))
