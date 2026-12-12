import { ArrowUpRight } from "lucide-react";
import { Link } from "react-router-dom";
import { useTopics, useTurnStatuses } from "../../api/queries";
import { useLayout } from "../../ui/AppLayout";
import { fullTopicTitle } from "../../lib/research";

/** Only one resumption cue. Full history and failures live in the sidebar. */
export function RecentResearch() {
  const { collapsed } = useLayout();
  const topics = useTopics();
  const statuses = useTurnStatuses();
  const ordered = [...(topics.data ?? [])].sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at));
  if (!ordered.length) return null;
  const active = new Map(statuses.data?.map(item => [item.topic_id, item.logical_status]));
  const next = ordered.find(item => active.get(item.topic_id) === "awaiting_user")
    ?? ordered.find(item => active.get(item.topic_id) === "running") ?? ordered[0]!;
  const state = active.get(next.topic_id);
  if (!collapsed && state !== "awaiting_user" && state !== "running") return null;
  return <Link to={"/research/" + encodeURIComponent(next.topic_id)} className="resume">
    <ArrowUpRight size={17} aria-hidden="true" />
    <span>{state === "awaiting_user" ? "等待补充" : state === "running" ? "研究中" : "最近更新"} · {fullTopicTitle(next)}</span>
  </Link>;
}
