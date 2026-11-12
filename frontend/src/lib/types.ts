// Shapes returned by the FastAPI backend (app/api/serializers.py).

export type Role = "viewer" | "operator" | "admin";

export interface User {
  id: string;
  username: string;
  full_name: string;
  role: Role;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string | null;
}

export interface AgentView {
  key: string;
  name: string;
  title: string;
  description: string;
  color: string;
  enabled: boolean;
  configured: { provider: string | null; model: string | null; effort: string | null };
  effective: { provider: string; model: string; effort: string; provider_configured: boolean };
  tools: { name: string; description: string; sensitive: boolean }[];
  odoo_read: string[];
  odoo_write: string[];
  can_delegate: boolean;
  stats: { tasks_total: number; tasks_by_status: Record<string, number>; tokens: number; running: number };
  updated_at: string | null;
  system_prompt?: Record<string, string>;
  output_schema?: { properties?: Record<string, unknown> };
}

export interface AgentOptions {
  providers: string[];
  efforts: string[];
  anthropic_models: string[];
  defaults: { provider: string; anthropic_model: string; openai_model: string; effort: string };
}

export type Basis = "verified_document" | "system_data" | "assumption";

export interface Finding {
  statement: string;
  basis: Basis;
  sources?: { document_id: string; chunk_id: string; page?: number | null; document_name?: string | null }[];
  data_source?: string | null;
}

export interface AgentReport {
  summary: string;
  findings?: Finding[];
  metrics?: { label: string; value: number; unit?: string | null }[];
  recommendations?: string[];
  open_questions?: string[];
  confidence?: string;
  [extra: string]: unknown;
}

export interface TaskValidation {
  downgraded: number;
  counts: Record<Basis, number>;
  notes: string[];
  unstructured: boolean;
  data_sources: string[];
  passages_retrieved: number;
  approvals: string[];
}

export interface Task {
  id: string;
  workflow_id: string;
  parent_task_id: string | null;
  key: string;
  agent_key: string;
  origin: "plan" | "agent_request";
  requested_by: string;
  title: string;
  depends_on: string[];
  depth: number;
  attempt: number;
  status: string;
  error: string | null;
  input_tokens: number;
  output_tokens: number;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  instructions?: string;
  result?: AgentReport | null;
  validation?: TaskValidation | null;
  workflow_request?: string;
  tool_calls?: ToolCall[];
}

export interface Step {
  id: string;
  seq: number;
  node: string;
  agent_key: string | null;
  task_id: string | null;
  status: string;
  detail: Record<string, unknown> | null;
  input_tokens: number;
  output_tokens: number;
  duration_ms: number | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface ToolCall {
  id: string;
  workflow_id: string;
  task_id: string | null;
  agent_key: string;
  tool_name: string;
  arguments: Record<string, unknown> | null;
  result_preview: string | null;
  is_error: boolean;
  duration_ms: number;
  created_at: string | null;
}

export interface Workflow {
  id: string;
  conversation_id: string;
  request: string;
  status: string;
  plan: { reasoning?: string; subtasks?: { key: string; agent: string; title: string; depends_on: string[] }[]; direct_response?: string | null } | null;
  final_response: string | null;
  error: string | null;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  agent_calls: number;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface WorkflowDetail extends Workflow {
  live: boolean;
  tasks: Task[];
  steps: Step[];
  tool_calls: ToolCall[];
}

export interface Message {
  id: string;
  conversation_id: string;
  workflow_id: string | null;
  role: "user" | "assistant" | "system";
  sender: string;
  content: string;
  meta: Record<string, unknown> | null;
  created_at: string | null;
}

export interface Conversation {
  id: string;
  title: string;
  archived: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface ConversationDetail extends Conversation {
  messages: Message[];
  active_workflow: Workflow | null;
}

export interface DocumentRow {
  id: string;
  filename: string;
  extension: string;
  size_bytes: number;
  status: "uploaded" | "processing" | "ready" | "failed";
  doc_type: string | null;
  classification_method: string | null;
  classification_confidence: number | null;
  meta: Record<string, any> | null;
  page_count: number | null;
  char_count: number;
  chunk_count: number;
  embedding_model: string | null;
  error: string | null;
  created_at: string | null;
  processed_at: string | null;
  chunks?: { id: string; chunk_index: number; page: number | null; section: string | null; text: string }[];
}

export interface SearchHit {
  chunk_id: string;
  document_id: string;
  document_name: string;
  doc_type: string | null;
  chunk_index: number;
  page: number | null;
  section: string | null;
  score: number;
  text: string;
}

export interface Approval {
  id: string;
  workflow_id: string | null;
  task_id: string | null;
  requested_by_agent: string;
  action_type: string;
  title: string;
  summary: string;
  payload: Record<string, any> | null;
  risk: "low" | "medium" | "high";
  status: string;
  decided_by: string | null;
  decision_note: string | null;
  decided_at: string | null;
  execution_result: Record<string, any> | null;
  created_at: string | null;
}

export interface Report {
  id: string;
  workflow_id: string | null;
  title: string;
  kind: string;
  created_at: string | null;
  data: Record<string, any> | null;
  content?: string;
  preview?: string;
}

export interface NetworkEdge {
  source: string;
  target: string;
  count: number;
  assignments: number;
  consultations: number;
  failed: number;
}

export interface LiveEvent {
  seq: number;
  type: string;
  ts: string;
  workflow_id?: string;
  task_id?: string | null;
  agent?: string | null;
  sender?: string;
  recipient?: string;
  kind?: string;
  text?: string;
  status?: string;
  title?: string;
  tool?: string;
  is_error?: boolean;
  duration_ms?: number;
  node?: string;
  error?: string | null;
  [extra: string]: unknown;
}
