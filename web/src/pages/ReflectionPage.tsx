import { useCallback, useEffect, useLayoutEffect, useMemo, useState } from "react";
import {
  Calendar,
  Code2,
  Clock,
  FileText,
  FolderOpen,
  GitBranch,
  LayoutDashboard,
  Loader2,
  Search,
  Target,
  FlaskConical,
  Brain,
} from "lucide-react";
import { api } from "@/lib/api";
import type {
  ReflectionHeatmapResponse,
  ReflectionProject,
  ReflectionSession,
  ReflectionTopicsResponse,
  ReflectionKanbanResponse,
  ReflectionResearchResponse,
} from "@/lib/api";
import { timeAgo } from "@/lib/utils";
import { Button } from "@nous-research/ui/ui/components/button";
import { Card, CardContent, CardHeader, CardTitle } from "@nous-research/ui/ui/components/card";
import { Segmented } from "@nous-research/ui/ui/components/segmented";
import { Badge } from "@nous-research/ui/ui/components/badge";
import { Tabs, TabsTrigger } from "@nous-research/ui/ui/components/tabs";
import { usePageHeader } from "@/contexts/usePageHeader";
import { cn } from "@/lib/utils";

const PERIODS = [
  { label: "1mo", months: 1 },
  { label: "3mo", months: 3 },
  { label: "6mo", months: 6 },
  { label: "12mo", months: 12 },
] as const;

const TASK_TYPE_ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  coding: Code2,
  research: Search,
  writing: FileText,
  planning: Target,
  conversation: LayoutDashboard,
};

const TASK_TYPE_LABELS: Record<string, string> = {
  coding: "Coding",
  research: "Research",
  writing: "Writing",
  planning: "Planning",
  conversation: "Conversation",
};

const PROJECT_TYPE_ICONS: Record<string, React.ComponentType<{ className?: string }>> = {
  project: FolderOpen,
  research: FileText,
  kanban: GitBranch,
};

const PROJECT_TYPE_LABELS: Record<string, string> = {
  project: "Project",
  research: "Research",
  kanban: "Kanban Board",
};

function formatTimeAgo(timestamp: number | null): string {
  if (!timestamp) return "Never";
  return timeAgo(timestamp * 1000);
}

function formatDate(timestamp: number): string {
  return new Date(timestamp * 1000).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function HeatmapCell({
  value,
  maxValue,
  dayLabel,
  hourLabel,
}: {
  value: number;
  maxValue: number;
  dayLabel: string;
  hourLabel: string;
}) {
  const intensity = maxValue > 0 ? Math.min(value / maxValue, 1) : 0;
  const opacity = 0.1 + intensity * 0.9;
  const bgColor = `rgba(59, 130, 246, ${opacity})`;

  return (
    <button
      className="relative aspect-square rounded transition-colors"
      style={{
        backgroundColor: value > 0 ? bgColor : "transparent",
        border: value > 0 ? "none" : "1px dashed var(--border)",
      }}
      title={`${dayLabel} ${hourLabel}:00 — ${value} session${value !== 1 ? "s" : ""}`}
      disabled={value === 0}
    >
      {value > 0 && (
        <span className="absolute bottom-1 right-1 text-[9px] font-medium text-white/90 drop-shadow-sm">
          {value}
        </span>
      )}
    </button>
  );
}

function ProjectCard({ project }: { project: ReflectionProject }) {
  const Icon = PROJECT_TYPE_ICONS[project.type] || FolderOpen;
  const typeLabel = PROJECT_TYPE_LABELS[project.type] || project.type;

  return (
    <Card className="h-full transition-shadow hover:shadow-lg">
      <CardHeader className="pb-2">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <Icon className="h-5 w-5 text-muted-foreground shrink-0" />
            <div className="min-w-0">
              <CardTitle className="text-sm truncate">{project.name}</CardTitle>
              <Badge tone="outline" className="text-xs mt-0.5">
                {typeLabel}
              </Badge>
            </div>
          </div>
          {project.session_count > 0 && (
            <div className="text-right shrink-0">
              <div className="text-2xl font-bold tabular-nums">{project.session_count}</div>
              <div className="text-xs text-muted-foreground">sessions</div>
            </div>
          )}
        </div>
      </CardHeader>
      <CardContent className="pt-0 space-y-3">
        {project.task_counts.total > 0 && (
          <div className="flex items-center gap-3 text-xs">
            <div className="flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full bg-green-500" />
              <span className="text-muted-foreground">{project.task_counts.done} done</span>
            </div>
            <div className="flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full bg-blue-500" />
              <span className="text-muted-foreground">{project.task_counts.in_progress} active</span>
            </div>
            {project.task_counts.blocked > 0 && (
              <div className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-amber-500" />
                <span className="text-muted-foreground">{project.task_counts.blocked} blocked</span>
              </div>
            )}
          </div>
        )}
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span>Last: {formatTimeAgo(project.last_activity)}</span>
          {project.estimated_time_score > 0 && (
            <span className="font-mono tabular-nums">{project.estimated_time_score} msgs</span>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

function SessionRow({
  session,
  projects,
}: {
  session: ReflectionSession;
  projects: ReflectionProject[];
}) {
  const projectMap = useMemo(
    () => new Map(projects.map((p) => [p.id, p])),
    [projects]
  );

  const matchedProjects = session.project_ids
    .map((id) => projectMap.get(id))
    .filter(Boolean) as ReflectionProject[];

  const Icon = TASK_TYPE_ICONS[session.task_type] || LayoutDashboard;

  return (
    <div className="flex items-start gap-3 p-3 rounded-lg hover:bg-muted/30 transition-colors group">
      <Icon className="h-5 w-5 text-muted-foreground/60 shrink-0 mt-0.5" />
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="font-mondwest normal-case text-sm font-medium truncate">
            {session.title || "Untitled"}
          </span>
          <Badge tone="outline" className="text-xs shrink-0">
            {TASK_TYPE_LABELS[session.task_type] || session.task_type}
          </Badge>
        </div>
        <div className="flex items-center gap-3 mt-1 text-xs text-muted-foreground flex-wrap">
          <span className="font-mono tabular-nums">{session.message_count} msgs</span>
          <span>{formatDate(session.started_at)}</span>
          {matchedProjects.length > 0 && (
            <span className="flex items-center gap-1">
              <FolderOpen className="h-3 w-3" />
              {matchedProjects.map((p) => (
                <Badge key={p.id} tone="secondary" className="text-[10px]">
                  {p.name}
                </Badge>
              ))}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

function HeatmapSection({ data }: { data: ReflectionHeatmapResponse }) {
  const maxValue = useMemo(
    () => Math.max(...data.heatmap.flatMap((row) => row), 1),
    [data.heatmap]
  );

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center gap-2">
          <Calendar className="h-5 w-5 text-muted-foreground" />
          <CardTitle className="text-base">Usage Heatmap</CardTitle>
        </div>
        <p className="text-xs text-muted-foreground">
          Sessions by day of week × hour of day ({data.period_months}mo)
        </p>
      </CardHeader>
      <CardContent>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse">
            <thead>
              <tr>
                <th className="w-16 text-left text-xs font-medium text-muted-foreground pb-2" />
                {data.hours.map((h) => (
                  <th
                    key={h}
                    className="w-8 text-center text-[10px] font-mono text-muted-foreground/60 pb-2"
                  >
                    {h.toString().padStart(2, "0")}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.days.map((day, dayIdx) => (
                <tr key={day}>
                  <td className="w-16 text-right text-xs font-medium text-muted-foreground pr-3">
                    {day}
                  </td>
                  {data.hours.map((hour) => (
                    <td key={hour} className="p-0 text-center">
                      <HeatmapCell
                        value={data.heatmap[dayIdx][hour]}
                        maxValue={maxValue}
                        dayLabel={day}
                        hourLabel={hour.toString().padStart(2, "0")}
                      />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </CardContent>
    </Card>
  );
}

function TopicCard({ cluster }: { cluster: { label: string; terms: string[]; weight: number; session_count: number } }) {
  return (
    <Card className="h-full transition-shadow hover:shadow-lg">
      <CardHeader className="pb-2">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <Brain className="h-5 w-5 text-muted-foreground shrink-0" />
            <div className="min-w-0">
              <CardTitle className="text-sm truncate">{cluster.label}</CardTitle>
              <Badge tone="outline" className="text-xs mt-0.5">
                {cluster.terms.length} terms
              </Badge>
            </div>
          </div>
          <div className="text-right shrink-0">
            <div className="text-2xl font-bold tabular-nums">{cluster.session_count}</div>
            <div className="text-xs text-muted-foreground">sessions</div>
          </div>
        </div>
      </CardHeader>
      <CardContent className="pt-0 space-y-3">
        <div className="flex flex-wrap gap-1.5">
          {cluster.terms.slice(1).map((term) => (
            <Badge key={term} tone="secondary" className="text-xs">
              {term}
            </Badge>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}

function TopicTimelineItem({ item }: { item: { month: string; top_terms: [string, number][] } }) {
  return (
    <div className="p-3 rounded-lg hover:bg-muted/30 transition-colors group">
      <div className="flex items-center gap-3 mb-2">
        <Calendar className="h-4 w-4 text-muted-foreground" />
        <span className="font-mondwest normal-case text-sm font-medium">{item.month}</span>
      </div>
      <div className="flex flex-wrap gap-1.5">
        {item.top_terms.slice(0, 8).map(([term, count]) => (
          <Badge key={term} tone="secondary" className="text-xs">
            {term} <span className="font-mono tabular-nums text-muted-foreground">×{count}</span>
          </Badge>
        ))}
      </div>
    </div>
  );
}

function KanbanBoardCard({ board }: { board: { id: string; name: string; description: string; task_counts: Record<string, number>; last_activity: number | null; archived: boolean } }) {
  return (
    <Card className={cn("h-full transition-shadow hover:shadow-lg", board.archived && "opacity-60")}>
      <CardHeader className="pb-2">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <GitBranch className="h-5 w-5 text-muted-foreground shrink-0" />
            <div className="min-w-0">
              <CardTitle className="text-sm truncate">{board.name}</CardTitle>
              <Badge tone="outline" className="text-xs mt-0.5">
                Kanban Board
              </Badge>
            </div>
          </div>
          {board.task_counts.total > 0 && (
            <div className="text-right shrink-0">
              <div className="text-2xl font-bold tabular-nums">{board.task_counts.total}</div>
              <div className="text-xs text-muted-foreground">tasks</div>
            </div>
          )}
        </div>
      </CardHeader>
      <CardContent className="pt-0 space-y-3">
        {board.task_counts.total > 0 && (
          <div className="flex items-center gap-3 text-xs">
            <div className="flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full bg-green-500" />
              <span className="text-muted-foreground">{board.task_counts.done} done</span>
            </div>
            <div className="flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full bg-blue-500" />
              <span className="text-muted-foreground">{board.task_counts.in_progress} active</span>
            </div>
            {board.task_counts.blocked > 0 && (
              <div className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-amber-500" />
                <span className="text-muted-foreground">{board.task_counts.blocked} blocked</span>
              </div>
            )}
          </div>
        )}
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span>Last: {formatTimeAgo(board.last_activity)}</span>
          {board.archived && <Badge tone="outline" className="text-xs">Archived</Badge>}
        </div>
      </CardContent>
    </Card>
  );
}

function ResearchProjectCard({ project }: { project: { id: string; name: string; papers: Array<{title: string}>; findings: Array<{title: string}>; formulations: Array<{title: string}>; file_counts: Record<string, number>; total_size_bytes: number; last_modified: number | null } }) {
  const Icon = FlaskConical;
  return (
    <Card className="h-full transition-shadow hover:shadow-lg">
      <CardHeader className="pb-2">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <Icon className="h-5 w-5 text-muted-foreground shrink-0" />
            <div className="min-w-0">
              <CardTitle className="text-sm truncate">{project.name}</CardTitle>
              <Badge tone="outline" className="text-xs mt-0.5">
                Research
              </Badge>
            </div>
          </div>
          <div className="text-right shrink-0">
            <div className="text-2xl font-bold tabular-nums">{project.papers.length + project.findings.length + project.formulations.length}</div>
            <div className="text-xs text-muted-foreground">documents</div>
          </div>
        </div>
      </CardHeader>
      <CardContent className="pt-0 space-y-3">
        {project.papers.length > 0 && (
          <div className="flex items-center gap-3 text-xs">
            <div className="flex items-center gap-1.5">
              <span className="w-2 h-2 rounded-full bg-blue-500" />
              <span className="text-muted-foreground">{project.papers.length} papers</span>
            </div>
            {project.findings.length > 0 && (
              <div className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-green-500" />
                <span className="text-muted-foreground">{project.findings.length} findings</span>
              </div>
            )}
            {project.formulations.length > 0 && (
              <div className="flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-amber-500" />
                <span className="text-muted-foreground">{project.formulations.length} formulations</span>
              </div>
            )}
          </div>
        )}
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span>Updated: {formatTimeAgo(project.last_modified)}</span>
          <span className="font-mono tabular-nums">
            {Math.round(project.total_size_bytes / 1024)} KB
          </span>
        </div>
      </CardContent>
    </Card>
  );
}

function ReflectionPage() {
  const [periodMonths, setPeriodMonths] = useState(3);
  const [projects, setProjects] = useState<ReflectionProject[]>([]);
  const [sessions, setSessions] = useState<ReflectionSession[]>([]);
  const [heatmap, setHeatmap] = useState<ReflectionHeatmapResponse | null>(null);
  const [topics, setTopics] = useState<ReflectionTopicsResponse | null>(null);
  const [kanban, setKanban] = useState<ReflectionKanbanResponse | null>(null);
  const [research, setResearch] = useState<ReflectionResearchResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [timelineLoading, setTimelineLoading] = useState(false);
  const [timelineOffset, setTimelineOffset] = useState(0);
  const [timelineTotal, setTimelineTotal] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const { setAfterTitle, setEnd } = usePageHeader();

  useLayoutEffect(() => {
    setAfterTitle(
      <Segmented<string>
        value={String(periodMonths)}
        onChange={(v) => setPeriodMonths(Number(v))}
        options={PERIODS.map((p) => ({ value: String(p.months), label: p.label }))}
        className="w-72"
      />
    );
    setEnd(null);
    return () => {
      setAfterTitle(null);
      setEnd(null);
    };
  }, [periodMonths, setAfterTitle, setEnd]);

  const loadProjects = useCallback(async () => {
    try {
      const data = await api.getReflectionProjects(periodMonths);
      setProjects(data.projects);
    } catch (e) {
      console.error("Failed to load projects:", e);
    }
  }, [periodMonths]);

  const loadTimeline = useCallback(
    async (offset = 0, append = false) => {
      setTimelineLoading(true);
      try {
        const data = await api.getReflectionTimeline(periodMonths, 50, offset);
        if (append) {
          setSessions((prev) => [...prev, ...data.sessions]);
        } else {
          setSessions(data.sessions);
        }
        setTimelineTotal(data.pagination.total);
        setTimelineOffset(data.pagination.offset + data.pagination.returned);
      } catch (e) {
        console.error("Failed to load timeline:", e);
      } finally {
        setTimelineLoading(false);
      }
    },
    [periodMonths]
  );

  const loadHeatmap = useCallback(async () => {
    try {
      const data = await api.getReflectionHeatmap(periodMonths);
      setHeatmap(data);
    } catch (e) {
      console.error("Failed to load heatmap:", e);
    }
  }, [periodMonths]);

  const loadTopics = useCallback(async () => {
    try {
      const data = await api.getReflectionTopics(periodMonths);
      setTopics(data);
    } catch (e) {
      console.error("Failed to load topics:", e);
    }
  }, [periodMonths]);

  const loadKanban = useCallback(async () => {
    try {
      const data = await api.getReflectionKanban();
      setKanban(data);
    } catch (e) {
      console.error("Failed to load kanban:", e);
    }
  }, []);

  const loadResearch = useCallback(async () => {
    try {
      const data = await api.getReflectionResearch();
      setResearch(data);
    } catch (e) {
      console.error("Failed to load research:", e);
    }
  }, []);

  useEffect(() => {
    setLoading(true);
    setError(null);
    Promise.all([
      loadProjects(),
      loadTimeline(0, false),
      loadHeatmap(),
      loadTopics(),
      loadKanban(),
      loadResearch(),
    ])
      .catch(() => setError("Failed to load reflection data"))
      .finally(() => setLoading(false));
  }, [loadProjects, loadTimeline, loadHeatmap, loadTopics, loadKanban, loadResearch]);

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (error) {
    return (
      <Card className="border-destructive/50">
        <CardContent className="py-8 text-center">
          <p className="text-destructive">{error}</p>
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      {/* Project Index */}
      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <LayoutDashboard className="h-5 w-5 text-muted-foreground" />
              <CardTitle className="text-base">Project Index</CardTitle>
            </div>
            <span className="text-sm text-muted-foreground">
              {projects.length} projects · {projects.filter((p) => p.session_count > 0).length} active
            </span>
          </div>
        </CardHeader>
        <CardContent>
          <div className="max-h-64 overflow-y-auto">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3 p-1">
              {projects.map((project) => (
                <ProjectCard key={project.id} project={project} />
              ))}
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Tabs for additional views */}
      <Tabs defaultValue="topics">
        {(active, setActive) => (
          <>
            <div className="flex gap-2 mb-4">
              <TabsTrigger active={active === "topics"} value="topics" onClick={() => setActive("topics")}>
                <Brain className="h-4 w-4 mr-2" />
                Topic Map
              </TabsTrigger>
              <TabsTrigger active={active === "kanban"} value="kanban" onClick={() => setActive("kanban")}>
                <GitBranch className="h-4 w-4 mr-2" />
                Kanban Boards
              </TabsTrigger>
              <TabsTrigger active={active === "research"} value="research" onClick={() => setActive("research")}>
                <FlaskConical className="h-4 w-4 mr-2" />
                Research Index
              </TabsTrigger>
              <TabsTrigger active={active === "timeline"} value="timeline" onClick={() => setActive("timeline")}>
                <Clock className="h-4 w-4 mr-2" />
                Timeline
              </TabsTrigger>
            </div>

            {active === "topics" && topics && (
              <div className="space-y-6">
                {/* Topic Clusters */}
                <Card>
                  <CardHeader>
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <Brain className="h-5 w-5 text-muted-foreground" />
                        <CardTitle className="text-base">Topic Clusters</CardTitle>
                      </div>
                      <span className="text-sm text-muted-foreground">
                        {topics.clusters.length} clusters · {topics.total_sessions} sessions
                      </span>
                    </div>
                  </CardHeader>
                  <CardContent>
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
                      {topics.clusters.map((cluster) => (
                        <TopicCard key={cluster.label} cluster={cluster} />
                      ))}
                    </div>
                  </CardContent>
                </Card>

                {/* Top Terms */}
                <Card>
                  <CardHeader>
                    <div className="flex items-center gap-2">
                      <Search className="h-5 w-5 text-muted-foreground" />
                      <CardTitle className="text-base">Top Terms</CardTitle>
                    </div>
                  </CardHeader>
                  <CardContent>
                    <div className="flex flex-wrap gap-2">
                      {topics.top_terms.slice(0, 30).map(([term, count]) => (
                        <Badge key={term} tone="secondary" className="text-xs">
                          {term} <span className="font-mono tabular-nums text-muted-foreground">×{count}</span>
                        </Badge>
                      ))}
                    </div>
                  </CardContent>
                </Card>

                {/* Topic Timeline */}
                <Card>
                  <CardHeader>
                    <div className="flex items-center gap-2">
                      <Calendar className="h-5 w-5 text-muted-foreground" />
                      <CardTitle className="text-base">Topics Over Time</CardTitle>
                    </div>
                  </CardHeader>
                  <CardContent>
                    <div className="space-y-3">
                      {topics.timeline.map((item) => (
                        <TopicTimelineItem key={item.month} item={item} />
                      ))}
                    </div>
                  </CardContent>
                </Card>
              </div>
            )}
            {active === "kanban" && kanban && (
              <div className="space-y-6">
                <Card>
                  <CardHeader>
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <GitBranch className="h-5 w-5 text-muted-foreground" />
                        <CardTitle className="text-base">Kanban Boards</CardTitle>
                      </div>
                      <span className="text-sm text-muted-foreground">
                        {kanban.boards.length} boards · {kanban.boards.filter((b) => !b.archived).length} active
                      </span>
                    </div>
                  </CardHeader>
                  <CardContent>
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3 p-1">
                      {kanban.boards.map((board) => (
                        <KanbanBoardCard key={board.id} board={board} />
                      ))}
                    </div>
                  </CardContent>
                </Card>
              </div>
            )}
            {active === "research" && research && (
              <div className="space-y-6">
                <Card>
                  <CardHeader>
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <FlaskConical className="h-5 w-5 text-muted-foreground" />
                        <CardTitle className="text-base">Research Index</CardTitle>
                      </div>
                      <span className="text-sm text-muted-foreground">
                        {research.projects.length} projects · {research.projects.reduce((acc, p) => acc + p.papers.length + p.findings.length + p.formulations.length, 0)} documents
                      </span>
                    </div>
                  </CardHeader>
                  <CardContent>
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3 p-1">
                      {research.projects.map((project) => (
                        <ResearchProjectCard key={project.id} project={project} />
                      ))}
                    </div>
                  </CardContent>
                </Card>
              </div>
            )}
            {active === "timeline" && (
              <div className="space-y-6">
                {/* Usage Heatmap + Session Timeline */}
                <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                  {/* Heatmap */}
                  {heatmap && <HeatmapSection data={heatmap} />}

                  {/* Session Timeline */}
                  <Card className="lg:col-span-2 flex flex-col">
                    <CardHeader>
                      <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2">
                          <Clock className="h-5 w-5 text-muted-foreground" />
                          <CardTitle className="text-base">Session Timeline</CardTitle>
                        </div>
                        <span className="text-sm text-muted-foreground">
                          {timelineTotal} sessions ({periodMonths}mo)
                        </span>
                      </div>
                    </CardHeader>
                    <CardContent className="flex-1 overflow-hidden">
                      <div className="h-full overflow-y-auto">
                        <div className="space-y-1 p-1 pr-2">
                          {sessions.map((session) => (
                            <SessionRow key={session.id} session={session} projects={projects} />
                          ))}
                        </div>
                      </div>
                      {timelineOffset < timelineTotal && (
                        <div className="flex justify-center p-4 border-t">
                          <Button
                            size="sm"
                            onClick={() => loadTimeline(timelineOffset, true)}
                            disabled={timelineLoading}
                          >
                            {timelineLoading ? (
                              <Loader2 className="h-4 w-4 animate-spin mr-2" />
                            ) : (
                              <>
                                Load more ({timelineTotal - timelineOffset} remaining)
                              </>
                            )}
                          </Button>
                        </div>
                      )}
                    </CardContent>
                  </Card>
                </div>
              </div>
            )}
          </>
        )}
      </Tabs>
    </div>
  );
}

export { ReflectionPage };
