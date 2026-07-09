import { HttpContext, HttpInterceptorFn } from '@angular/common/http';

import { readCsrfToken } from '../http/csrf';
import { IDEMPOTENCY_KEY, newIdempotencyKey } from '../http/idempotency-key';
import { PROTECTED_API_PATHS } from './auth-token.interceptor';

const UNSAFE_METHODS = ['POST', 'PUT', 'PATCH', 'DELETE'];

// HttpContext is created once per HttpClient call and is reused when the same
// observable is retried, so keying on it keeps the Idempotency-Key stable.
const generatedKeys = new WeakMap<HttpContext, string>();

function keyFor(context: HttpContext): string {
  const explicit = context.get(IDEMPOTENCY_KEY);
  if (explicit) {
    return explicit;
  }
  let key = generatedKeys.get(context);
  if (!key) {
    key = newIdempotencyKey();
    generatedKeys.set(context, key);
  }
  return key;
}

export const writeRequestInterceptor: HttpInterceptorFn = (req, next) => {
  const isProtectedApi = PROTECTED_API_PATHS.some((path) => req.url.includes(path));
  if (!isProtectedApi || !UNSAFE_METHODS.includes(req.method)) {
    return next(req);
  }

  const headers: Record<string, string> = {};
  if (req.method === 'POST' && !req.headers.has('Idempotency-Key')) {
    headers['Idempotency-Key'] = keyFor(req.context);
  }
  const csrf = readCsrfToken();
  if (csrf && !req.headers.has('X-CSRF-Token')) {
    headers['X-CSRF-Token'] = csrf;
  }
  return next(req.clone({ setHeaders: headers }));
};
