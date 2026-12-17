"use client";

import { useCallback, useEffect, useState } from "react";
import { Banner, GhostButton, PrimaryButton, StatusBadge } from "@/components/Shell";
import { AuthedImage } from "@/components/media";
import { api } from "@/lib/api";

type Shot = { kind: string; subject: string | null; start_s: number; end_s: number; picture: string | null };
type BoardScene = {
  index: number;
  beat: string;
  duration_s: number;
  place: string;
  engine: string;
  lines: Array<{ speaker: string; text: string }>;
  characters: string[];
  objects: string[];
  undrawn: string[];
  shots: Shot[];
};
type Board = { script_id: string; video_type: string; built_at: string; duration_s: number; scenes: BoardScene[]; notes: string[] };

const SHOT_LABELS: Record<string, string> = {
  establishing: "Wide", medium: "Medium", close: "Close-up", reaction: "Reaction", two_shot: "Two-shot", wide: "Wide", scene: "Scene",
};

/** Every shot as a picture with its lines, built in seconds before the full render. */
export function Storyboard({ scriptId, version }: { scriptId: string; version: string }) {
  const [board, setBoard] = useState<Board | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setBoard(await api<Board>(`/api/scripts/${scriptId}/storyboard`));
    } catch {
      setBoard(null);
    }
  }, [scriptId]);

  useEffect(() => {
    load();
  }, [load]);

  async function build() {
    setBusy(true);
    setError("");
    try {
      setBoard(await api<Board>(`/api/scripts/${scriptId}/storyboard`, { method: "POST" }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "The storyboard could not be made");
    } finally {
      setBusy(false);
    }
  }

  const undrawnCount = board?.scenes.reduce((sum, scene) => sum + scene.undrawn.length, 0) || 0;

  return (
    <section className="desk-card space-y-3 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="font-display text-2xl">Storyboard</h2>
          <p className="text-sm text-muted">Every shot with its lines, in seconds, before the full render. Check who is on screen and what is drawn.</p>
        </div>
        {board ? (
          <GhostButton onClick={build} disabled={busy}>{busy ? "Updating…" : "Update storyboard"}</GhostButton>
        ) : (
          <PrimaryButton onClick={build} disabled={busy}>{busy ? "Making…" : "Make storyboard"}</PrimaryButton>
        )}
      </div>
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {board?.notes.map((note) => <Banner key={note}>{note}</Banner>)}
      {board ? (
        <>
          <p className="text-xs text-muted">
            {board.scenes.length} scenes · {board.scenes.reduce((n, s) => n + s.shots.length, 0)} shots · about {Math.round(board.duration_s)} s
            {undrawnCount ? ` · ${undrawnCount} thing(s) can't be drawn` : ""}
          </p>
          <div className="space-y-4">
            {board.scenes.map((scene) => (
              <article key={scene.index} className="rounded-2xl border border-line p-3">
                <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
                  <span className="font-semibold text-ink">Scene {scene.index + 1}</span>
                  <StatusBadge>{scene.beat}</StatusBadge>
                  <span>{scene.duration_s}s</span>
                  {scene.place ? <span>· {scene.place}</span> : null}
                  {scene.characters.length ? <span>· On screen: {scene.characters.join(", ")}</span> : <span>· No characters on screen</span>}
                </div>
                <div className="mt-2 flex gap-2 overflow-x-auto pb-1">
                  {scene.shots.map((shot, i) => (
                    <figure key={i} className="w-24 shrink-0">
                      {shot.picture ? (
                        <AuthedImage path={`/api/scripts/${scriptId}/storyboard/${shot.picture}`} alt={`Scene ${scene.index + 1} shot ${i + 1}`}
                          className="aspect-[9/16] w-24 rounded-lg border border-line object-cover" version={`${version}-${board.built_at}`} />
                      ) : (
                        <div className="grid aspect-[9/16] w-24 place-items-center rounded-lg border border-dashed border-line text-[10px] text-muted">painted at render</div>
                      )}
                      <figcaption className="mt-1 text-[10px] leading-tight text-muted">
                        {SHOT_LABELS[shot.kind] || shot.kind}{shot.subject ? ` · ${shot.subject}` : ""}<br />{shot.start_s.toFixed(1)}–{shot.end_s.toFixed(1)}s
                      </figcaption>
                    </figure>
                  ))}
                </div>
                <ul className="mt-2 space-y-0.5 text-sm">
                  {scene.lines.map((line, i) => (
                    <li key={i}><span className="text-muted">{line.speaker}:</span> {line.text}</li>
                  ))}
                </ul>
                {scene.undrawn.length ? (
                  <p className="mt-1 text-xs text-warn">Can&apos;t be drawn, left out: {scene.undrawn.join(", ")}</p>
                ) : null}
              </article>
            ))}
          </div>
        </>
      ) : null}
    </section>
  );
}

/** One picture per scene, small: what a reviewer sees before approving a script (nothing until a storyboard exists). */
export function StoryboardStrip({ scriptId, limit = 6 }: { scriptId: string; limit?: number }) {
  const [board, setBoard] = useState<Board | null>(null);

  useEffect(() => {
    let alive = true;
    api<Board>(`/api/scripts/${scriptId}/storyboard`)
      .then((next) => { if (alive) setBoard(next); })
      .catch(() => { if (alive) setBoard(null); });
    return () => { alive = false; };
  }, [scriptId]);

  const frames = (board?.scenes || [])
    .map((scene) => ({ scene, shot: scene.shots.find((shot) => shot.picture) }))
    .filter((item) => item.shot)
    .slice(0, limit);
  if (!frames.length) return null;
  return (
    <div className="mt-3 flex gap-1.5 overflow-x-auto pb-1" aria-label="Storyboard">
      {frames.map(({ scene, shot }) => (
        <div key={scene.index} className="w-16 shrink-0" title={scene.lines.map((line) => line.text).join(" ")}>
          <AuthedImage path={`/api/scripts/${scriptId}/storyboard/${shot!.picture}`} alt={`Scene ${scene.index + 1}`}
            version={board?.built_at} className="aspect-[9/16] w-full rounded-md border border-line object-cover" />
        </div>
      ))}
    </div>
  );
}
