"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { PageHeader } from "@/components/Shell";
import { ShowFilter } from "@/components/ShowFilter";
import { StoryList } from "@/components/stories";

import { EpisodeTabs } from "@/components/ChannelTabs";
function StoriesFromUrl() {
  const search = useSearchParams();
  return <StoryList initialStatus={search.get("status") || ""} initialStage={search.get("stage") || ""} />;
}

export default function StoriesPage() {
  return (
    <div>
      <EpisodeTabs />
      <PageHeader
        kicker="Pipeline · Stories"
        title="Stories library"
        subtitle="Every story across all topics. Review AI drafts, approve the best ones, and send them to scripting in bulk."
        action={
          <>
            <ShowFilter />
            <Link className="rounded-full border border-line bg-card px-4 py-2 text-sm hover:border-ink/40" href="/topics">
              Generate from a topic →
            </Link>
          </>
        }
      />
      <Suspense fallback={<p className="text-sm text-muted">Loading stories…</p>}>
        <StoriesFromUrl />
      </Suspense>
    </div>
  );
}
