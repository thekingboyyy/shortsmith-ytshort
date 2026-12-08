import { useEffect, useRef, useState } from 'react';
import type { CSSProperties } from 'react';

export type EditorOptions = {
  reframe: string; caption_style: string; captions: boolean; remove_pauses: boolean;
  aspect_ratio: string; resolution: number; export_format: string; quality: string;
  crop_zoom: number; crop_x: number; crop_y: number; speed: number; volume: number;
  fade_in: number; fade_out: number; overlay_text: string; overlay_font: string;
  overlay_color: string; overlay_size: number; overlay_position: string;
};
export type Word = { start: number; end: number; word: string };
export const defaults: EditorOptions = { reframe: 'face', caption_style: 'highlight', captions: true, remove_pauses: false,
  aspect_ratio: '9:16', resolution: 720, export_format: 'mp4', quality: 'standard', crop_zoom: 1, crop_x: 50, crop_y: 50,
  speed: 1, volume: 1, fade_in: 0, fade_out: 0, overlay_text: '', overlay_font: 'DejaVu Sans', overlay_color: '#ffffff', overlay_size: 42, overlay_position: 'top' };

export function ClipPreview({ src, start, end, options: o, words, edits }: {
  src: string; start: number; end: number; options: EditorOptions; words: Word[]; edits: Record<string, string>;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const [time, setTime] = useState(start);
  const [playing, setPlaying] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const duration = (end - start) / o.speed;
  useEffect(() => {
    const v = video.current;
    if (v) { v.pause(); if (v.readyState >= 1) v.currentTime = start; }
  }, [start, end]);
  useEffect(() => { if (video.current) { video.current.playbackRate = o.speed; video.current.volume = Math.min(1, o.volume); } }, [o.speed, o.volume]);
  useEffect(() => {
    if (!playing) return;
    let frame: number;
    function tick() {
      const v = video.current;
      if (v) {
        if (v.currentTime >= end) { v.pause(); if (v.currentTime > end) v.currentTime = end; }
        else if (v.currentTime < start) v.currentTime = start;
        setTime(v.currentTime);
      }
      frame = requestAnimationFrame(tick);
    }
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, start, end]);
  async function toggle() {
    const v = video.current;
    if (!v) return;
    if (playing) v.pause();
    else {
      if (v.currentTime >= end - .03 || v.currentTime < start) v.currentTime = start;
      try { await v.play(); } catch { setError('Playback could not start. Try loading the preview again.'); }
    }
  }
  const relative = Math.max(0, time - start) / o.speed;
  const opacity = Math.min(1, o.fade_in ? relative / o.fade_in : 1, o.fade_out ? (duration - relative) / o.fade_out : 1);
  const active = words.map((w, i) => ({ ...w, word: edits[i] ?? w.word })).filter(w => time >= w.start && time < w.end).map(w => w.word).join(' ');
  const position = { top: '10%', center: '45%', bottom: '85%' }[o.overlay_position];
  return <section className="preview-panel" aria-label="Selected clip preview">
    <div className="preview-heading"><strong>Selection preview</strong><span>{duration.toFixed(2)}s at {o.speed}×</span></div>
    <div className="preview-stage" style={{ aspectRatio: o.aspect_ratio.replace(':', '/'), width: `min(100%, ${380 * Number(o.aspect_ratio.split(':')[0]) / Number(o.aspect_ratio.split(':')[1])}px)` }}>
      <div className="preview-picture" style={{ opacity: Math.max(0, opacity) }}>
        <video key={retry} ref={video} src={src} preload="auto" playsInline
          style={{ objectFit: o.reframe === 'fit' ? 'contain' : 'cover', objectPosition: `${o.crop_x}% ${o.crop_y}%`, transformOrigin: `${o.crop_x}% ${o.crop_y}%`, transform: o.reframe === 'fit' ? undefined : `scale(${o.crop_zoom})` }}
          onLoadedMetadata={() => { const v = video.current; if (v) { v.currentTime = start; v.playbackRate = o.speed; v.volume = Math.min(1, o.volume); } }}
          onCanPlay={() => setLoading(false)} onWaiting={() => setLoading(true)} onPlaying={() => { setPlaying(true); setLoading(false); }}
          onPause={() => setPlaying(false)} onSeeked={() => { if (video.current) setTime(video.current.currentTime); setLoading(false); }}
          onTimeUpdate={() => { const v = video.current; if (v) { if (v.currentTime >= end) { v.pause(); if (v.currentTime > end) v.currentTime = end; } setTime(v.currentTime); } }}
          onError={() => { setLoading(false); setError('The source preview could not load. Check the connection and retry.'); }}/>
        {o.overlay_text && <div className="preview-overlay" style={{ top: position, color: o.overlay_color, fontFamily: o.overlay_font, fontSize: `clamp(10px, ${o.overlay_size / 10}cqw, 48px)` } as CSSProperties}>{o.overlay_text}</div>}
        {o.captions && active && <div className={`preview-caption ${o.caption_style}`}>{active}</div>}
      </div>
      {loading && !error && <span className="preview-loading" role="status">Loading preview…</span>}
    </div>
    {error && <div role="alert" className="error-message">{error}<button onClick={() => { setError(''); setLoading(true); setRetry(v => v + 1); }}>Retry preview</button></div>}
    <div className="preview-controls"><button type="button" disabled={loading || !!error} onClick={() => void toggle()}>{playing ? 'Pause' : 'Play selection'}</button>
      <button type="button" onClick={() => { if (video.current) { video.current.pause(); video.current.currentTime = start; setTime(start); } }}>Restart</button>
      <output aria-label="Preview position">{relative.toFixed(2)} / {duration.toFixed(2)}s</output></div>
    <label className="scrub-label">Scrub selection<input aria-label="Scrub selection" type="range" min={start} max={end} step="0.01" value={Math.min(end, Math.max(start, time))} onChange={e => { const n = Number(e.target.value); if (video.current) video.current.currentTime = n; setTime(n); }}/></label>
    <p className="preview-note">Live preview shows trim, crop, text, speed and visual fades. Face tracking, grouped captions, silence cleanup, audio fades and volume above 100% are applied during rendering.</p>
  </section>;
}
