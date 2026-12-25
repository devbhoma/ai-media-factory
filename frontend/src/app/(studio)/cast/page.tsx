"use client";

import { ShowTabs } from "@/components/ChannelTabs";
import { CastManager, useStudioShows } from "@/components/series";
import { PageHeader } from "@/components/Shell";

export default function CastPage() {
  const studio = useStudioShows();
  return (
    <div>
      <ShowTabs />
      <PageHeader kicker="Shows" title="Characters" subtitle="Everyone who plays in your shows, and which show they are in." />
      {studio.notice}
      <CastManager studio={studio} />
    </div>
  );
}
