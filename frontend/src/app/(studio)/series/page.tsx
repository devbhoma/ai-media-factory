"use client";

import { PageHeader } from "@/components/Shell";
import { SeriesManager } from "@/components/series";

export default function SeriesPage() {
  return (
    <div>
      <PageHeader kicker="Channel" title="Series & cast" subtitle="Recurring shows and the characters who appear in every episode." />
      <SeriesManager />
    </div>
  );
}
