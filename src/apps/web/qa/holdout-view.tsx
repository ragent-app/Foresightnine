import React, { useState } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MarkdownContent } from "../src/ui/MarkdownContent";
import { ContinuousComparisonView } from "../src/pages/topic/ContinuousComparisonView";
import "../src/styles/index.css";

const fixture = (window as any).__HOLDOUT_CASE__;
const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
function View() {
  const [selected, setSelected] = useState<string | null>(null);
  const [sourceId, setSourceId] = useState<string | null>(null);
  const source = fixture.sources.find((item: any) => item.source_id === sourceId);
  const titles = new Map<string, string>(fixture.sources.map((item: any) => [item.source_id, item.title]));
  return <main style={{padding: 16, maxWidth: 1100, margin: "0 auto", minWidth: 0}}>
    <section aria-label="完整报告" data-testid="full-report"><h1>完整报告</h1><MarkdownContent variant="report" content={fixture.report_markdown} /></section>
    <section aria-label="主题更新" data-testid="topic-update"><h1>主题更新</h1>
      <ContinuousComparisonView topicId={fixture.topic.topic_id} history={fixture.history} selectedSnapshotId={selected}
        onSelectSnapshot={setSelected} sourceTitles={titles} onOpenEvidence={setSourceId} />
    </section>
    {source && <section aria-label="原文" data-testid="source-text"><h2>{source.title}</h2><p>{source.text}</p><button onClick={() => setSourceId(null)}>关闭原文</button></section>}
  </main>;
}
createRoot(document.getElementById("root")!).render(<QueryClientProvider client={qc}><View /></QueryClientProvider>);
