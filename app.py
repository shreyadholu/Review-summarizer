"""Human approval CLI. Nothing is exported unless explicitly approved."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from src.summarizer import load_reviews, summarize


def approved_payload(approved: dict[str, str]) -> dict[str, Any]:
    return {
        "approved_responses": [
            {"theme": theme, "response": response}
            for theme, response in approved.items()
            if response.strip()
        ]
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Review and approve grounded theme responses.")
    parser.add_argument("--mock", action="store_true", help="Do not call an optional LLM provider.")
    parser.add_argument("--input", type=Path, help="Optional review JSON file.")
    parser.add_argument("--output", type=Path, default=Path("outputs/approved_responses.json"))
    args = parser.parse_args()

    reviews = load_reviews(args.input)
    groups = summarize(reviews, use_llm=not args.mock)
    approved: dict[str, str] = {}
    for theme, group in groups.items():
        if not group["count"]:
            continue
        print(f"\n## {theme} - {group['count']} reviews")
        print(f"Sentiment counts: {json.dumps(group['sentiment_counts'], sort_keys=True)}")
        print("Supporting reviews:")
        for quote in group["quotes"]:
            print(f"  [{quote['id']}] {quote['text']}")
        print(f"\nDraft: {group['response']}")
        while True:
            choice = input("[a]pprove / [e]dit / [r]eject: ").strip().lower()
            if choice == "a":
                approved[theme] = group["response"]
                break
            if choice == "e":
                edited = input("Edited response: ").strip()
                if edited:
                    approved[theme] = edited
                    print("Edited response approved and saved.")
                    break
                print("An empty edit cannot be approved.")
                continue
            if choice == "r":
                print("Rejected; not saved.")
                break
            print("Choose a, e, or r.")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(approved_payload(approved), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nSaved {len(approved)} approved response(s) to {args.output}. Nothing was published.")


if __name__ == "__main__":
    main()

