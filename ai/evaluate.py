"""Baseline evaluation: put every test question to the generator ONCE and save the raw answers.

python ai/evaluate.py ai/eval/eval_baseline.txt

This script grades nothing. Grading is done by reading each answer against the
must_have facts in ai/answer_questions.yaml. It only records what happened.
"""
import sys
import time

import yaml

from answer import CHARS_PER_TOKEN, ask_model, build_messages, clean
from documents import REPO_ROOT, load_config
from retriever import Retriever


def run_one(retriever, settings, question):
    ids = retriever.hybrid(question)[: settings["top_k"]]
    chunks = [retriever.chunks[i] for i in ids]
    messages = build_messages(question, chunks, settings["refusal_phrase"])
    room = settings["num_ctx"] - settings["max_answer_tokens"]
    chars = sum(len(m["content"]) for m in messages)
    if chars / CHARS_PER_TOKEN > room:
        return {
            "ids": ids,
            "answer": "(not sent, the prompt may not fit)",
            "tokens": 0,
            "seconds": 0.0,
            "fits": False,
        }
    started = time.time()
    reply = ask_model(settings, messages)
    tokens = reply.get("prompt_eval_count", 0)
    return {
        "ids": ids,
        "answer": reply["message"]["content"].strip(),
        "tokens": tokens,
        "seconds": time.time() - started,
        "fits": tokens <= room,
    }


def main():
    if len(sys.argv) not in (2, 3):
        raise SystemExit("usage: python ai/evaluate.py <output file> [questions file]")
    out_path = REPO_ROOT / sys.argv[1]
    questions_file = sys.argv[2] if len(sys.argv) == 3 else "ai/answer_questions.yaml"
    config = load_config()
    settings = config["generation"]
    refusal = settings["refusal_phrase"]
    gold_path = REPO_ROOT / questions_file
    gold = yaml.safe_load(gold_path.read_text(encoding="utf-8"))

    asked = [(q["id"], q["question"], "in scope") for q in gold["questions"]]
    for number, item in enumerate(gold["out_of_scope"], 1):
        asked.append((f"o{number:02d}", item["question"], "out of scope"))

    retriever = Retriever(config)
    lines = [
        f"model: {settings['model']} | top_k: {settings['top_k']} | num_ctx: {settings['num_ctx']} "
        f"| temperature: {settings['temperature']} | seed: {settings['seed']}",
        "",
    ]
    refused_in_scope = 0
    refused_out_of_scope = 0
    too_long = 0
    for qid, question, scope in asked:
        result = run_one(retriever, settings, question)
        refused = clean(result["answer"]) == clean(refusal)
        if scope == "in scope" and refused:
            refused_in_scope += 1
        if scope == "out of scope" and refused:
            refused_out_of_scope += 1
        if not result["fits"]:
            too_long += 1
        print(f"{qid} ({scope}): refused={refused}, prompt tokens={result['tokens']}, "
              f"{result['seconds']:.1f} s")
        lines += [
            f"=== {qid} ({scope}) ===",
            f"Q: {question}",
            "chunks: " + " | ".join(result["ids"]),
            "A: " + result["answer"],
            f"refused: {refused} | prompt tokens: {result['tokens']} | fits: {result['fits']} "
            f"| seconds: {result['seconds']:.1f}",
            "",
        ]

    summary = [
        f"in scope questions refused: {refused_in_scope} of {len(gold['questions'])}",
        f"out of scope questions refused with the exact sentence: "
        f"{refused_out_of_scope} of {len(gold['out_of_scope'])}",
        f"prompts that did not fit: {too_long}",
    ]
    lines += summary
    print("\n".join(summary))
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"saved: {out_path}")


if __name__ == "__main__":
    main()
