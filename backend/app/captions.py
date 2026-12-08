from pathlib import Path


def timestamp(seconds: float):
    cs = max(0, round(seconds * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def escape(text: str):
    # Strip ASS control syntax from transcription output.
    return text.replace("\\", "＼").replace("{", "(").replace("}", ")").replace("\n", " ").replace("\r", " ")


def write_ass(path: Path, words: list[dict], start: float, end: float, style: str = "classic"):
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 720
PlayResY: 1280
WrapStyle: 0
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,43,&H00FFFFFF,&H00FFFFFF,&H00101010,&H90000000,-1,0,0,0,100,100,0,0,1,3,1,2,60,130,260,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    if style == "bold":
        header = header.replace(",43,", ",51,").replace("1,3,1,2,", "1,5,1,2,")
    selected = [w for w in words if w["end"] > start and w["start"] < end]
    groups, group = [], []
    for word in selected:
        if group and (len(group) >= 6 or word["start"] - group[-1]["end"] > 0.65 or len(" ".join(w["word"] for w in group)) > 32):
            groups.append(group)
            group = []
        group.append(word)
    if group:
        groups.append(group)
    lines = []
    for group in groups:
        begin, finish = max(0, group[0]["start"] - start), min(end - start, group[-1]["end"] - start)
        if finish > begin:
            if style in {"highlight", "bold"}:
                for index, word in enumerate(group):
                    a = max(begin, word["start"] - start)
                    b = min(finish, (group[index + 1]["start"] if index + 1 < len(group) else word["end"]) - start)
                    text = " ".join((r"{\c&H00E5FF&}" if n == index else r"{\c&HFFFFFF&}") + escape(w["word"].strip()) for n, w in enumerate(group))
                    if b > a:
                        lines.append(f"Dialogue: 0,{timestamp(a)},{timestamp(b)},Default,,0,0,0,,{text}\n")
            else:
                text = escape(" ".join(w["word"].strip() for w in group))
                lines.append(f"Dialogue: 0,{timestamp(begin)},{timestamp(finish)},Default,,0,0,0,,{text}\n")
    path.write_text(header + "".join(lines), encoding="utf-8")
