# Listing recognition evaluation (RC-23a)

[Back to the project overview](../README.md)

Run commands from the repository root unless stated otherwise.

`src/eval_matching.py` measures how well today's keyword matcher recognizes which tracked item a Yahoo title refers to, and optionally how well a constrained Claude classifier does.
It never touches the database or the daily jobs, and nothing in production calls the API.
You supply `eval/listing_match/items.json` and a hand-labeled `eval/listing_match/labels.jsonl`; their formats and labeling instructions are in the [labeling guide](../eval/listing_match/README.md).

```bash
python3 src/eval_matching.py                        # keyword arm only, offline and free
python3 src/eval_matching.py --llm                  # prints the request count and an upper-bound cost, then stops
python3 src/eval_matching.py --llm --confirm-spend  # calls the API
python3 src/eval_matching.py --from-predictions eval/runs/<file>.json
```

- The report shows precision, recall, and F1 for four arms: `keyword`, `llm`, `hybrid` (the model decides and keywords are the fail-safe for a failed batch), and `union` (the model can add matches but never veto one).
  It also shows a confusion summary, per-tag slices, a confidence-threshold table, failure counts, tokens, and cost.
  No title text is printed unless you pass `--show-errors`.
- The paid arm needs `--confirm-spend`, and any `--llm` run refuses when the worst-case estimate is over `--max-usd` (default 3.00).
  `--model` accepts the models with a known price, and `--effort` sets the thinking depth.
  The estimate includes one SDK retry per request, so a full 300-title Opus run needs `--max-usd 4`.
- The API key comes from `ANTHROPIC_API_KEY` in your environment or `.env`.
  It is never printed or logged.
- The system prompt lives in `src/prompts/listing_match_v1.md`; you write its instructions below the contract header.
  Create `listing_match_v2.md` for a new idea instead of editing a version that already produced predictions.
- Each paid run writes a predictions file under `eval/runs/` (ignored by git) with no title text in it.
  `--from-predictions` recomputes every metric from it for free, and refuses a file made from different labels or items.
- The `anthropic` package is pinned in `requirements-cli.txt` only, so the Lambda package is unchanged.
- The tests never call the API: they use a scripted fake client and block the network.
