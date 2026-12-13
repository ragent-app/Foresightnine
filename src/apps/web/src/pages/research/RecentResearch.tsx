import { ChevronRight } from "lucide-react";
import { Link } from "react-router-dom";
import { useTopics, useTurnStatuses } from "../../api/queries";
import { fullTopicTitle } from "../../lib/research";

/** Only one resumption cue. Full history and failures live in the sidebar. */
export function RecentResearch() {
  const topics = useTopics();
  const statuses = useTurnStatuses();
  const ordered = [...(topics.data ?? [])].sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at));
  if (!ordered.length) return null;
  const active = new Map(statuses.data?.map(item => [item.topic_id, item.logical_status]));
  const next = ordered.find(item => active.get(item.topic_id) === "awaiting_user")
    ?? ordered.find(item => active.get(item.topic_id) === "running") ?? ordered[0]!;
  const state = active.get(next.topic_id);
  return <Link state={{ fromWorkspace: true }} to={"/research/" + encodeURIComponent(next.topic_id)} className="resume" title={fullTopicTitle(next)} data-active={state === "awaiting_user" || state === "running" || undefined}>
    <span>{state === "awaiting_user" ? "待补充" : state === "running" ? "研究中" : "继续"} · {fullTopicTitle(next)}</span>
    <ChevronRight size={17} aria-hidden="true" />
  </Link>;
}
