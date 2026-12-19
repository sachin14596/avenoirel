"""Grounded answer: retrieve chunks, build a strict prompt, ask the local model.

python ai/answer.py "What is the grain of fct_revpar_daily?"
python ai/answer.py "question" --k 8 --show-prompt
"""
import argparse
import time

import requests

from documents import load_config
from retriever import Retriever

RULES = (
    "You answer questions about the AVENOIREL dbt project.\n"
    "Rules:\n"
    "1. Use ONLY the numbered context below. Do not use any other knowledge.\n"
    "2. If the context does not contain the answer, reply with exactly this "
    "sentence and nothing else: {refusal}\n"
    "3. Never invent a model, column, table or test name. "
    "Use only names that appear in the context.\n"
    "4. Answer in one or two complete sentences, then name the context numbers like [1].\n"
)
CHARS_PER_TOKEN = 2.5  # pessimistic guess: normal text is about 3 to 4 characters per token


def build_messages(question, chunks, refusal):
    blocks = []
    for number, (text, meta) in enumerate(chunks, 1):
        label = (
            f"[{number}] type={meta.get('doc_type', '?')} "
            f"name={meta.get('name', '?')} path={meta.get('path', '?')}"
        )
        blocks.append(label + "\n" + text)
    context = "\n\n".join(blocks)
    return [
        {"role": "system", "content": RULES.format(refusal=refusal)},
        {"role": "user", "content": f"Context:\n\n{context}\n\nQuestion: {question}"},
    ]


def ask_model(settings, messages):
    body = {
        "model": settings["model"],
        "messages": messages,
        "stream": False,
        "keep_alive": "10m",
        "options": {
            "num_ctx": settings["num_ctx"],
            "num_predict": settings["max_answer_tokens"],
            "temperature": settings["temperature"],
            "seed": settings["seed"],
        },
    }
    reply = requests.post(settings["url"], json=body, timeout=900)
    reply.raise_for_status()
    return reply.json()


def clean(text):
    return text.replace("\u2019", "'").strip().rstrip(".").lower()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("question")
    parser.add_argument("--k", type=int)
    parser.add_argument("--show-prompt", action="store_true")
    args = parser.parse_args()

    config = load_config()
    settings = config["generation"]
    k = args.k or settings["top_k"]
    refusal = settings["refusal_phrase"]
    room = settings["num_ctx"] - settings["max_answer_tokens"]

    started = time.time()
    retriever = Retriever(config)
    ids = retriever.hybrid(args.question)[:k]
    chunks = [retriever.chunks[i] for i in ids]
    print(f"retrieval: {time.time() - started:.1f} s (includes loading the search models)")
    print(f"top {k} chunks:")
    for number, chunk_id in enumerate(ids, 1):
        print(f"  [{number}] {chunk_id}")

    messages = build_messages(args.question, chunks, refusal)
    if args.show_prompt:
        for message in messages:
            print(f"\n--- {message['role']} ---\n{message['content']}")

    prompt_chars = sum(len(m["content"]) for m in messages)
    estimate = int(prompt_chars / CHARS_PER_TOKEN)
    print(f"\nprompt: {prompt_chars} characters, pessimistic estimate {estimate} tokens, "
          f"room {room} tokens")
    if estimate > room:
        raise SystemExit("STOP: the prompt may not fit the window. Lower k or raise num_ctx.")

    reply = ask_model(settings, messages)
    answer = reply["message"]["content"].strip()
    used = reply.get("prompt_eval_count", 0)

    print("\nANSWER")
    print(answer)
    print(f"\nrefused (matches the refusal sentence): {clean(answer) == clean(refusal)}")
    print(f"prompt tokens counted by Ollama: {used} | answer tokens: {reply.get('eval_count', 0)} "
          f"| model time: {reply['total_duration'] / 1e9:.1f} s")
    if used > room:
        raise SystemExit("STOP: the prompt used more than the room, Ollama may have cut it.")


if __name__ == "__main__":
    main()
