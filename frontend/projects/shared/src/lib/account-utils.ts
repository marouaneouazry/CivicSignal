export const ROLE_LABELS_FR: Readonly<Record<string, string>> = {
  CITIZEN: 'Citoyen',
  ADMIN: 'Administrateur',
  MANAGER: 'Gestionnaire municipal',
  AGENT: 'Agent municipal',
};

const ROLE_PRIORITY = ['ADMIN', 'MANAGER', 'AGENT', 'CITIZEN'] as const;

export const PHONE_PATTERN = /^\+?[0-9][0-9 .()-]*$/;

export function formatRoleLabel(roles?: readonly string[] | null): string {
  if (!Array.isArray(roles) || roles.length === 0) return 'Utilisateur';
  for (const preferred of ROLE_PRIORITY) {
    if (roles.includes(preferred)) {
      return ROLE_LABELS_FR[preferred];
    }
  }
  const first = roles[0];
  return ROLE_LABELS_FR[first] ?? first;
}

export function userInitials(firstName?: string | null, lastName?: string | null): string {
  const first = (firstName ?? '').trim();
  const last = (lastName ?? '').trim();
  const a = first ? Array.from(first)[0] : '';
  const b = last ? Array.from(last)[0] : (first.length > 1 ? Array.from(first)[1] : '');
  const combined = (a + b).toLocaleUpperCase('fr-FR').trim();
  return combined || 'U';
}

export interface PasswordPolicyCheck {
  minLength: boolean;
  maxBytes: boolean;
  noNull: boolean;
  valid: boolean;
}

export function validatePasswordPolicy(password: string | null | undefined): PasswordPolicyCheck {
  const value = password ?? '';
  const minLength = value.length >= 12;
  const maxBytes = new TextEncoder().encode(value).length <= 72;
  const noNull = !value.includes('\0');
  return {
    minLength,
    maxBytes,
    noNull,
    valid: minLength && maxBytes && noNull,
  };
}

export function formatMemberSince(iso?: string | null): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  try {
    return new Intl.DateTimeFormat('fr-FR', {
      day: 'numeric',
      month: 'long',
      year: 'numeric',
    }).format(date);
  } catch {
    return date.toISOString().slice(0, 10);
  }
}
