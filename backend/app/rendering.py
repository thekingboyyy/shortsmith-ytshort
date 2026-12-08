from pathlib import Path

from .captions import write_ass, escape, timestamp
from .media import reframe, run
from .timeline import edit_timeline


def render_clip(source, target, words, moment, options, progress):
    intervals, caption_words, duration = edit_timeline(words, moment["start"], moment["end"], options.remove_pauses, options.preserve_trim)
    ass = target.with_suffix(".ass")
    write_ass(ass, caption_words if options.captions else [], 0, duration, options.caption_style)
    aw, ah = map(int, options.aspect_ratio.split(":"))
    width, height = (720, round(720 * ah / aw / 2) * 2) if aw <= ah else (round(720 * aw / ah / 2) * 2, 720)
    subtitles = ass.read_text(encoding="utf-8").replace("PlayResY: 1280", f"PlayResY: {height}").replace("PlayResX: 720", f"PlayResX: {width}")
    if options.overlay_text.strip():
        alignment = {"top": 8, "center": 5, "bottom": 2}[options.overlay_position]
        color = options.overlay_color[1:]
        color = color[4:6] + color[2:4] + color[0:2]
        tag = f"{{\\an{alignment}\\fn{options.overlay_font}\\fs{options.overlay_size}\\c&H{color}&}}"
        subtitles += f"Dialogue: 1,0:00:00.00,{timestamp(duration)},Default,,30,30,50,,{tag}{escape(options.overlay_text)}\n"
    ass.write_text(subtitles, encoding="utf-8")
    prepared = source
    start, end = intervals[0][0], intervals[-1][1]
    if len(intervals) > 1:
        pieces = []
        for index, (begin, finish) in enumerate(intervals):
            piece = target.with_name(f"{target.stem}-part-{index}.mp4")
            run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", str(begin), "-i", str(source), "-t", str(finish - begin),
                 "-map", "0:v:0", "-map", "0:a:0", "-vf", "fps=30,setsar=1", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(piece)])
            pieces.append(piece)
        listing = target.with_suffix(".concat")
        listing.write_text("".join(f"file '{p.name}'\n" for p in pieces), encoding="utf-8")
        prepared = target.with_suffix(".edited.mp4")
        run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "concat", "-safe", "1", "-i", str(listing), "-c", "copy", str(prepared)])
        start, end = 0, duration
    framed = target.with_name(target.stem + "-framed.mp4")
    warning = reframe(prepared, framed, start, end, options.reframe, ass if options.captions or options.overlay_text else None,
                      lambda f: progress(f * .85), speech=[(w["start"], w["end"]) for w in caption_words], editing=options)
    output_duration = duration / options.speed
    short_edge = round(options.resolution / 2) * 2
    w, h = (short_edge, round(short_edge * ah / aw / 2) * 2) if aw <= ah else (round(short_edge * aw / ah / 2) * 2, short_edge)
    vf = [f"scale={w}:{h}", f"setpts=PTS/{options.speed}", "fps=30"]
    af = [f"atempo={options.speed}", f"volume={options.volume}"]
    for kind, seconds in [("in", options.fade_in), ("out", options.fade_out)]:
        seconds = min(seconds, output_duration)
        if seconds > 0:
            begin = 0 if kind == "in" else output_duration - seconds
            vf.append(f"fade=t={kind}:st={begin}:d={seconds}")
            af.append(f"afade=t={kind}:st={begin}:d={seconds}")
    crf = {"draft": "28", "standard": "21", "high": "17"}[options.quality]
    encoding = ["-c:v", "libx264", "-preset", "fast", "-crf", crf, "-c:a", "aac", "-movflags", "+faststart"]
    if options.export_format == "webm":
        encoding = ["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "6", "-crf", {"draft": "40", "standard": "32", "high": "24"}[options.quality], "-b:v", "0", "-c:a", "libopus"]
    if (options.speed == 1 and options.volume == 1 and options.fade_in == 0 and options.fade_out == 0
            and options.resolution == 720 and options.export_format == "mp4" and options.quality == "standard"):
        framed.replace(target)
    else:
        run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(framed), "-vf", ",".join(vf), "-af", ",".join(af),
             *encoding, "-pix_fmt", "yuv420p", "-shortest", str(target)])
    progress(1)
    return {"duration": round(output_duration, 4), "intervals": intervals, "caption_words": [{**w, "start": w["start"] / options.speed, "end": w["end"] / options.speed} for w in caption_words], "framing_warning": warning}
