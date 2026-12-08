import { useEffect, useRef, useState } from 'react';

type Frame = { image: HTMLImageElement; time: number };
export function ThumbnailGenerator({ src, start, end, title, generate, onSelect, onClose }: {
  src: string; start: number; end: number; title: string; generate: () => Promise<{ title: string; description: string }>;
  onSelect: (url: string) => void; onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const media = useRef<HTMLVideoElement>(null);
  const [frames, setFrames] = useState<Frame[]>([]);
  const [images, setImages] = useState<string[]>([]);
  const [selected, setSelected] = useState(0);
  const [text, setText] = useState(title);
  const [font, setFont] = useState('sans-serif');
  const [color, setColor] = useState('#ffffff');
  const [background, setBackground] = useState('#13291c');
  const [position, setPosition] = useState('bottom');
  const [style, setStyle] = useState('gradient');
  const [fontSize, setFontSize] = useState(64);
  const [busy, setBusy] = useState(true);
  const [aiBusy, setAiBusy] = useState(false);
  const [error, setError] = useState('');
  const [generation, setGeneration] = useState(0);
  useEffect(() => { dialog.current?.showModal(); }, []);
  useEffect(() => {
    let canceled = false;
    const v = media.current!;
    const controller = new AbortController();
    const wait = (event: string) => new Promise<void>((resolve, reject) => {
      const timer = window.setTimeout(() => finish(new Error('Timed out extracting frames. Retry or choose another interval.')), 20000);
      const done = () => finish();
      const fail = () => finish(new Error('Could not decode thumbnail frames. Try another selection.'));
      const abort = () => finish(new Error('Canceled'));
      function finish(error?: Error) { clearTimeout(timer); v.removeEventListener(event, done); v.removeEventListener('error', fail); controller.signal.removeEventListener('abort', abort); if (error) reject(error); else resolve(); }
      v.addEventListener(event, done, { once: true }); v.addEventListener('error', fail, { once: true }); controller.signal.addEventListener('abort', abort, { once: true });
    });
    async function capture() {
      setBusy(true); setError('');
      try {
        if (v.readyState < 2) await wait('loadeddata');
        const next: Frame[] = [];
        for (let i = 0; i < 4; i++) {
          if (canceled) return;
          const fraction = generation ? .08 + Math.random() * .84 : (i + 1) / 5;
          const time = start + (end - start) * fraction;
          if (Math.abs(v.currentTime - time) > .001) { const ready = wait('seeked'); v.currentTime = time; await ready; }
          if (canceled) return;
          const canvas = document.createElement('canvas'); canvas.width = 1280; canvas.height = 720;
          const ctx = canvas.getContext('2d'); if (!ctx) throw new Error('Canvas is unavailable in this browser.');
          const scale = Math.max(1280 / v.videoWidth, 720 / v.videoHeight);
          ctx.drawImage(v, (1280 - v.videoWidth * scale) / 2, (720 - v.videoHeight * scale) / 2, v.videoWidth * scale, v.videoHeight * scale);
          const image = new Image(); image.src = canvas.toDataURL('image/jpeg', .9); await image.decode();
          next.push({ image, time });
        }
        if (!canceled) { setFrames(next); setSelected(0); }
      } catch (e) { if (!canceled) setError(e instanceof Error ? e.message : 'Thumbnail generation failed.'); }
      finally { if (!canceled) setBusy(false); }
    }
    void capture();
    return () => { canceled = true; controller.abort(); v.pause(); };
  }, [src, start, end, generation]);
  useEffect(() => {
    setImages(frames.map(frame => {
      const canvas = document.createElement('canvas'); canvas.width = 1280; canvas.height = 720;
      const ctx = canvas.getContext('2d')!; ctx.drawImage(frame.image, 0, 0);
      if (text.trim()) {
        const y = position === 'top' ? 70 : position === 'center' ? 280 : 490;
        if (style === 'gradient') {
          const gradient = ctx.createLinearGradient(0, y - 60, 0, y + 210); gradient.addColorStop(0, '#00000000'); gradient.addColorStop(1, '#000000e6'); ctx.fillStyle = gradient; ctx.fillRect(0, y - 60, 1280, 280);
        } else if (style === 'banner') { ctx.fillStyle = background; ctx.fillRect(0, y - 30, 1280, 230); }
        ctx.font = `bold ${fontSize}px ${font}`; ctx.textAlign = 'center'; ctx.textBaseline = 'top'; ctx.fillStyle = color;
        ctx.shadowColor = '#000'; ctx.shadowBlur = 10;
        const lines: string[] = []; let line = '';
        for (const word of text.split(/\s+/)) { const candidate = line ? `${line} ${word}` : word; if (ctx.measureText(candidate).width > 1120 && line) { lines.push(line); line = word; } else line = candidate; }
        if (line) lines.push(line);
        lines.slice(0, 3).forEach((value, index) => ctx.fillText(value + (index === 2 && lines.length > 3 ? '…' : ''), 640, y + index * (fontSize + 6), 1120));
      }
      return canvas.toDataURL('image/jpeg', .92);
    }));
  }, [frames, text, font, color, position, style, background, fontSize]);
  async function aiText() {
    setAiBusy(true); setError('');
    try { const result = await generate(); setText(result.title); }
    catch (e) { setError(e instanceof Error ? e.message : 'AI text generation failed.'); }
    finally { setAiBusy(false); }
  }
  return <dialog ref={dialog} className="clip-editor thumbnail-dialog" aria-labelledby="thumbnail-title" onCancel={onClose}>
    <header><div><small>THUMBNAIL STUDIO</small><h2 id="thumbnail-title">Find your cover frame</h2></div><button aria-label="Close thumbnail generator" onClick={onClose}>×</button></header>
    <p className="preview-note">Four frames from {start.toFixed(2)}–{end.toFixed(2)}s. Choose a cover, customize it, then select or download the 1280 × 720 JPEG.</p>
    <video ref={media} src={src} preload="auto" muted playsInline hidden/>
    <div className="thumbnail-grid" aria-busy={busy}>{images.map((url, i) => <button key={i} disabled={busy} aria-label={`Select thumbnail ${i + 1}`} aria-pressed={selected === i} onClick={() => setSelected(i)}><img src={url} alt={`Frame at ${frames[i]?.time.toFixed(2)} seconds`}/><span>Option {i + 1} · {frames[i]?.time.toFixed(2)}s</span></button>)}</div>
    {busy && <p role="status">Extracting thumbnail frames…</p>}
    <div className="editor-fields"><label>Thumbnail text (optional)<input maxLength={120} value={text} onChange={e => setText(e.target.value)}/></label>
      <div className="control-grid"><label>Style<select value={style} onChange={e => setStyle(e.target.value)}><option value="gradient">Cinematic gradient</option><option value="banner">Color banner</option><option value="clean">Clean text</option></select></label>
      <label>Font<select value={font} onChange={e => setFont(e.target.value)}><option value="sans-serif">Sans serif</option><option value="serif">Serif</option><option value="monospace">Monospace</option></select></label>
      <label>Text placement<select value={position} onChange={e => setPosition(e.target.value)}>{['top', 'center', 'bottom'].map(v => <option key={v}>{v}</option>)}</select></label>
      <label>Font size<input type="range" min="32" max="78" value={fontSize} onChange={e => setFontSize(Number(e.target.value))}/></label>
      <label>Text color<input type="color" value={color} onChange={e => setColor(e.target.value)}/></label><label>Banner color<input type="color" value={background} onChange={e => setBackground(e.target.value)}/></label></div>
      <div className="preview-controls"><button disabled={busy} onClick={() => setGeneration(n => n + 1)}>Regenerate frames</button><button disabled={aiBusy} onClick={() => void aiText()}>{aiBusy ? 'Writing text…' : 'Suggest AI text'}</button></div>
    </div>
    {error && <p className="error-message" role="alert">{error}</p>}
    <footer><button onClick={onClose}>Back to editor</button><div className="preview-controls">{images[selected] && <a className="download-button" href={images[selected]} download="clip-thumbnail.jpg">Download JPEG</a>}<button className="primary-button" disabled={busy || !images[selected]} onClick={() => { onSelect(images[selected]); onClose(); }}>Use this thumbnail</button></div></footer>
  </dialog>;
}
