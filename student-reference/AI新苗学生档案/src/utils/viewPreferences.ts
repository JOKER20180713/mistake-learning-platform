type PreferenceOwner = {
  account?: {
    id?: number | string
    account_key?: string
    username?: string
  } | null
  student?: {
    id?: number | string
  } | null
}

const PREFIX = 'student_view_preferences_v1:'

function ownerKey(owner: PreferenceOwner) {
  return String(
    owner.account?.id
    || owner.account?.account_key
    || owner.account?.username
    || owner.student?.id
    || 'anonymous',
  )
}

function storageKey(owner: PreferenceOwner, page: string) {
  return `${PREFIX}${ownerKey(owner)}:${page}`
}

export function readStudentViewPreferences<T extends Record<string, unknown>>(
  owner: PreferenceOwner,
  page: string,
  fallback: T,
): T {
  try {
    const raw = localStorage.getItem(storageKey(owner, page))
    return raw ? { ...fallback, ...JSON.parse(raw) } : fallback
  } catch {
    return fallback
  }
}

export function writeStudentViewPreferences(
  owner: PreferenceOwner,
  page: string,
  preferences: Record<string, unknown>,
) {
  try {
    localStorage.setItem(storageKey(owner, page), JSON.stringify(preferences))
  } catch {}
}
