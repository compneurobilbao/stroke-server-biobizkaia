export type Role = 'admin' | 'researcher';

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: Role;
  is_active: boolean;
  storage_used_bytes: number;
  storage_quota_bytes: number | null;
}

export interface LoginResponse {
  access_token: string;
  user: User;
}

export interface MessageResponse {
  message?: string;
}

export interface NotificationItem {
  id: string;
  title: string;
  message: string;
  created_at: string;
  read_at: string | null;
  email_status: string;
  case_id?: string | null;
  pipeline_run_id?: string | null;
}

export interface NotificationPrefs {
  notify_on_processing_completed: boolean;
  notify_on_processing_failed: boolean;
}

export interface AdminDashboard {
  users: { active: number; total: number };
  /** Non-deleted cases by the status of their latest run (`no_run` for a case without runs). */
  cases_by_status: Record<string, number>;
  storage: { used_bytes: number; disk_free_bytes: number };
  generated_at: string;
}

export interface NewUserPayload {
  email: string;
  full_name: string;
  password: string;
  role: Role;
  storage_quota_bytes: number | null;
}
