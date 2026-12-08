"""Source intervals and caption timestamps share one edit decision list."""
import re

FILLERS = {"um", "uh", "erm", "hmm"}


def sentences(words):
    result, group = [], []
    for word in words:
        group.append(word)
        if re.search(r"[.!?][\"']?$", word["word"].strip()):
            result.append({"start": group[0]["start"], "end": word["end"], "text": " ".join(w["word"].strip() for w in group)})
            group = []
    if group:
        result.append({"start": group[0]["start"], "end": group[-1]["end"], "text": " ".join(w["word"].strip() for w in group)})
    return result


def edit_timeline(words, start, end, remove_pauses=False, preserve_trim=False):
    selected = [dict(w) for w in words if w["end"] > start and w["start"] < end]
    if not selected:
        raise ValueError("The selected interval contains no speech")
    # Remove only unambiguous vocal hesitations, not contextual words like 'like'.
    kept = [w for w in selected if not remove_pauses or re.sub(r"\W", "", w["word"]).lower() not in FILLERS]
    if not kept:
        raise ValueError("The selected interval contains only filler words")
    left, right = max(start, kept[0]["start"] - 0.08), min(end, kept[-1]["end"] + 0.12)
    if preserve_trim and not remove_pauses:
        left, right = start, end
    cuts = []
    if remove_pauses:
        for a, b in zip(kept, kept[1:]):
            between = [w for w in selected if a["end"] <= w["start"] < b["start"] and w not in kept]
            if b["start"] - a["end"] > 0.8 or between:
                cut_start, cut_end = a["end"] + 0.08, b["start"] - 0.08
                if cut_end > cut_start:
                    cuts.append((cut_start, cut_end))
    intervals, cursor = [], left
    for cut_start, cut_end in cuts:
        if cut_start > cursor:
            intervals.append([cursor, min(right, cut_start)])
        cursor = max(cursor, cut_end)
    if right > cursor:
        intervals.append([cursor, right])
    remapped, offset = [], 0.0
    for begin, finish in intervals:
        for word in kept:
            a, b = max(begin, word["start"]), min(finish, word["end"])
            if b > a:
                remapped.append({**word, "start": round(offset + a - begin, 4), "end": round(offset + b - begin, 4)})
        offset += finish - begin
    return intervals, remapped, round(offset, 4)
