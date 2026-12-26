import type { AccessibleProject } from './access';
import type { ResultKind, ResultPayload } from './resultTypes';
export interface ProjectLink {
  label: string;
  url: string;
}
export interface Project {
  id: string;
  name: string;
  description: string;
  external_links: ProjectLink[];
  budget_usd: number | null;
  created_at: string;
  role?: string;
}
export interface BudgetItem {
  component: string;
  resource: string;
  limits: Record<string, number>;
  budget_usd: number | null;
}
export interface UsageItem {
  component: string;
  resource: string;
  metrics: Record<string, number>;
  cost_usd: number | null;
  cost_source: 'reported' | 'estimated' | null;
  estimated_cost_usd?: number | null;
  effective_cost_usd?: number | null;
  resolved_cost_source?: 'reported' | 'estimated' | 'unpriced';
  billed_metrics?: string[];
}
export interface PricingRate {
  metric: string;
  unit_size: number;
  usd_per_unit: number;
}
export interface PricingItem {
  resource: string;
  rates: PricingRate[];
}
export interface BudgetBreakdownRow {
  key: string;
  component?: string;
  resource?: string;
  budget_usd: number | null;
  limits: Record<string, number>;
  metrics: Record<string, number>;
  reported_cost_usd: number;
  estimated_cost_usd: number;
  total_cost_usd: number;
  unpriced_items: number;
  resources?: string[];
  components?: string[];
  has_pricing?: boolean;
}
export interface Task {
  version: number;
  assignee_user_id: string | null;
  assignee_name: string | null;
  claimed_by_user_id: string | null;
  claimed_by_token_id: string | null;
  claimed_by_member_user_id: string | null;
  claimed_at: string | null;
  claimant_name: string | null;
  id: string;
  project_id: string;
  title: string;
  description: string;
  agent_instructions?: string;
  status: 'todo' | 'queued' | 'running' | 'done' | 'failed';
  priority: 'p0' | 'p1' | 'p2';
  due_at: string | null;
  budget_usd: number | null;
  budget_breakdown?: BudgetItem[] | null;
  milestone_id?: string | null;
  created_at: string;
  updated_at: string;
}
export interface ExperimentSummary {
  runs_total: number; running: number; completed: number; failed: number; cancelled: number; stale: number;
  cost_usd: number; cost_cny: number; total_cost_usd: number | null; estimated_cost_usd: number;
  unreported_runs: number; unconverted_runs: number; target_runs: number; achieved_runs: number; percent: number | null;
}
export interface Experiment {
  id: string; project_id: string; parent_id: string | null; title: string; description: string;
  config: Record<string, unknown>; task_id: string | null; milestone_id: string | null;
  budget_usd: number | null; budget_cny: number | null; target_runs: number; due_at: string | null;
  created_at: string; updated_at: string; version: number; deleted_at: string | null;
  summary: ExperimentSummary;
}
export interface ExperimentDetail extends Experiment {
  parent: Pick<Experiment, 'id' | 'title'> | null;
  children: Experiment[];
  task: Pick<Task, 'id' | 'title' | 'agent_instructions'> | null;
}
export interface Run {
  id: string;
  project_id: string;
  task_id: string | null;
  parent_run_id: string | null;
  experiment_id?: string | null;
  name: string;
  status: string;
  stage: string;
  total: number | null;
  completed: number;
  cost_usd: number;
  cost_reported: boolean;
  cost_cny: number;
  cny_usd_rate: number | null;
  input_tokens: number;
  output_tokens: number;
  usage_breakdown?: UsageItem[] | null;
  reported_cost_usd?: number;
  estimated_cost_usd?: number;
  unpriced_usage_items?: number;
  config: Record<string, unknown>;
  error: string | null;
  created_at: string;
  heartbeat_at: string;
  finished_at: string | null;
  result_id: string | null;
  is_stale: boolean;
}
export interface Result {
  kind: ResultKind;
  key: string;
  payload: ResultPayload;
  id: string;
  project_id: string;
  run_id: string;
  title: string;
  revision: number;
  status: string;
  created_at: string;
  metrics: Record<string, number | null>;
  counts: Record<string, number>;
  source_config: Record<string, unknown>;
}
export interface DocumentSummary {
  id: string;
  project_id: string;
  title: string;
  kind: 'doc' | 'deck';
  archived_at: string | null;
  version: number;
  updated_at: string;
}
export interface Document extends DocumentSummary {
  content: Record<string, any>;
}
export interface BudgetSummary {
  budget_usd: number | null;
  allocated_usd: number;
  unallocated_usd: number | null;
  reported_run_cost_usd?: number;
  reported_cost_usd?: number;
  estimated_cost_usd?: number;
  run_cost_usd: number;
  expense_cost_usd: number;
  spent_usd: number;
  remaining_usd: number | null;
  unreported_runs: number;
  unpriced_runs?: number;
  unpriced_usage_items?: number;
  unconverted_items: number;
  native_costs: { USD: number; CNY: number };
  task_budgets_set: number;
  task_count: number;
  component_breakdown?: BudgetBreakdownRow[];
  resource_breakdown?: BudgetBreakdownRow[];
}
export type OverviewTask = Pick<Task, 'id' | 'title' | 'status' | 'due_at'>;
export interface OverviewReference {
  id: string;
  title: string;
  authors: string;
  year: number | null;
}
export type OverviewRun = Pick<
  Run,
  | 'id'
  | 'name'
  | 'status'
  | 'stage'
  | 'total'
  | 'completed'
  | 'cost_usd'
  | 'cost_reported'
  | 'cost_cny'
  | 'heartbeat_at'
  | 'is_stale'
  | 'reported_cost_usd'
  | 'estimated_cost_usd'
  | 'unpriced_usage_items'
>;
export interface ProjectOverview {
  project: AccessibleProject;
  documents: DocumentSummary[];
  task_counts: { total: number; done: number };
  upcoming_tasks: OverviewTask[];
  references: OverviewReference[];
  budget: BudgetSummary;
  running_runs: OverviewRun[];
}
export interface Artifact {
  download_url?: string;
  id: string;
  name: string;
  url: string;
  mime: string;
  size: number;
  project_id: string;
  run_id?: string;
}

export interface Milestone {
  id: string;
  project_id: string;
  title: string;
  description: string;
  deliverable: string;
  start_date: string | null;
  due_date: string | null;
  created_at: string;
  updated_at: string;
  version: number;
  deleted_at: string | null;
  status: 'todo' | 'running' | 'done';
  progress: { total: number; done: number; running: number; failed: number; percent: number | null };
  overdue: boolean;
}
export interface MilestoneDetail extends Milestone {
  tasks: (Task & { runs: (Pick<Run, 'id' | 'name' | 'status' | 'completed' | 'total' | 'cost_usd' | 'cost_cny' | 'created_at' | 'finished_at'> & {
    results: Pick<Result, 'id' | 'title' | 'kind' | 'revision' | 'status' | 'key'>[];
  })[] })[];
}
