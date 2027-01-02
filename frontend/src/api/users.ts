import { apiDelete, apiGet, apiPost, apiPut } from "./client";

export type PanelUser = {
  id: number;
  username: string;
  role: string;
  /** Name of a role made here; the two fixed ones are translated. */
  role_name: string | null;
  is_active: boolean;
  must_change_password: boolean;
  created_at: string;
  last_login_at: string | null;
  own: boolean;
  /** False for oneself, and for somebody who may do more. */
  may_change: boolean;
};
/** `roles`: what this user may give to others. */
export type UserList = { users: PanelUser[]; roles: { key: string; name: string | null }[] };
/** The password is in no other answer. */
export type NewPassword = { user: PanelUser; password: string };

export const USERS_KEY = ["users"];
export const USER_ERRORS = [
  "auth.forbidden",
  "auth.confirm_password",
  "role.more_than_own",
  "role.not_found",
  "user.invalid_username",
  "user.exists",
  "user.own",
  "user.last_admin",
  "user.not_found",
] as const;

export const USERNAME = /^[a-z0-9][a-z0-9._-]{2,63}$/;

export const usersApi = {
  list: () => apiGet<UserList>("/users"),
  create: (body: { username: string; role: string }) => apiPost<NewPassword>("/users", body),
  setRole: (id: number, role: string) => apiPut<PanelUser>(`/users/${id}/role`, { role }),
  setActive: (id: number, active: boolean) => apiPut<PanelUser>(`/users/${id}/active`, { active }),
  newPassword: (id: number) => apiPost<NewPassword>(`/users/${id}/password`),
  remove: (id: number) => apiDelete(`/users/${id}`),
};
