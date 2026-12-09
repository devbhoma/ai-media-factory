import { Episode, RenderProgress as Progress } from "@/lib/api";

const STEPS = [
  ["narration", "Narration"],
  ["scenes", "Scene clips"],
  ["assembly", "Picture and sound"],
  ["quality", "Quality checks"],
] as const;

export function renderLabel(progress: Progress | null | undefined) {
  switch (progress?.phase) {
    case "queued": return "Waiting for the render worker";
    case "preparing": return "Preparing the render";
    case "narration": return "Generating narration";
    case "scenes": return "Building scene clips";
    case "assembly": return "Assembling picture and mixing sound";
    case "quality": return "Checking picture, sound, and captions";
    case "ready": return "Preview ready";
    default: return "Rendering";
  }
}

function elapsedText(seconds: number) {
  if (seconds < 60) return `${seconds}s`;
  return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
}

export function RenderProgress({ episode, now, stalled }: { episode: Episode; now: number; stalled: boolean }) {
  const progress = episode.render_progress;
  const started = episode.render_started_at ? Date.parse(episode.render_started_at) : now;
  const elapsed = Math.max(0, Math.floor((now - started) / 1000));
  const stage = renderLabel(progress);
  const stepIndex = STEPS.findIndex(([key]) => key === progress?.phase);
  const completed = progress?.completed;
  const total = progress?.total;
  const count = completed != null && total != null;
  const sceneNumber = completed != null ? completed + 1 : 1;
  const retryIn = progress?.provider_retry_at
    ? Math.max(0, Math.ceil((Date.parse(progress.provider_retry_at) - now) / 1000))
    : 0;

  return (
    <section className="desk-card mb-4 space-y-4 p-5" aria-label="Render progress">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-3">
          {!stalled ? <span aria-hidden="true" className="h-4 w-4 shrink-0 rounded-full border-2 border-line border-t-accent motion-safe:animate-spin" /> : null}
          <p className="font-semibold" role="status">{stalled ? "Render progress is overdue" : stage}</p>
        </div>
        <p className="text-sm tabular-nums text-muted">{elapsedText(elapsed)} elapsed</p>
      </div>
      {count ? (
        <div>
          <progress className="block h-2 w-full accent-accent" value={completed} max={total} aria-label={stage} />
          <div className="mt-2 flex flex-wrap justify-between gap-1 text-sm text-muted">
            <span>{completed} of {total} {progress?.phase === "narration" ? "narration lines" : "scene clips"} complete</span>
            {progress?.phase === "scenes" && completed < total && !stalled ? (
              <span>
                {retryIn > 0 ? `Retrying scene ${sceneNumber} illustration in ${retryIn}s`
                  : progress.activity === "encoding" ? `Encoding scene ${sceneNumber}`
                  : `Generating illustration for scene ${sceneNumber}`}
              </span>
            ) : null}
          </div>
        </div>
      ) : null}
      {stalled ? (
        <p className="text-sm text-muted">The render has gone 30 minutes without a progress update. You can retry it below.</p>
      ) : stepIndex >= 0 ? (
        <ol className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
          {STEPS.map(([key, label], index) => (
            <li key={key} aria-current={index === stepIndex ? "step" : undefined}
              className={index === stepIndex ? "font-semibold text-ink" : "text-muted"}>
              {index < stepIndex ? <span aria-label="Complete">✓ </span> : null}{label}
            </li>
          ))}
        </ol>
      ) : null}
    </section>
  );
}
