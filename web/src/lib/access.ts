import type { ComputedRef, InjectionKey } from 'vue';
import type { Project } from './types';

export const memberRoles = ['owner', 'editor', 'runner', 'viewer'] as const;
export type MemberRole = (typeof memberRoles)[number];
export type ProjectRole = MemberRole | 'token';
export type AccessibleProject = Project & { role: ProjectRole };
export const projectRoleKey: InjectionKey<
  ComputedRef<ProjectRole | undefined>
> = Symbol('projectRole');

export const accountKey: InjectionKey<ComputedRef<string | undefined>> = Symbol('account');

export const roleLabels: Record<ProjectRole, string> = {
  owner: '项目管理员',
  editor: '研究协作者',
  runner: '实验执行者',
  viewer: '查看者',
  token: 'API Token',
};

export interface Account {
  ok: true;
  id: string;
  username: string;
  display_name: string;
  is_admin: boolean;
  version: number;
  last_login_at: string | null;
  project_id?: string;
}

export function canEditProject(role: string | null | undefined): boolean {
  return role === 'owner' || role === 'editor';
}

export function canRun(role: string | null | undefined): boolean {
  return canEditProject(role) || role === 'runner';
}
