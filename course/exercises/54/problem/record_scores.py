"""Record reranker scores for the course's questions into scores.json. Not part of the tests.

    python record_scores.py --stand-in
        records the stand-in reranker's scores (search_store.rerank_score), which the tests play.
    python record_scores.py --model cross-encoder/ms-marco-MiniLM-L6-v2 --out scores-minilm.json
        records a real cross-encoder's scores, on a computer that has sentence-transformers. The script installs
        nothing; loading the model you name downloads it from Hugging Face the first time, about 91 MB for this one.

The questions are those of QUESTIONS below; the paragraphs are every paragraph of the council. A file of real scores
names its model, so it is never mistaken for the stand-in's.
"""

import argparse
import json
from pathlib import Path

from search_store import COUNCIL, RERANKER, rerank_score

QUESTIONS = [
    "my wheelie bin was not emptied",
    "what does a residents parking permit cost",
    "POL-WST-002",
    "garden waste collected",
    "charge for emptying a second bin",
]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--stand-in", action="store_true", help="record the stand-in reranker")
    which.add_argument("--model", help="a sentence-transformers cross-encoder to record")
    parser.add_argument("--out", help="the file to write: scores.json for the stand-in; required with --model")
    args = parser.parse_args(argv)
    if args.stand_in:
        args.out = args.out or "scores.json"
    elif not args.out or Path(args.out).name.lower() == "scores.json":
        parser.error("--model needs --out with a file of its own, so that scores.json, the stand-in's, is kept")
    paragraphs = [text for *_, texts in COUNCIL for text in texts]
    pairs = [(q, p) for q in QUESTIONS for p in paragraphs]
    if args.stand_in:
        model, scores = RERANKER, [rerank_score(q, p) for q, p in pairs]
        about = "Invented for the course: the council's invented paragraphs scored by the stand-in reranker."
    else:
        try:
            from sentence_transformers import CrossEncoder  # type: ignore[import-not-found]
        except ImportError:
            raise SystemExit(
                "sentence-transformers is not installed. Install PyTorch first (the CPU-only build is enough: "
                "https://pytorch.org/get-started/locally/), then sentence-transformers, then run this again."
            ) from None
        model = args.model
        scores = [float(s) for s in CrossEncoder(model).predict(pairs)]
        about = f"Invented for the course: the council's invented paragraphs scored by {model}, by record_scores.py."
    rows = [{"question": q, "paragraph": p, "score": round(s, 6)} for (q, p), s in zip(pairs, scores, strict=True)]
    Path(args.out).write_text(json.dumps({"_about": about, "model": model, "scores": rows}, indent=1) + "\n")
    print(f"Wrote {len(rows)} scores from {model} to {args.out}")


if __name__ == "__main__":
    main()
