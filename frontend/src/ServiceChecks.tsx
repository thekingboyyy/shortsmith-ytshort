export type ServiceHealth = { status: string; queue: boolean; workers: number; ffmpeg: boolean; ffprobe: boolean; storage_ready: boolean };

export function serviceIssue(health: ServiceHealth): string {
  if (!health.storage_ready) return 'Storage is not writable or the database is unavailable. Check volume ownership and free disk space.';
  if (!health.queue) return 'Redis is unavailable. Jobs cannot be queued.';
  if (!health.ffmpeg || !health.ffprobe) return 'FFmpeg or FFprobe is missing from the backend.';
  if (!health.workers) return 'No healthy video worker is connected. Check the worker service logs.';
  return '';
}

export function ServiceChecks({ health }: { health: ServiceHealth | null }) {
  const checks = [['API', !!health], ['Redis', !!health?.queue], ['Video worker', !!health?.workers], ['Storage / SQLite', !!health?.storage_ready], ['FFmpeg', !!health?.ffmpeg], ['FFprobe', !!health?.ffprobe]] as const;
  return <div className="service-checks" aria-label="Backend services">{checks.map(([name, ready]) => <div key={name} className="service-check" data-ready={ready}><strong>{name}</strong><span>{ready ? 'Connected' : health ? 'Needs attention' : 'Unavailable'}</span></div>)}</div>;
}
