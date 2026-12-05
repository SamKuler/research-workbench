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
  status: 'todo' | 'queued' | 'running' | 'done' | 'failed';
  priority: 'p0' | 'p1' | 'p2';
  due_at: string | null;
  budget_usd: number | null;
  milestone_id?: string | null;
  created_at: string;
  updated_at: string;
}
export interface Run {
  id: string;
  project_id: string;
  task_id: string | null;
  parent_run_id: string | null;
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
export interface Document {
  id: string;
  project_id: string;
  title: string;
  kind: 'doc' | 'deck';
  archived_at: string | null;
  content: Record<string, any>;
  version: number;
  updated_at: string;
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
