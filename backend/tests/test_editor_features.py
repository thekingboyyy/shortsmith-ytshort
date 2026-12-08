import json
import shutil

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db, main, storage
from app.config import settings
from app.media import run
from app.rendering import render_clip
from app.schemas import ClipEdit, Options

client = TestClient(main.app)


def job():
    return db.create({'id': 'new-editor', 'status': 'completed', 'source_key': 'new-editor/source',
                      'metadata': {'duration': 90}, 'options': Options().model_dump(),
                      'words': [{'start': 1, 'end': 2, 'word': 'Outside'}, {'start': 20, 'end': 22, 'word': 'Gardening advice'}],
                      'clips': [{'id': '1', 'key': 'new-editor/clip.mp4', 'start': 0, 'end': 30, 'title': 'Old title'}]})


def test_metadata_is_selection_scoped_and_errors_preserve_clip(monkeypatch):
    original = job()
    url = '/api/jobs/new-editor/clips/1/metadata'
    assert client.post(url, json={'start': 10, 'end': 30}).status_code == 503
    assert client.post(url, json={'start': 30, 'end': 40}).status_code == 422
    assert client.post(url, json={'start': 10, 'end': 100}).status_code == 422
    monkeypatch.setenv('LLM_API_KEY', 'test-key')
    settings.cache_clear()
    requests = []
    def post(*args, **kwargs):
        requests.append(kwargs['json'])
        return httpx.Response(200, request=httpx.Request('POST', 'https://provider.test'), json={'choices': [{'message': {'content': json.dumps({'title': 'Grow a better garden', 'description': 'Practical guidance on gardening.', 'hashtags': ['#Gardening'], 'thumbnail_time': 21})}}]})
    monkeypatch.setattr(httpx.Client, 'post', post)
    response = client.post(url, json={'start': 10, 'end': 30})
    assert response.status_code == 200 and response.json()['metadata_method'] == 'llm'
    sent = json.loads(requests[0]['messages'][1]['content'])
    assert sent['transcript'] == 'Gardening advice'
    assert 'Paraphrase' in requests[0]['messages'][0]['content']
    assert db.get('new-editor')['clips'] == original['clips']


def test_extended_options_validate_and_persist(monkeypatch):
    job()
    monkeypatch.setattr(main, 'enqueue', lambda _: None)
    payload = {'start': 10, 'end': 30, 'aspect_ratio': '16:9', 'resolution': 1080, 'speed': 1.5, 'volume': .4,
               'crop_zoom': 1.7, 'crop_x': 25, 'crop_y': 70, 'fade_in': .5, 'fade_out': .8,
               'overlay_text': 'A useful idea', 'overlay_color': '#ffdd00', 'export_format': 'webm', 'quality': 'high'}
    for invalid in [{'speed': 0}, {'aspect_ratio': 'garbage'}, {'crop_x': 101}, {'overlay_color': 'red'}, {'export_format': 'exe'}]:
        assert client.post('/api/jobs/new-editor/clips/1/render', json={**payload, **invalid}).status_code == 422
    assert client.post('/api/jobs/new-editor/clips/1/render', json=payload).status_code == 202
    options = db.get('new-editor')['pending_edit']['options']
    assert all(options[key] == value for key, value in payload.items() if key not in {'start', 'end'})
    assert options['preserve_trim']


@pytest.mark.skipif(not shutil.which('ffmpeg') or not shutil.which('ffprobe'), reason='FFmpeg required')
@pytest.mark.parametrize('aspect,format,size', [('16:9', 'mp4', (640, 360)), ('1:1', 'webm', (360, 360)), ('4:5', 'mp4', (360, 450))])
def test_actual_edited_exports(tmp_path, aspect, format, size):
    source = tmp_path / 'source.mp4'
    run(['ffmpeg', '-nostdin', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=30', '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=16000', '-t', '3', '-c:v', 'libx264', '-c:a', 'aac', str(source)])
    output = tmp_path / f'output.{format}'
    options = Options(aspect_ratio=aspect, export_format=format, resolution=360, reframe='center', speed=2, volume=.3,
                      fade_in=.2, fade_out=.2, crop_zoom=1.3, crop_x=25, overlay_text=r'{hello} \\ test', preserve_trim=True)
    result = render_clip(source, output, [{'start': .5, 'end': 2, 'word': 'Hello'}], {'start': 0, 'end': 3}, options, lambda _: None)
    info = json.loads(run(['ffprobe', '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(output)]))
    video = next(s for s in info['streams'] if s['codec_type'] == 'video')
    assert (video['width'], video['height']) == size
    assert video['codec_name'] == ('vp9' if format == 'webm' else 'h264')
    assert any(s['codec_type'] == 'audio' for s in info['streams'])
    assert abs(float(info['format']['duration']) - 1.5) < .2
    assert result['duration'] == 1.5 and result['caption_words'][0]['start'] == .25
    assert '(hello)' in output.with_suffix('.ass').read_text(encoding='utf-8')


@pytest.mark.skipif(not shutil.which('ffmpeg') or not shutil.which('ffprobe'), reason='FFmpeg required')
def test_thumbnail_upload_and_download(tmp_path):
    job()
    url = '/api/jobs/new-editor/clips/1/thumbnail'
    assert client.post(url, files={'file': ('bad.jpg', b'not an image')}).status_code == 422
    image = tmp_path / 'thumbnail.jpg'
    run(['ffmpeg', '-nostdin', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=green:s=640x360', '-frames:v', '1', str(image)])
    assert client.post(url, files={'file': ('thumbnail.jpg', image.read_bytes(), 'image/jpeg')}).status_code == 200
    saved = db.get('new-editor')['clips'][0]
    assert saved['custom_thumbnail'] and storage.local_path(saved['thumbnail_key']).exists()
    response = client.get(url)
    assert response.status_code == 200 and response.headers['content-type'] == 'image/jpeg'
    assert response.content.startswith(b'\xff\xd8\xff')
