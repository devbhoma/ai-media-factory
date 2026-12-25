"use client";

import { SettingsTabs } from "@/components/ChannelTabs";
import { useCallback, useEffect, useState } from "react";
import { Banner, GhostButton, PageHeader, PrimaryButton, StatusBadge } from "@/components/Shell";
import { api, setToken } from "@/lib/api";

type Me = { email: string; phone: string | null; full_name: string; is_admin: boolean };
type Key = { name: string; saved: boolean; from_server: boolean };
type Member = { id: string; email: string; full_name: string; is_admin: boolean; is_active: boolean };
type Invite = { id: string; email: string; status: string };
type Team = { users: Member[]; invitations: Invite[] };

const KEY_LABELS: Record<string, string> = {
  openai_api_key: "OpenAI API key",
  gemini_api_key: "Gemini API key",
  youtube_api_key: "YouTube Data API key (trend search)",
  azure_speech_key: "Azure Speech key",
  azure_speech_region: "Azure Speech region",
};

export default function AccountPage() {
  const [me, setMe] = useState<Me | null>(null);
  const [keys, setKeys] = useState<Key[]>([]);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [team, setTeam] = useState<Team | null>(null);
  const [email, setEmail] = useState("");
  const [link, setLink] = useState("");
  const [passwords, setPasswords] = useState({ current_password: "", new_password: "" });
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    const user = await api<Me>("/api/auth/me");
    setMe(user);
    setKeys(await api<Key[]>("/api/workspace/keys"));
    if (user.is_admin) setTeam(await api<Team>("/api/admin/users"));
  }, []);

  useEffect(() => {
    load().catch((err) => setError(err.message));
  }, [load]);

  async function run(action: () => Promise<unknown>, done: string) {
    setError("");
    setMessage("");
    try {
      await action();
      await load();
      setMessage(done);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    }
  }

  const saveKeys = (values: Record<string, string>, done: string) =>
    run(async () => {
      await api("/api/workspace/keys", { method: "PUT", body: JSON.stringify({ keys: values }) });
      setDrafts({});
    }, done);

  if (!me) return <p>{error || "Loading account…"}</p>;

  return (
    <div className="space-y-6">
      <SettingsTabs />
      <PageHeader kicker="Settings" title="Account" subtitle={`${me.full_name} · ${me.email}${me.phone ? ` · ${me.phone}` : ""}`} />
      {error ? <Banner tone="bad">{error}</Banner> : null}
      {message ? <Banner tone="good">{message}</Banner> : null}

      <form
        className="desk-card space-y-3 p-5"
        onSubmit={(event) => {
          event.preventDefault();
          const filled = Object.fromEntries(Object.entries(drafts).filter(([, value]) => value.trim()));
          if (Object.keys(filled).length) saveKeys(filled, "Keys saved");
        }}
      >
        <h2 className="font-display text-2xl">Your AI keys</h2>
        <p className="text-sm text-muted">Keys are stored encrypted and are never shown again. Your usage is billed to your own provider account.</p>
        {keys.map((key) => (
          <div key={key.name} className="flex flex-wrap items-end gap-2">
            <label className="min-w-64 flex-1 text-sm">
              {KEY_LABELS[key.name] || key.name}{" "}
              {key.saved ? <StatusBadge tone="good">saved</StatusBadge> : key.from_server ? <StatusBadge>from server</StatusBadge> : null}
              <input
                className="field mt-1"
                type="password"
                autoComplete="off"
                placeholder={key.saved ? "Enter a new value to replace it" : ""}
                value={drafts[key.name] || ""}
                onChange={(event) => setDrafts({ ...drafts, [key.name]: event.target.value })}
              />
            </label>
            {key.saved ? <GhostButton type="button" onClick={() => saveKeys({ [key.name]: "" }, "Key removed")}>Remove</GhostButton> : null}
          </div>
        ))}
        <PrimaryButton type="submit">Save keys</PrimaryButton>
      </form>

      {me.is_admin && team ? (
        <section className="desk-card space-y-3 p-5">
          <h2 className="font-display text-2xl">People</h2>
          <form
            className="flex flex-wrap gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              run(async () => {
                const row = await api<{ link: string }>("/api/admin/invitations", { method: "POST", body: JSON.stringify({ email }) });
                setLink(row.link);
                setEmail("");
              }, "Invitation created. Send them the link below.");
            }}
          >
            <input className="field max-w-xs" type="email" required placeholder="Email address" value={email} onChange={(event) => setEmail(event.target.value)} />
            <PrimaryButton type="submit">Invite</PrimaryButton>
          </form>
          {link ? (
            <div className="flex flex-wrap gap-2">
              <input className="field flex-1" readOnly value={link} onFocus={(event) => event.target.select()} aria-label="Invitation link" />
              <GhostButton type="button" onClick={() => navigator.clipboard.writeText(link)}>Copy</GhostButton>
            </div>
          ) : null}
          <ul className="divide-y divide-line text-sm">
            {team.users.map((user) => (
              <li key={user.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span>
                  {user.full_name} · {user.email} {user.is_admin ? <StatusBadge tone="accent">admin</StatusBadge> : null}{" "}
                  {user.is_active ? null : <StatusBadge tone="bad">disabled</StatusBadge>}
                </span>
                {user.is_admin ? null : (
                  <GhostButton
                    type="button"
                    onClick={() =>
                      run(
                        () => api(`/api/admin/users/${user.id}`, { method: "PATCH", body: JSON.stringify({ is_active: !user.is_active }) }),
                        user.is_active ? "Account disabled" : "Account enabled",
                      )
                    }
                  >
                    {user.is_active ? "Disable" : "Enable"}
                  </GhostButton>
                )}
              </li>
            ))}
            {team.invitations.map((invite) => (
              <li key={invite.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span>
                  {invite.email} <StatusBadge tone="warn">invite {invite.status}</StatusBadge>
                </span>
                <GhostButton type="button" onClick={() => run(() => api(`/api/admin/invitations/${invite.id}`, { method: "DELETE" }), "Invitation removed")}>
                  Remove
                </GhostButton>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <form
        className="desk-card space-y-3 p-5"
        onSubmit={(event) => {
          event.preventDefault();
          run(async () => {
            const row = await api<{ token: string }>("/api/auth/password", { method: "POST", body: JSON.stringify(passwords) });
            setToken(row.token);
            setPasswords({ current_password: "", new_password: "" });
          }, "Password changed. Other devices are signed out.");
        }}
      >
        <h2 className="font-display text-2xl">Change password</h2>
        {(["current_password", "new_password"] as const).map((key) => (
          <label key={key} className="block max-w-sm text-sm">
            {key === "current_password" ? "Current password" : "New password"}
            <input className="field mt-1" type="password" required value={passwords[key]} onChange={(event) => setPasswords({ ...passwords, [key]: event.target.value })} />
          </label>
        ))}
        <PrimaryButton type="submit">Change password</PrimaryButton>
      </form>
    </div>
  );
}
