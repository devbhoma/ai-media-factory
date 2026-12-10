"use client";

import Link from "next/link";
import { PageHeader, WorkflowBar } from "@/components/Shell";
import { StoryList } from "@/components/stories";

export default function StoriesPage() {
  return (
    <div>
      <PageHeader
        kicker="Step 2 · Stories"
        title="Stories library"
        subtitle="Every story across all topics. Review AI drafts, approve the best ones, and send them to scripting in bulk."
        action={
          <Link className="rounded-full border border-line bg-card px-4 py-2 text-sm hover:border-ink/40" href="/topics">
            Generate from a topic →
          </Link>
        }
      />
      <WorkflowBar activeStep={2} />
      <StoryList />
    </div>
  );
}
