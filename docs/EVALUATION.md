# Selection evaluation

The versioned set in [backend/evaluation/moments.json](../backend/evaluation/moments.json) contains 16 original synthetic English moments across four sources: experiments, an interview, a tutorial, and a panel. Eight are labeled good and eight bad, with an editorial rationale for every label. Each source requests two 30-second clips. Include loud housekeeping, missing context, withheld payoffs, quiet complete stories, and keyword-stuffed negatives to expose simple scoring failures.

These are authored regression fixtures, not independently rated footage. Transcript times and normalized energy values are synthetic. The set measures selection/ranking only, not transcription, captions, framing, or views. It is too small and artificial to support a production-quality claim.

## Run

With the backend's Python 3.11 dependencies installed, from the repository root:

```sh
python scripts/evaluate_selection.py --output evaluation/current.json
```

The default runs the actual production `candidates` and `select_moments` functions in local mode, even when an API key exists. It does not transcribe media or call a provider. The dataset is also included in the backend Docker image:

```sh
docker compose exec -T api python -c "import json; from pathlib import Path; from app.selection_eval import evaluate; print(json.dumps(evaluate(Path('evaluation/moments.json')), indent=2))"
```

Explicitly opt into the configured LLM with:

```sh
python scripts/evaluate_selection.py --llm --output evaluation/with-llm.json
```

This uses the existing `LLM_API_KEY`, `LLM_BASE_URL`, and `LLM_MODEL` settings and sends transcript snippets to that provider. Missing credentials produce an explicit skip. Failed requests use the production graceful fallback and are marked `fallback_or_mixed`; do not describe that aggregate as measured LLM quality. The production selector may also fill a short LLM response with local candidates. No LLM provider is required to run the evaluation or CI.

Use `--dataset path.json` for another labeled set. Validation rejects duplicate source IDs, non-finite timestamps, out-of-bounds/overlapping intervals within each group, and sources without positive labels. Good/bad labels are never sent to the selector or LLM.

## Metrics and baseline

Match selected clips to good labels by temporal intersection-over-union (IoU) of at least 0.5. In selection rank order, each good label can receive credit once; duplicate selections cannot inflate recall. Unlabeled or bad intervals count as misses. The requested `clip_count` is `k`, and missing clips count as misses.

- **Precision@k:** credited selections divided by requested clips.
- **Good recall:** distinct good labels recovered divided by all good labels.
- **NDCG@k:** binary relevance discounted by rank, normalized against the ideal ranking.
- **Matched mean IoU:** average temporal overlap among credited hits; zero when there are none.
- **Candidate good recall:** whether the candidate pool contains the labeled good moments, separating candidate generation problems from ranking problems.

Aggregate metrics are unweighted means across sources. In particular, matched mean IoU includes zero for a source with no hits. The full report preserves per-source metrics, selected intervals, actual method/fallback warnings, dataset hash, selector hash, options, and optional LLM model name.

The checked-in [baseline](../evaluation/baseline.json), generated locally, is:

| Local metric | Value |
| --- | --- |
| Precision@2 | 0.375 |
| Good recall | 0.375 |
| NDCG@2 | 0.2901 |
| Candidate good recall | 1.0 for every source |

Three of eight selected clips match good labels. All good moments exist in the candidate pool; hook-word and energy traps reveal ranking weaknesses. No live LLM run was performed. CI runs the offline evaluation and retains its report without turning this tiny set into a hard quality gate.

## Extend it

Add consented, representative recordings and transcribe them with the production pipeline. Preserve sentence segment timestamps and measured per-second normalized audio energy. Have at least two people independently label self-contained good/bad intervals before looking at model scores, then resolve disagreements and record the labeling procedure. Split by source video into development and held-out sets, and freeze the held-out labels before tuning. Include multiple languages, quiet speakers, interviews, long pauses, overlapping speech, and low-quality audio.

Compare reports only with the same dataset hash, duration/count options, and IoU threshold. Record the selector version and LLM model, and repeat LLM runs to assess variability. Keep changes to labels/version separate from ranking changes so gains can be attributed.
