"use client";

import Link from "next/link";
import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { acceptInvitation, readInvitation } from "@/lib/api";

function AcceptForm() {
  const router = useRouter();
  const token = useSearchParams().get("token") || "";
  const [email, setEmail] = useState("");
  const [form, setForm] = useState({ full_name: "", phone: "+91", password: "" });
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  useEffect(() => {
    readInvitation(token)
      .then((row) => setEmail(row.email))
      .catch((err) => setError(err.message));
  }, [token]);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setPending(true);
    setError("");
    try {
      await acceptInvitation({ token, ...form });
      router.replace("/account");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the account");
    } finally {
      setPending(false);
    }
  }

  const field = (key: keyof typeof form, label: string, type = "text") => (
    <label className="mb-3 block text-sm">
      {label}
      <input className="field mt-1" type={type} required value={form[key]} onChange={(event) => setForm({ ...form, [key]: event.target.value })} />
    </label>
  );

  return (
    <main className="grid min-h-screen place-items-center px-4">
      <form onSubmit={submit} className="desk-card w-full max-w-md p-8">
        <p className="text-xs uppercase tracking-[0.2em] text-muted">You are invited</p>
        <h1 className="mb-2 font-display text-4xl leading-none">Create your account</h1>
        <p className="mb-5 text-sm text-muted">{email || (error ? "" : "Checking your invitation…")}</p>
        {email ? (
          <>
            {field("full_name", "Full name")}
            {field("phone", "Phone number, with country code", "tel")}
            {field("password", "Password (8+ characters, letters and numbers)", "password")}
          </>
        ) : null}
        {error ? <p className="mb-3 text-sm text-bad">{error}</p> : null}
        {email ? (
          <button className="rounded-full bg-accent px-5 py-2 font-semibold text-white" disabled={pending} type="submit">
            {pending ? "Creating…" : "Create account"}
          </button>
        ) : (
          <Link className="text-sm underline" href="/login">
            Go to sign in
          </Link>
        )}
      </form>
    </main>
  );
}

export default function AcceptInvitePage() {
  return (
    <Suspense fallback={<p className="p-8">Loading…</p>}>
      <AcceptForm />
    </Suspense>
  );
}
