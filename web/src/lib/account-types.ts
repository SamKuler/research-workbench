export interface AccountProfile {
  id: string;
  username: string;
  display_name: string;
  is_admin: boolean;
  version: number;
  last_login_at: string | null;
}

export interface AccountSession {
  id: string;
  created_at: string | null;
  last_seen_at: string | null;
  expires_at: string;
  user_agent: string | null;
  ip_address: string | null;
  current: boolean;
}

export interface AdminUser extends AccountProfile {
  disabled_at: string | null;
  project_count: number;
}

export function accountDate(value: string | null): string {
  return value
    ? new Date(value).toLocaleString('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
    : '暂无记录';
}
