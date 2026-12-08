import React, { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { ArrowDownToLine, ArrowLeft, ArrowRight, AudioLines, Check, ChevronDown, CircleHelp, Clapperboard, Clock3, CloudUpload, Film, FolderOpen, Frame, Layers3, LoaderCircle, Maximize, Plus, ScanFace, Scissors, Settings2, ShieldCheck, Sparkles, Subtitles, WandSparkles, X } from 'lucide-react';
import './styles.css';
import './theme.css';
import { serviceIssue } from './ServiceChecks';
import { AuthShell } from './AuthShell';
import type { User } from './AuthShell';
import { StudioPanel } from './StudioPanel';
import { ClipEditor } from './ClipEditor';
import { ThemeSelect } from './ThemeSelect';
import { api, csrfToken } from './api';
import { QualityControls, defaultQuality } from './QualityControls';

type Clip = { options?: { export_format?: string; aspect_ratio?: string }; id: string; title: string; reason: string; score: number; start: number; end: number; duration: number; url: string; description?: string; hashtags?: string[]; thumbnail_url?: string; framing_warning?: string; metadata_warning?: string; youtube?: { status: string; url?: string } };
type Job = { id: string; name: string; created_at: string; status: string; stage: string; progress: number; message: string; error?: string; attempts?: number; requeue_count?: number; processing_seconds?: number; warning?: string; selection_method?: string; clips: Clip[]; metadata: { duration: number }; options: { duration: number; clip_count: number } };
type Health = { youtube_enabled?: boolean; status: string; queue: boolean; workers: number; ffmpeg: boolean; ffprobe: boolean; storage_ready: boolean; storage: string; llm: boolean; max_upload_mb: number; max_video_seconds: number };
const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
const bytes = (size: number) => size > 1024 ** 3 ? `${(size / 1024 ** 3).toFixed(1)} GB` : `${(size / 1024 ** 2).toFixed(1)} MB`;
async function request<T>(url: string): Promise<T> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Server returned ${response.status}`);
  return response.json();
}

function App({ user }: { user: User }) {
  const [tab, setTab] = useState<'create' | 'library' | 'guide'>('create');
  const [health, setHealth] = useState<Health | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState('');
  const [duration, setDuration] = useState(45);
  const [quality, setQuality] = useState(defaultQuality);
  const [count, setCount] = useState(3);
  const [captions, setCaptions] = useState(true);
  const [reframe, setReframe] = useState('face');
  const [selection, setSelection] = useState('auto');
  const [uploading, setUploading] = useState(false);
  const [uploadPercent, setUploadPercent] = useState(0);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState('');
  const [connectionError, setConnectionError] = useState(false);
  const [connectionAttempt, setConnectionAttempt] = useState(0);
  const [filter, setFilter] = useState('all');
  const input = useRef<HTMLInputElement>(null);
  const xhrRef = useRef<XMLHttpRequest | null>(null);
  const job = jobs.find(j => j.id === active);
  const completed = jobs.reduce((n, j) => n + j.clips.length, 0);

  useEffect(() => {
    let alive = true;
    async function sync() {
      try {
        const [h, j] = await Promise.all([request<Health>('/api/health'), request<Job[]>('/api/jobs')]);
        if (alive) { setHealth(h); setJobs(j); setConnectionError(false); }
      } catch { if (alive) { setConnectionError(true); setHealth(null); } }
    }
    void sync();
    const events = new EventSource('/api/events');
    events.addEventListener('jobs', event => {
      try {
        const next = JSON.parse((event as MessageEvent).data) as Job[];
        if (alive) { setJobs(next); setConnectionError(false); }
      } catch { if (alive) setConnectionError(true); }
    });
    events.addEventListener('health', event => {
      try { if (alive) { setHealth(JSON.parse((event as MessageEvent).data)); setConnectionError(false); } }
      catch { if (alive) setConnectionError(true); }
    });
    events.onerror = () => { if (alive) { setConnectionError(true); void api<{ user: User | null }>('/api/auth/me').then(r => { if (!r.user) window.dispatchEvent(new Event('shortsmith:unauthorized')); }).catch(() => {}); } };
    return () => { alive = false; events.close(); xhrRef.current?.abort(); };
  }, [connectionAttempt]);

  useEffect(() => {
    if (!file) { setPreview(''); return; }
    const url = URL.createObjectURL(file); setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);

  function pick(next?: File) {
    if (!next || uploading) return;
    setError('');
    if (!/\.(mp4|mov|mkv|webm|m4v|avi)$/i.test(next.name)) { setError('Choose an MP4, MOV, MKV, WebM, M4V, or AVI video.'); return; }
    if (next.size > (health?.max_upload_mb ?? 2048) * 1024 ** 2) { setError(`Your video exceeds the ${health?.max_upload_mb ?? 2048} MB upload limit.`); return; }
    setFile(next); setActive(null);
  }

  function generate() {
    if (!file || uploading) return;
    const data = new FormData();
    Object.entries(quality).forEach(([key, value]) => data.append(key, String(value)));
    data.append('file', file); data.append('clip_count', String(count)); data.append('duration', String(duration));
    data.append('captions', String(captions)); data.append('reframe', reframe); data.append('selection', selection);
    const xhr = new XMLHttpRequest(); xhrRef.current = xhr;
    xhr.open('POST', '/api/jobs'); xhr.setRequestHeader('X-CSRF-Token', csrfToken()); xhr.timeout = 30 * 60 * 1000;
    setUploading(true); setUploadPercent(0); setError('');
    xhr.upload.onprogress = event => { if (event.lengthComputable) setUploadPercent(Math.round(event.loaded / event.total * 100)); };
    xhr.onload = () => {
      setUploading(false);
      try {
        const result = JSON.parse(xhr.responseText);
        if (xhr.status >= 400) { setError(typeof result.detail === 'string' ? result.detail : 'Upload rejected. Check your file and settings.'); return; }
        setJobs(current => [result, ...current.filter(j => j.id !== result.id)]); setActive(result.id); setFile(null);
      } catch { setError('The upload could not be completed. Check that the backend is running.'); }
    };
    xhr.onerror = () => { setUploading(false); setError('Connection lost. Please try uploading again.'); };
    xhr.ontimeout = () => { setUploading(false); setError('Upload timed out. Try a smaller video or check your connection.'); };
    xhr.onabort = () => { setUploading(false); setUploadPercent(0); };
    xhr.send(data);
  }

  async function jobAction(id: string, action: 'cancel' | 'retry' | 'pause' | 'resume') {
    const result = await api<Job>(`/api/jobs/${id}/${action}`, { method: 'POST' });
    setJobs(current => current.map(item => item.id === id ? result : item));
  }

  function newProject() { setTab('create'); setActive(null); setError(''); }

  return <div className="app-shell">
    <aside className="sidebar">
      <a className="brand" href="#" onClick={e => { e.preventDefault(); newProject(); }}><span className="brand-mark"><Scissors size={21}/></span>shortsmith<span className="brand-dot">.</span></a>
      <div className="workspace"><span className="workspace-avatar">S</span><div>My workspace<small>Personal studio</small></div><ChevronDown size={14}/></div>
      <div className="nav-label">STUDIO</div>
      <nav aria-label="Main navigation">
        <button className={tab === 'create' ? 'nav-item active' : 'nav-item'} onClick={() => setTab('create')}><WandSparkles size={19}/>Create clips<Plus size={15} className="nav-end"/></button>
        <button className={tab === 'library' ? 'nav-item active' : 'nav-item'} onClick={() => setTab('library')}><FolderOpen size={19}/>My library<span className="nav-count">{completed}</span></button>
        <button className={tab === 'guide' ? 'nav-item active' : 'nav-item'} onClick={() => setTab('guide')}><CircleHelp size={19}/>How it works</button>
      </nav>
      <div className="sidebar-note"><div className="note-art"><Frame size={36}/><Sparkles size={17}/></div><h3>Big ideas. Small format.</h3><p>Your next great short is already in your long video.</p><button onClick={() => setTab('guide')}>Explore the workflow <ArrowRight size={14}/></button></div>
      <div className="sidebar-bottom"><span className={`status-dot ${health?.status === 'ready' ? 'online' : ''}`}/><div>{health?.status === 'ready' ? 'Studio is ready' : 'Setup required'}<small>{health?.storage === 'azure' ? 'Azure Blob Storage' : 'Local workspace'}</small></div><ShieldCheck size={17}/></div>
    </aside>

    <main>
      <header className="topbar"><div>Workspace <span>/</span> <strong>{tab === 'create' ? 'Create clips' : tab === 'library' ? 'My library' : 'How it works'}</strong></div><div className="topbar-right"><ThemeSelect/><StudioPanel user={user}/><span className="private-badge"><ShieldCheck size={13}/> Personal studio</span><span className="profile">S</span></div></header>
      <div className="page">
        {tab === 'create' && <>
          <div className="page-heading"><div><div className="eyebrow"><span/> LESS EDITING. MORE CREATING.</div><h1>Long video. <span>Short story.</span></h1><p>Find the moments that matter. Turn them into shorts worth watching.</p></div><span className="format-badge"><Frame size={15}/> Built for 9:16</span></div>
          {connectionError && <div className="notice" role="status"><CircleHelp size={18}/><span>{health ? "Live job updates were interrupted. Reconnecting to your studio…" : "The studio API could not be reached. Check API logs and service health in Studio status."}</span><button className="text-button" onClick={() => setConnectionAttempt(n => n + 1)}>Reconnect</button></div>}
          {!connectionError && health && health.status !== 'ready' && <div className="notice"><CircleHelp size={18}/><span>{serviceIssue(health)} Open Studio status for service checks.</span></div>}
          {job ? <JobView job={job} onBack={() => setActive(null)} onAction={jobAction} youtubeEnabled={health?.youtube_enabled ?? false}/> : <>
          <div className="creation-grid">
            <section className="panel upload-panel">
              <div className="panel-heading"><div><span className="step-number">01</span><h2>Add your video</h2></div><span>Start with something good</span></div>
              <div className={`dropzone ${dragging ? 'dragging' : ''} ${file ? 'has-file' : ''}`} onDragOver={e => { e.preventDefault(); if (!uploading) setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={e => { e.preventDefault(); setDragging(false); pick(e.dataTransfer.files[0]); }}>
                <input ref={input} type="file" aria-label="Choose a video" accept=".mp4,.mov,.mkv,.webm,.m4v,.avi" onChange={e => { pick(e.target.files?.[0]); e.target.value = ''; }} hidden/>
                {file ? <><div className="source-preview"><video src={preview} controls preload="metadata"/><span className="source-label">SOURCE VIDEO</span></div><div className="file-summary"><div className="file-icon"><Film size={22}/></div><div><strong>{file.name}</strong><span>{bytes(file.size)} · Ready to transform</span></div><button className="icon-button" disabled={uploading} aria-label="Remove video" onClick={() => setFile(null)}><X size={18}/></button></div><button className="text-button" disabled={uploading} onClick={() => input.current?.click()}>Choose a different video</button></> : <>
                  <div className="upload-illustration" aria-hidden="true"><div className="film-card back"><div/><div/><div/></div><div className="film-card front"><Clapperboard size={29}/><div className="fake-timeline"><i/><i/><i/><i/><i/></div></div><span className="upload-bubble"><CloudUpload size={24}/></span><Sparkles className="upload-spark" size={19}/></div>
                  <h3>Your next short starts here</h3><p>Drag & drop a long-form video</p><span className="or-label">or choose one from your computer</span>
                  <button className="dark-button" onClick={() => input.current?.click()}><Plus size={17}/> Browse files</button>
                  <div className="file-types">MP4, MOV, MKV, WebM <span>·</span> Up to {(health?.max_upload_mb ?? 2048) / 1024} GB</div>
                </>}
              </div>
              <div className="upload-footer"><ShieldCheck size={16}/><span>Stored in your configured workspace. You control your files.</span></div>
            </section>

            <section className="panel settings-panel">
              <div className="panel-heading"><div><span className="step-number">02</span><h2>Make it yours</h2></div><Settings2 size={17}/></div>
              <div className="settings-content">
                <label className="field-label" id="duration-label"><Clock3 size={15}/> Clip length <span>Target duration</span></label>
                <div className="segmented" role="group" aria-labelledby="duration-label">{[30, 45, 60].map(value => <button key={value} disabled={uploading} aria-pressed={duration === value} className={duration === value ? 'selected' : ''} onClick={() => setDuration(Math.min(quality.max_duration, Math.max(quality.min_duration, value)))}>{value}s{value === 45 && <span className="tiny-dot"/>}</button>)}</div>
                <div className="setting-row count-row"><label htmlFor="clip-count"><Layers3 size={15}/> Number of clips</label><select id="clip-count" disabled={uploading} value={count} onChange={e => setCount(Number(e.target.value))}>{[1, 2, 3, 4, 5].map(n => <option value={n} key={n}>{n} {n === 1 ? 'clip' : 'clips'}</option>)}</select></div>
                <div className="divider"/>
                <label className="field-label" id="framing-label"><ScanFace size={16}/> Vertical framing</label>
                <div className="framing-options" role="group" aria-labelledby="framing-label">{[{ value: 'face', label: 'Follow face', icon: ScanFace }, { value: 'active', label: 'Active speaker', icon: ScanFace }, { value: 'stacked', label: 'Two speakers', icon: Layers3 }, { value: 'center', label: 'Center crop', icon: Frame }, { value: 'fit', label: 'Fit video', icon: Maximize }].map(({ value, label, icon: Icon }) => <button key={value} disabled={uploading} aria-pressed={reframe === value} className={reframe === value ? 'selected' : ''} onClick={() => setReframe(value)}><Icon size={22}/><span>{label}</span></button>)}</div>
                <p className="field-help">{reframe === 'face' ? 'Tracks the main face and gently follows its movement.' : reframe === 'center' ? 'Keeps the center of the frame in a vertical crop.' : 'Keeps the full picture with black padding.'}</p>
                <div className="setting-row caption-row"><div><label htmlFor="captions"><Subtitles size={17}/> Burned-in captions</label><p>Make every word count, even on mute.</p></div><button id="captions" className={`toggle ${captions ? 'on' : ''}`} role="switch" aria-checked={captions} aria-label="Burned-in captions" disabled={uploading} onClick={() => setCaptions(!captions)}><span>{captions && <Check size={10}/>}</span></button></div>
                <div className="divider"/>
                <QualityControls value={quality} onChange={setQuality} duration={duration} onDuration={setDuration} disabled={uploading}/><div className="setting-row selection-row"><label htmlFor="selection"><Sparkles size={15}/> Moment selection</label><select id="selection" disabled={uploading} value={selection} onChange={e => setSelection(e.target.value)}><option value="auto">{health?.llm ? 'AI + signals' : 'Automatic'}</option><option value="local">Local scoring</option></select></div>
                <p className="field-help">{selection === 'auto' && health?.llm ? 'Transcript excerpts are sent to your configured LLM.' : 'Finds hooks using the transcript and audio energy.'}</p>
              </div>
            </section>
          </div>
          {error && <div className="error-message" role="alert"><CircleHelp size={18}/>{error}<button className="icon-button" aria-label="Dismiss error" onClick={() => setError('')}><X size={17}/></button></div>}
          <div className="generate-bar"><div><span className="output-icon"><Film size={19}/></span><div><strong>{count} potential {count === 1 ? 'clip' : 'clips'}. A whole new audience.</strong><p>720 × 1280 · MP4 · {captions ? 'Captions included' : 'No captions'}</p></div></div><button className="primary-button" disabled={!file || uploading || health?.status !== 'ready'} onClick={generate}>{uploading ? <LoaderCircle size={18} className="spin"/> : <WandSparkles size={18}/>} {uploading ? uploadPercent === 100 ? 'Validating video…' : `Uploading ${uploadPercent}%` : 'Generate shorts'}{!uploading && <ArrowRight size={17}/>}</button></div>
          {uploading && <div className="upload-progress" role="progressbar" aria-label="Upload progress" aria-valuenow={uploadPercent} aria-valuemin={0} aria-valuemax={100}><div style={{ width: `${uploadPercent}%` }}/></div>}
          <section className="workflow"><div className="section-kicker">A LITTLE MAGIC. A SIMPLE WORKFLOW.</div><div className="workflow-items"><Workflow icon={<AudioLines size={20}/>} step="1" title="We listen" text="Whisper turns your audio into precise, timestamped text."/><Workflow icon={<Sparkles size={20}/>} step="2" title="We find the good stuff" text="Smart selection surfaces hooks, insights, and standout moments."/><Workflow icon={<Frame size={20}/>} step="3" title="You get the spotlight" text="Vertical framing and clear captions. Ready for your next upload."/></div></section>
          </>}
        </>}

        {tab === 'library' && <><div className="page-heading"><div><div className="eyebrow"><span/> YOUR CREATIVE ARCHIVE</div><h1>Made for <span>the spotlight.</span></h1><p>Your source videos, processing jobs, and finished shorts in one place.</p></div><button className="dark-button" onClick={newProject}><Plus size={17}/> New video</button></div><div className="library-toolbar"><h2>All projects <span>{jobs.length}</span></h2><select aria-label="Filter projects" value={filter} onChange={e => setFilter(e.target.value)}><option value="all">All statuses</option><option value="completed">Completed</option><option value="processing">In progress</option><option value="failed">Failed</option><option value="canceled">Canceled</option><option value="expired">Expired</option></select></div>{connectionError && <div className="notice">Your library is temporarily unavailable. Start the backend to load your projects.</div>}{jobs.filter(j => filter === 'all' || (filter === 'processing' ? ['queued', 'processing', 'retrying', 'canceling'].includes(j.status) : j.status === filter)).length === 0 ? <div className="empty-library"><FolderOpen size={38}/><h2>{jobs.length ? 'No projects match this filter' : 'Your best moments belong here'}</h2><p>Upload a video to start building your clip library.</p><button className="dark-button" onClick={newProject}>Create your first clips <ArrowRight size={16}/></button></div> : <div className="job-list">{jobs.filter(j => filter === 'all' || (filter === 'processing' ? ['queued', 'processing', 'retrying', 'canceling'].includes(j.status) : j.status === filter)).map(j => <button key={j.id} className="job-row" onClick={() => { setActive(j.id); setTab('create'); }}><span className="job-icon"><Film size={24}/></span><div><strong>{j.name}</strong><small>{new Date(j.created_at).toLocaleDateString()} · {clock(j.metadata.duration)} source · {j.clips.length} clips</small></div><span className={`job-status ${j.status}`}>{j.status === 'processing' ? `${j.progress}%` : j.status}</span><ArrowRight size={18}/></button>)}</div>}</>}

        {tab === 'guide' && <><div className="page-heading"><div><div className="eyebrow"><span/> MEET YOUR NEW EDITING ROUTINE</div><h1>From long-form <span>to can’t-skip.</span></h1><p>A few choices from you. The heavy lifting from your studio.</p></div></div><div className="guide-grid"><section className="panel guide-card"><h2><Clapperboard size={22}/> Your first short</h2><ol><li><strong>Upload a video with clear speech.</strong><p>Choose a source between 30 seconds and {(health?.max_video_seconds ?? 7200) / 60} minutes. Podcasts, interviews, and explainers work well.</p></li><li><strong>Set the shape of your story.</strong><p>Pick a target of 30, 45, or 60 seconds and up to five clips. Clips end near speech boundaries and never overlap.</p></li><li><strong>Choose framing and captions.</strong><p>Follow face works best for one visible speaker. Use Fit video for slides or screen recordings. Captions are placed above the bottom of the frame.</p></li><li><strong>Preview, download, publish.</strong><p>Review each MP4 for framing and transcription accuracy, then upload it through YouTube Studio.</p></li></ol></section><div><section className="panel guide-card"><h2><Settings2 size={21}/> Start your studio</h2><p>With Docker Desktop running, open a terminal in this project:</p><pre>Copy-Item .env.example .env{'\n'}docker compose up --build</pre><p>Open <strong>localhost:3000</strong>. The first processing job downloads the Whisper model; CPU transcription can take several minutes.</p></section><section className="panel guide-card azure-card"><h2><ShieldCheck size={21}/> Your storage, your choice</h2><p>Local storage works out of the box. To use Azure, create a private Blob container and configure the backend in <code>.env</code>.</p><p>Follow <strong>docs/AZURE.md</strong> for the storage account, permissions, and deployment steps.</p><span className="guide-badge">No cloud account required to get started</span></section></div></div></>}
        <footer><span className="footer-brand"><Scissors size={13}/> shortsmith</span><span>A longer story deserves a wider audience.</span><span>Made for your moments <span className="footer-star">✳</span></span></footer>
      </div>
    </main>
  </div>;
}

function Workflow({ icon, step, title, text }: { icon: React.ReactNode; step: string; title: string; text: string }) { return <div className="workflow-item"><span className="workflow-icon">{icon}</span><div><h3><span>0{step}</span> {title}</h3><p>{text}</p></div></div>; }

function JobView({ job, onBack, onAction, youtubeEnabled }: { youtubeEnabled: boolean; job: Job; onBack: () => void; onAction: (id: string, action: 'cancel' | 'retry' | 'pause' | 'resume') => Promise<void> }) {
  const [editing, setEditing] = useState<Clip | null>(null);
  const [pending, setPending] = useState(false);
  const [actionError, setActionError] = useState('');
  async function act(action: 'cancel' | 'retry' | 'pause' | 'resume') {
    setPending(true); setActionError('');
    try { await onAction(job.id, action); }
    catch (error) { setActionError(error instanceof Error ? error.message : 'Connection lost. Please try again.'); }
    finally { setPending(false); }
  }
  async function publish(clip: Clip) {
    if (!window.confirm('Upload this clip privately to your connected YouTube channel? This marks it as not made for kids. Review audience settings in YouTube Studio.')) return;
    setPending(true); setActionError('');
    try { await api(`/api/jobs/${job.id}/clips/${clip.id}/youtube`, { method: 'POST' }); }
    catch (e) { setActionError(e instanceof Error ? e.message : 'Upload failed'); }
    finally { setPending(false); }
  }
  const stages = ['queued', 'analyzing', 'transcribing', 'selecting', 'rendering', 'completed'];
  return <section className="job-view">{editing && <ClipEditor clip={editing} jobId={job.id} sourceDuration={job.metadata.duration} onClose={() => setEditing(null)}/>}<button className="text-button" onClick={onBack}><ArrowLeft size={16}/> Create another video</button><div className="job-title"><div><span className="section-kicker">{job.status === 'completed' ? 'READY FOR YOUR NEXT POST' : 'YOUR VIDEO, IN THE WORKS'}</span><h2>{job.name}</h2></div><span className={`job-status ${job.status}`}>{job.status}</span></div><div className="job-controls">
    {['queued', 'processing', 'retrying', 'paused'].includes(job.status) && <button className="dark-button" disabled={pending} onClick={() => void act('cancel')}>Cancel job</button>}
    {['queued', 'processing', 'retrying'].includes(job.status) && <button className="text-button" disabled={pending} onClick={() => void act('pause')}>Pause</button>}
    {job.status === 'paused' && <button className="primary-button" disabled={pending} onClick={() => void act('resume')}>Resume</button>}
    {job.status === 'failed' && <button className="primary-button" disabled={pending} onClick={() => void act('retry')}>Retry from source</button>}
    <span>{['completed', 'failed', 'canceled'].includes(job.status) && <button className="text-button" disabled={pending} onClick={() => { if (window.confirm('Delete this source and all its exports?')) void api(`/api/jobs/${job.id}`, { method: 'DELETE' }).catch(e => setActionError(e.message)); }}>Delete media</button>} {job.attempts ?? 0} attempts · {job.requeue_count ?? 0} requeues{job.processing_seconds != null && ` · Last attempt: ${job.processing_seconds.toFixed(1)}s`}</span>
    </div>{actionError && <div className="error-message" role="alert">{actionError}</div>}{['canceled', 'expired', 'expiring'].includes(job.status) ? <div className="notice">{job.message}</div> : job.status === 'failed' ? <div className="error-message" role="alert"><CircleHelp size={20}/>{job.error || job.message}</div> : job.status !== 'completed' ? <div className="panel progress-panel"><div className="processing-icon"><Scissors size={29}/></div><h2>{job.message}</h2><p>You can visit your library while we work. This job continues in the background.</p><div className="progress-track" role="progressbar" aria-label="Video processing" aria-valuenow={job.progress} aria-valuemin={0} aria-valuemax={100}><div style={{ width: `${job.progress}%` }}/></div><div className="progress-meta"><span>{job.stage}</span><strong>{job.progress}%</strong></div><div className="stage-list">{['transcribing', 'selecting', 'rendering'].map(stage => <span key={stage} className={stages.indexOf(job.stage) >= stages.indexOf(stage) ? 'reached' : ''}>{stages.indexOf(job.stage) > stages.indexOf(stage) ? <Check size={15}/> : <span className="stage-dot"/>}{stage}</span>)}</div></div> : <><div className="success-note"><Check size={16}/>{job.clips.length} clips ready · {job.selection_method === 'llm' ? 'LLM-assisted selection' : 'Local transcript + audio scoring'}</div>{job.warning && <div className="notice">{job.warning}</div>}<div className="clips-grid">{job.clips.map((clip, i) => <article className="clip-card" key={clip.id}><div className="clip-player" style={{ aspectRatio: clip.options?.aspect_ratio?.replace(":", "/") }}><video controls preload="metadata" src={clip.url}/><span className="clip-number">CLIP {String(i + 1).padStart(2, '0')}</span></div><div className="clip-info"><div className="clip-meta"><span>{clock(clip.start)} – {clock(clip.end)}</span><span>{clip.duration.toFixed(1)}s</span></div><h3>{clip.title}</h3><p>{clip.reason}</p>{clip.framing_warning && <p className="notice">{clip.framing_warning}</p>}{clip.metadata_warning && <p className="notice">{clip.metadata_warning}</p>}<p>{clip.hashtags?.join(" ")}</p><div className="clip-actions"><button className="text-button" onClick={() => setEditing(clip)}>Edit clip</button>{youtubeEnabled && <button className="text-button" disabled={pending || !!clip.youtube} onClick={() => void publish(clip)}>{clip.youtube?.status || "Upload privately"}</button>}<span title="Editorial selection score. Not a prediction of views."><Sparkles size={13}/> {Math.round(clip.score)} <small>selection score</small></span><a className="download-button" href={`${clip.url}?download=true`} download><ArrowDownToLine size={15}/> {(clip.options?.export_format ?? "mp4").toUpperCase()}</a></div></div></article>)}</div></>}</section>;
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><AuthShell>{user => <App user={user}/>}</AuthShell></React.StrictMode>);

