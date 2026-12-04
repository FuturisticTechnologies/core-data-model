const CSRF_COOKIE = 'csrf_token';

/** Reads the CSRF token the backend issues via GET /auth/csrf (non-HttpOnly cookie). */
export function readCsrfToken(cookies: string = document.cookie): string | null {
  const match = cookies.split('; ').find((c) => c.startsWith(CSRF_COOKIE + '='));
  return match ? decodeURIComponent(match.slice(CSRF_COOKIE.length + 1)) : null;
}
