"use client";

/** Videos viewers can already watch play from YouTube, so the copy on this computer can be cleaned up. */
export function playsOnYouTube(episode: { youtube_video_id?: string | null; state?: string | null }) {
  return Boolean(episode.youtube_video_id) && (episode.state === "public" || episode.state === "unlisted");
}

export function YouTubePlayer({ videoId, title, className = "" }: { videoId: string; title?: string | null; className?: string }) {
  return (
    <div className={className}>
      <iframe
        className="aspect-[9/16] w-full rounded-2xl bg-black"
        src={`https://www.youtube-nocookie.com/embed/${encodeURIComponent(videoId)}?rel=0&playsinline=1`}
        title={title || "YouTube video"}
        loading="lazy"
        allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
        referrerPolicy="strict-origin-when-cross-origin"
        allowFullScreen
      />
      <a
        className="mt-1 inline-block text-xs underline"
        href={`https://youtube.com/shorts/${encodeURIComponent(videoId)}`}
        target="_blank"
        rel="noopener noreferrer"
      >
        Open on YouTube ↗
      </a>
    </div>
  );
}
