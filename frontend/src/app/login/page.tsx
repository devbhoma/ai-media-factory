"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { login } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setPending(true);
    setError("");
    try {
      await login(username, password);
      router.replace("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setPending(false);
    }
  }

  return (
    <main className="grid min-h-screen place-items-center px-4">
      <form onSubmit={submit} className="desk-card w-full max-w-md p-8">
        <p className="text-xs uppercase tracking-[0.2em] text-muted">Assignment desk</p>
        <h1 className="mb-6 font-display text-5xl leading-none">Media Factory</h1>
        <label className="mb-3 block text-sm">
          Email or phone number
          <input className="field mt-1" autoComplete="username" required value={username} onChange={(event) => setUsername(event.target.value)} />
        </label>
        <label className="mb-4 block text-sm">
          Password
          <input
            className="field mt-1"
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </label>
        {error ? <p className="mb-3 text-sm text-bad">{error}</p> : null}
        <button className="rounded-full bg-accent px-5 py-2 font-semibold text-white" disabled={pending} type="submit">
          {pending ? "Checking…" : "Enter"}
        </button>
      </form>
    </main>
  );
}
