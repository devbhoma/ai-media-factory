"use client";

import { useEffect, useState } from "react";
import { GhostButton, PrimaryButton } from "@/components/Shell";
import { api } from "@/lib/api";

type AiModels = {
  allowed: boolean;
  running: boolean;
  installed: boolean;
  model: string;
  modes: Array<{ id: string; label: string }>;
  tasks: Array<{ id: string; label: string; mode: string }>;
};

/** Which AI does each writing task: the cloud, or the model on this Mac. */
export function AiModelsCard() {
  const [data, setData] = useState<AiModels | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<AiModels>("/api/ai/models").then(setData).catch(() => {});
  }, []);

  if (!data || !data.allowed) return null;

  async function run(work: () => Promise<string>) {
    setBusy(true);
    setNote("");
    try {
      setNote(await work());
    } catch (err) {
      setNote(err instanceof Error ? err.message : "That did not work");
    } finally {
      setBusy(false);
    }
  }

  const save = () => run(async () => {
    await api("/api/settings", {
      method: "PATCH",
      body: JSON.stringify({ ai_routes: Object.fromEntries(data.tasks.map((task) => [task.id, task.mode])) }),
    });
    return "Saved.";
  });
  const test = () => run(async () => {
    const reply = await api<{ text: string; seconds: number }>("/api/ai/models/test", { method: "POST" });
    return `${reply.text} (${reply.seconds} s)`;
  });

  const status = !data.running
    ? "The local model is off. Start it with: make ollama"
    : data.installed ? `${data.model} is ready on this Mac.` : `${data.model} is not downloaded yet.`;

  return (
    <section className="desk-card mt-5 space-y-3 p-5">
      <h2 className="font-display text-2xl">AI models</h2>
      <p className="text-sm text-muted">{status} Scripts written on this Mac always wait for you to read them.</p>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {data.tasks.map((task) => (
          <label key={task.id} className="text-sm">
            {task.label}
            <select className="field mt-1" value={task.mode}
              onChange={(event) => setData({ ...data, tasks: data.tasks.map((row) => row.id === task.id ? { ...row, mode: event.target.value } : row) })}>
              {data.modes.map((mode) => <option key={mode.id} value={mode.id}>{mode.label}</option>)}
            </select>
          </label>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <PrimaryButton type="button" disabled={busy} onClick={save}>Save AI models</PrimaryButton>
        <GhostButton type="button" disabled={busy || !data.installed} onClick={test}>Test the local model</GhostButton>
        {note ? <span className="text-sm">{note}</span> : null}
      </div>
    </section>
  );
}
