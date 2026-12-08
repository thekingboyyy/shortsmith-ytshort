"""Evaluate the production selector against timestamped editorial labels."""
import hashlib
import json
import math
from pathlib import Path

from pydantic import BaseModel, Field, model_validator

from .config import settings
from .schemas import Options
from .selection import candidates, select_moments


class Interval(BaseModel):
    start: float = Field(ge=0, allow_inf_nan=False)
    end: float = Field(gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def ordered(self):
        if self.end <= self.start:
            raise ValueError("An interval must end after it starts")
        return self


class Segment(Interval):
    text: str = Field(min_length=1)


class Label(Interval):
    good: bool
    rationale: str = Field(min_length=1)


class Energy(Interval):
    value: float = Field(ge=0, le=1, allow_inf_nan=False)


class Source(BaseModel):
    id: str = Field(min_length=1)
    duration: float = Field(gt=0, allow_inf_nan=False)
    segments: list[Segment] = Field(min_length=1)
    labels: list[Label] = Field(min_length=1)
    energy_regions: list[Energy] = Field(default_factory=list)

    @model_validator(mode="after")
    def bounds(self):
        for group in (self.segments, self.labels, self.energy_regions):
            ordered = sorted(group, key=lambda item: item.start)
            if any(item.end > self.duration for item in ordered):
                raise ValueError("Intervals must be inside the source")
            if any(left.end > right.start for left, right in zip(ordered, ordered[1:])):
                raise ValueError("Intervals within each group must not overlap")
        if not any(label.good for label in self.labels):
            raise ValueError("Each source needs at least one good label")
        return self


class Dataset(BaseModel):
    version: str
    provenance: str
    options: Options
    sources: list[Source] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_ids(self):
        if len({source.id for source in self.sources}) != len(self.sources):
            raise ValueError("Source IDs must be unique")
        return self


def temporal_iou(left, right):
    intersection = max(0, min(left["end"], right["end"]) - max(left["start"], right["start"]))
    union = max(left["end"], right["end"]) - min(left["start"], right["start"])
    return intersection / union if union > 0 else 0.0


def score_moments(selected, labels, k, threshold=0.5):
    """Rank-order matching; a good label can earn credit only once."""
    good = [label for label in labels if label["good"]]
    remaining = set(range(len(good)))
    hits, ious = [], []
    for clip in selected[:k]:
        best = max(remaining, key=lambda i: temporal_iou(clip, good[i]), default=None)
        overlap = temporal_iou(clip, good[best]) if best is not None else 0
        hit = best is not None and overlap >= threshold
        hits.append(int(hit))
        if hit:
            remaining.remove(best)
            ious.append(overlap)
    dcg = sum(hit / math.log2(rank + 2) for rank, hit in enumerate(hits))
    ideal = sum(1 / math.log2(rank + 2) for rank in range(min(k, len(good))))
    return {
        "precision_at_k": sum(hits) / k,
        "good_recall": len(ious) / len(good) if good else 0.0,
        "ndcg_at_k": dcg / ideal if ideal else 0.0,
        "matched_mean_iou": sum(ious) / len(ious) if ious else 0.0,
        "hits_by_rank": hits + [0] * max(0, k - len(hits)),
        "selected_count": len(selected[:k]),
    }


def evaluate(path: Path, with_llm=False):
    raw = path.read_bytes()
    dataset = Dataset.model_validate_json(raw)
    config = settings()
    modes = ["local"] + (["llm"] if with_llm and config.llm_api_key else [])
    report = {
        "dataset_version": dataset.version,
        "dataset_sha256": hashlib.sha256(raw).hexdigest(),
        "selector_sha256": hashlib.sha256(Path(__file__).with_name("selection.py").read_bytes()).hexdigest(),
        "provenance": dataset.provenance,
        "iou_threshold": 0.5,
        "options": dataset.options.model_dump(),
        "llm": {"status": "requested" if "llm" in modes else "skipped", "reason": None if "llm" in modes else "No API key configured" if with_llm else "Pass --llm to opt in"},
        "results": {},
    }
    if "llm" in modes:
        report["llm"]["model"] = config.llm_model
    for mode in modes:
        rows = []
        for source in dataset.sources:
            segments = [segment.model_dump() for segment in source.segments]
            labels = [label.model_dump() for label in source.labels]
            energy = [0.0] * math.ceil(source.duration)
            for region in source.energy_regions:
                for second in range(math.floor(region.start), math.ceil(region.end)):
                    energy[second] = region.value
            options = dataset.options.model_copy(update={"selection": "local" if mode == "local" else "auto"})
            pool = candidates(segments, source.duration, options, energy)
            chosen, method, warning = select_moments(segments, source.duration, options, energy)
            rows.append({
                "source_id": source.id, "method": method, "warning": warning,
                "metrics": score_moments(chosen, labels, options.clip_count),
                "candidate_good_recall": score_moments(pool, labels, max(1, len(pool)))["good_recall"],
                "selected": chosen,
            })
        names = ["precision_at_k", "good_recall", "ndcg_at_k", "matched_mean_iou"]
        report["results"][mode] = {
            "macro_metrics": {name: sum(row["metrics"][name] for row in rows) / len(rows) for name in names},
            "llm_sources": sum(row["method"] == "llm" for row in rows),
            "fallback_sources": sum(row["method"] != "llm" for row in rows) if mode == "llm" else 0,
            "sources": rows,
        }
        if mode == "llm":
            # Never label a fallback aggregate as a successful LLM comparison.
            report["llm"]["status"] = "completed" if all(row["method"] == "llm" for row in rows) else "fallback_or_mixed"
    return report
