import { useEffect, useRef, useState } from 'react';
import { api, csrfToken } from './api';
import { ClipPreview, defaults } from './ClipPreview';
import type { EditorOptions, Word } from './ClipPreview';
import { ThumbnailGenerator } from './ThumbnailGenerator';

export type EditableClip = { id: string; start: number; end: number; title: string; description?: string; thumbnail_url?: string; hashtags?: string[]; framing_warning?: string; metadata_warning?: string };
export function ClipEditor({ clip, jobId, sourceDuration, onClose }: { clip: EditableClip; jobId: string; sourceDuration: number; onClose: () => void }) {
  const [start, setStart] = useState(clip.start);
  const [end, setEnd] = useState(clip.end);
  const [words, setWords] = useState<Word[]>([]);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [options, setOptions] = useState<EditorOptions>(defaults);
  const [title, setTitle] = useState(clip.title);
  const [description, setDescription] = useState(clip.description ?? '');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [aiBusy, setAiBusy] = useState('');
  const [aiError, setAiError] = useState('');
  const [aiNote, setAiNote] = useState('');
  const [thumbnails, setThumbnails] = useState(false);
  const [thumbnail, setThumbnail] = useState(clip.thumbnail_url ?? '');
  const [customThumbnail, setCustomThumbnail] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const selection = useRef({ start, end });
  const fieldRevision = useRef({ title: 0, description: 0 });
  const source = `/api/jobs/${jobId}/source`;
  const endpoint = `/api/jobs/${jobId}/clips/${clip.id}`;
  const duration = end - start;
  const valid = Number.isFinite(start) && Number.isFinite(end) && start >= 0 && end <= sourceDuration && duration >= 1 && duration <= 180;
  function change<K extends keyof EditorOptions>(key: K, value: EditorOptions[K]) { setOptions(o => ({ ...o, [key]: value })); }
  function trim(which: 'start' | 'end', value: number) {
    if (!Number.isFinite(value)) return;
    const next = which === 'start' ? { start: Math.max(0, Math.min(value, end - 1)), end } : { start, end: Math.min(sourceDuration, Math.max(start + 1, value)) };
    if (next.end - next.start > 180) { if (which === 'start') next.end = next.start + 180; else next.start = next.end - 180; }
    selection.current = next; setStart(next.start); setEnd(next.end); setAiNote('');
  }
  useEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal();
    const controller = new AbortController();
    api<{ words: Word[]; word_edits: Record<string, string>; options: Partial<EditorOptions> }>(`${endpoint}/editor`, { signal: controller.signal })
      .then(data => { setWords(data.words); setEdits(data.word_edits); setOptions({ ...defaults, ...data.options }); setLoaded(true); setError(''); })
      .catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [endpoint, loadAttempt]);
  async function generate() {
    const requested = { start, end };
    const result = await api<{ title: string; description: string }>(`${endpoint}/metadata`, { method: 'POST', body: JSON.stringify(requested) });
    if (selection.current.start !== requested.start || selection.current.end !== requested.end) throw new Error('Selection changed during generation. Generate again for the new selection.');
    return result;
  }
  async function suggest(field: 'title' | 'description' | 'both') {
    setAiBusy(field); setAiError(''); setAiNote('');
    const revision = { ...fieldRevision.current };
    try {
      const result = await generate();
      if (field !== 'description' && revision.title === fieldRevision.current.title) setTitle(result.title);
      if (field !== 'title' && revision.description === fieldRevision.current.description) setDescription(result.description);
      setAiNote('Suggestions generated from this selection. Review accuracy before exporting.');
    } catch (e) { setAiError(e instanceof Error ? e.message : 'AI generation failed. Please try again.'); }
    finally { setAiBusy(''); }
  }
  async function save() {
    setBusy(true); setError('');
    try {
      if (customThumbnail) {
        const blob = await (await fetch(thumbnail)).blob();
        const form = new FormData(); form.append('file', blob, 'thumbnail.jpg');
        const response = await fetch(`${endpoint}/thumbnail`, { method: 'POST', headers: { 'X-CSRF-Token': csrfToken() }, body: form });
        if (!response.ok) { const data = await response.json(); throw new Error(typeof data.detail === 'string' ? data.detail : 'Could not save thumbnail. Please retry.'); }
      }
      await api(`${endpoint}/render`, { method: 'POST', body: JSON.stringify({ start, end, ...options, word_edits: edits, title, description }) });
      onClose();
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not queue render. Please retry.'); }
    finally { setBusy(false); }
  }
  const number = (key: keyof EditorOptions, label: string, min: number, max: number, step: number) => <label>{label}<input type="number" min={min} max={max} step={step} value={Number(options[key])} onChange={e => { const n = e.target.valueAsNumber; if (Number.isFinite(n)) change(key, Math.max(min, Math.min(max, n))); }}/></label>;
  return <dialog ref={dialog} className="clip-editor" aria-labelledby="editor-title" onCancel={e => { if (busy) e.preventDefault(); else onClose(); }}>
    <header><div><small>CLIP EDITOR</small><h2 id="editor-title">Shape your story</h2></div><button aria-label="Close editor" onClick={onClose} disabled={busy}>×</button></header>
    <fieldset disabled={busy || !loaded} className="editor-body"><div className="editor-layout"><div>
      <ClipPreview src={source} start={start} end={end} options={options} words={words} edits={edits}/>
      <section className="editor-fields"><h3>Trim & timeline</h3><div className="control-grid">
        <label>Start time (seconds)<input aria-label="Start time (seconds)" type="number" min="0" max={end - 1} step="0.01" value={start} onChange={e => trim('start', e.target.valueAsNumber)}/></label>
        <label>End time (seconds)<input aria-label="End time (seconds)" type="number" min={start + 1} max={sourceDuration} step="0.01" value={end} onChange={e => trim('end', e.target.valueAsNumber)}/></label></div>
        <label>Trim start · {start.toFixed(2)}s<input aria-label="Trim start" type="range" min="0" max={end - 1} step="0.01" value={start} onChange={e => trim('start', Number(e.target.value))}/></label>
        <label>Trim end · {end.toFixed(2)}s<input aria-label="Trim end" type="range" min={start + 1} max={sourceDuration} step="0.01" value={end} onChange={e => trim('end', Number(e.target.value))}/></label>
        <p className="preview-note">{duration.toFixed(2)} seconds selected · {(duration / options.speed).toFixed(2)} seconds at export speed, before optional silence cleanup. Maximum selection: 180 seconds.</p>
      </section>
      <details open><summary>Framing & size</summary><div className="editor-fields"><div className="control-grid">
        <label>Framing<select value={options.reframe} onChange={e => change('reframe', e.target.value)}>{['face', 'active', 'stacked', 'center', 'fit'].map(v => <option key={v} value={v}>{v === 'center' ? 'Manual crop / center' : v}</option>)}</select></label>
        <label>Aspect ratio<select value={options.aspect_ratio} onChange={e => change('aspect_ratio', e.target.value)}>{['9:16', '16:9', '1:1', '4:5'].map(v => <option key={v}>{v}</option>)}</select></label></div>
        {options.reframe !== 'fit' && <label>Crop zoom · {options.crop_zoom.toFixed(2)}×<input type="range" min="1" max="3" step="0.01" value={options.crop_zoom} onChange={e => change('crop_zoom', Number(e.target.value))}/></label>}
        {options.reframe === 'center' && <><label>Horizontal crop position<input type="range" min="0" max="100" value={options.crop_x} onChange={e => change('crop_x', Number(e.target.value))}/></label><label>Vertical crop position<input type="range" min="0" max="100" value={options.crop_y} onChange={e => change('crop_y', Number(e.target.value))}/></label></>}
      </div></details>
      <details><summary>Playback, audio & fades</summary><div className="editor-fields"><div className="control-grid">{number('speed', 'Playback speed (×)', .5, 2, .05)}{number('volume', 'Audio volume (×)', 0, 2, .05)}{number('fade_in', 'Fade in (seconds)', 0, 5, .1)}{number('fade_out', 'Fade out (seconds)', 0, 5, .1)}</div>
        <label className="check-field"><input type="checkbox" checked={options.remove_pauses} onChange={e => change('remove_pauses', e.target.checked)}/>Remove long pauses and fillers</label></div></details>
      <details><summary>Export settings</summary><div className="editor-fields control-grid"><label>Resolution (short edge)<select value={options.resolution} onChange={e => change('resolution', Number(e.target.value))}>{[360, 480, 720, 1080].map(v => <option key={v} value={v}>{v}p</option>)}</select></label><label>Format<select value={options.export_format} onChange={e => change('export_format', e.target.value)}><option value="mp4">MP4 · H.264 / AAC</option><option value="webm">WebM · VP9 / Opus</option></select></label><label>Quality<select value={options.quality} onChange={e => change('quality', e.target.value)}>{['draft', 'standard', 'high'].map(v => <option key={v}>{v}</option>)}</select></label></div></details>
    </div><div className="editor-fields">
      <section className="metadata-section editor-fields"><div className="preview-heading"><h3>Title & description</h3><button disabled={!!aiBusy || !loaded || !valid} onClick={() => void suggest('both')}>{aiBusy ? 'Generating…' : 'Generate both with AI'}</button></div>
        <p className="preview-note">AI summarizes the selected transcript’s main topic. Your configured LLM receives only this interval’s transcript.</p>
        <label>Title<input maxLength={100} value={title} onChange={e => { fieldRevision.current.title++; setTitle(e.target.value); }}/></label><button className="text-button" disabled={!!aiBusy || !loaded || !valid} onClick={() => void suggest('title')}>Regenerate title</button>
        <label>Description<textarea rows={4} maxLength={5000} value={description} onChange={e => { fieldRevision.current.description++; setDescription(e.target.value); }}/></label><button className="text-button" disabled={!!aiBusy || !loaded || !valid} onClick={() => void suggest('description')}>Regenerate description</button>
        {aiBusy && <p role="status">Writing original suggestions for this selection…</p>}{aiError && <p role="alert" className="error-message">{aiError}</p>}{aiNote && <p role="status" className="preview-note">{aiNote}</p>}
      </section>
      <section className="editor-fields"><div className="preview-heading"><h3>Thumbnail</h3><button onClick={() => setThumbnails(true)} disabled={!valid}>Open thumbnail generator</button></div>{thumbnail && <div className="thumbnail-selected"><img className="suggested-thumbnail" src={thumbnail} alt="Selected thumbnail"/>{customThumbnail && <a href={thumbnail} download="clip-thumbnail.jpg" className="download-button">Download selected JPEG</a>}</div>}</section>
      <details><summary>Captions & text overlay</summary><div className="editor-fields"><label className="check-field"><input type="checkbox" checked={options.captions} onChange={e => change('captions', e.target.checked)}/>Burn captions</label><label>Caption preset<select value={options.caption_style} onChange={e => change('caption_style', e.target.value)}>{['classic', 'highlight', 'bold'].map(v => <option key={v}>{v}</option>)}</select></label>
        <label>Text overlay<input maxLength={200} value={options.overlay_text} onChange={e => change('overlay_text', e.target.value)}/></label><div className="control-grid"><label>Overlay font<select value={options.overlay_font} onChange={e => change('overlay_font', e.target.value)}>{['DejaVu Sans', 'DejaVu Serif', 'DejaVu Sans Mono'].map(v => <option key={v}>{v}</option>)}</select></label><label>Overlay placement<select value={options.overlay_position} onChange={e => change('overlay_position', e.target.value)}>{['top', 'center', 'bottom'].map(v => <option key={v}>{v}</option>)}</select></label>{number('overlay_size', 'Overlay font size', 18, 96, 1)}<label>Overlay color<input type="color" value={options.overlay_color} onChange={e => change('overlay_color', e.target.value)}/></label></div>
        <h3>Caption words</h3><p className="preview-note">Correct spelling while keeping original speech timing.</p><div className="caption-word-list">{words.map((word, i) => word.end > start && word.start < end ? <label key={i}><small>{word.start.toFixed(2)}s</small><input aria-label={`Caption at ${word.start.toFixed(1)} seconds`} maxLength={100} value={edits[i] ?? word.word.trim()} onChange={e => setEdits({ ...edits, [i]: e.target.value })}/></label> : null)}</div></div></details>
    </div></div></fieldset>
    {!loaded && !error && <p role="status">Loading editor…</p>}{error && <p role="alert" className="error-message">{error}{!loaded && <button onClick={() => { setError(''); setLoadAttempt(n => n + 1); }}>Retry editor</button>}</p>}
    <footer><button className="text-button" disabled={busy} onClick={onClose}>Cancel</button><button className="primary-button" disabled={busy || !loaded || !valid} onClick={() => void save()}>{busy ? 'Saving & queuing render…' : 'Render this clip'}</button></footer>
    {thumbnails && <ThumbnailGenerator src={source} start={start} end={end} title={title} generate={generate} onSelect={url => { setThumbnail(url); setCustomThumbnail(true); }} onClose={() => setThumbnails(false)}/>}
  </dialog>;
}
