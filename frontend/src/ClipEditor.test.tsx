import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ClipEditor } from './ClipEditor';
import { ClipPreview, defaults } from './ClipPreview';

const clip = { id: '1', start: 10, end: 30, title: 'Existing title', description: 'Existing description' };
const editor = { words: [{ start: 11, end: 12, word: 'Hello' }], word_edits: {}, options: {} };
const json = (data: unknown, ok = true) => ({ ok, status: ok ? 200 : 503, json: async () => data });
beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', { configurable: true, value: function (this: HTMLDialogElement) { this.setAttribute('open', ''); } });
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue();
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(editor)));
});

describe('clip editor', () => {
  it('requests suggestions for the changed interval and sends editing settings to render', async () => {
    const fetcher = vi.mocked(fetch);
    render(<ClipEditor clip={clip} jobId="job" sourceDuration={90} onClose={vi.fn()}/>);
    const generate = screen.getByRole('button', { name: 'Generate both with AI' });
    await waitFor(() => expect(generate).toBeEnabled());
    fireEvent.change(screen.getByLabelText('Start time (seconds)'), { target: { value: '12.25' } });
    fetcher.mockResolvedValueOnce(json({ title: 'New topic', description: 'A concise summary' }) as Response);
    fireEvent.click(generate);
    await waitFor(() => expect(screen.getByLabelText('Title')).toHaveValue('New topic'));
    expect(fetcher).toHaveBeenLastCalledWith('/api/jobs/job/clips/1/metadata', expect.objectContaining({ body: JSON.stringify({ start: 12.25, end: 30 }) }));
    fireEvent.change(screen.getByLabelText('Aspect ratio'), { target: { value: '1:1' } });
    fireEvent.change(screen.getByLabelText('Playback speed (×)'), { target: { value: '1.5' } });
    fireEvent.change(screen.getByLabelText('Format'), { target: { value: 'webm' } });
    fireEvent.click(screen.getByRole('button', { name: 'Render this clip' }));
    await waitFor(() => expect(fetcher).toHaveBeenLastCalledWith('/api/jobs/job/clips/1/render', expect.objectContaining({ body: expect.any(String) })));
    const body = JSON.parse(fetcher.mock.calls.at(-1)![1]!.body as string);
    expect(body).toMatchObject({ start: 12.25, end: 30, title: 'New topic', aspect_ratio: '1:1', speed: 1.5, export_format: 'webm' });
  });
  it('preserves editable metadata when AI generation fails', async () => {
    render(<ClipEditor clip={clip} jobId="job" sourceDuration={90} onClose={vi.fn()}/>);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Generate both with AI' })).toBeEnabled());
    vi.mocked(fetch).mockResolvedValueOnce(json({ detail: 'Configure an LLM provider' }, false) as Response);
    fireEvent.click(screen.getByRole('button', { name: 'Regenerate description' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Configure an LLM provider');
    expect(screen.getByLabelText('Description')).toHaveValue('Existing description');
    expect(screen.getByRole('button', { name: 'Render this clip' })).toBeEnabled();
  });
  it('does not apply stale suggestions after trimming or overwrite typing during generation', async () => {
    render(<ClipEditor clip={clip} jobId="job" sourceDuration={90} onClose={vi.fn()}/>);
    const generate = screen.getByRole('button', { name: 'Generate both with AI' });
    await waitFor(() => expect(generate).toBeEnabled());
    let finish!: (value: Response) => void;
    vi.mocked(fetch).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    fireEvent.click(generate);
    fireEvent.change(screen.getByLabelText('End time (seconds)'), { target: { value: '25' } });
    finish(json({ title: 'Stale', description: 'Stale' }) as Response);
    expect(await screen.findByRole('alert')).toHaveTextContent('Selection changed');
    expect(screen.getByLabelText('Title')).toHaveValue('Existing title');
    vi.mocked(fetch).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    fireEvent.click(generate);
    fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'My own title' } });
    finish(json({ title: 'AI title', description: 'Fresh summary' }) as Response);
    await waitFor(() => expect(screen.getByLabelText('Description')).toHaveValue('Fresh summary'));
    expect(screen.getByLabelText('Title')).toHaveValue('My own title');
  });
});

it('bounds playback and seeks to the new selection when either boundary changes', () => {
  const props = { src: '/source', start: 10, end: 30, options: defaults, words: [], edits: {} };
  const { container, rerender } = render(<ClipPreview {...props}/>);
  const video = container.querySelector('video')!;
  Object.defineProperty(video, 'readyState', { configurable: true, value: 4 });
  video.currentTime = 35; fireEvent.timeUpdate(video);
  expect(video.currentTime).toBe(30);
  rerender(<ClipPreview {...props} start={15} end={25}/>);
  expect(video.currentTime).toBe(15);
  fireEvent.change(screen.getByLabelText('Scrub selection'), { target: { value: '20' } });
  expect(video.currentTime).toBe(20);
  expect(screen.getByLabelText('Preview position')).toHaveTextContent('5.00 / 10.00s');
});

