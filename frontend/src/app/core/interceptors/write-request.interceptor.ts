import { HttpInterceptorFn } from '@angular/common/http';

import { readCsrfToken } from '../http/csrf';
import { newIdempotencyKey } from '../http/idempotency-key';
import { PROTECTED_API_PATHS } from './auth-token.interceptor';

const UNSAFE_METHODS = ['POST', 'PUT', 'PATCH', 'DELETE'];

export const writeRequestInterceptor: HttpInterceptorFn = (req, next) => {
  const isProtectedApi = PROTECTED_API_PATHS.some((path) => req.url.includes(path));
  if (!isProtectedApi || !UNSAFE_METHODS.includes(req.method)) {
    return next(req);
  }

  const headers: Record<string, string> = {};
  if (req.method === 'POST') {
    headers['Idempotency-Key'] = newIdempotencyKey();
  }
  const csrf = readCsrfToken();
  if (csrf) {
    headers['X-CSRF-Token'] = csrf;
  }
  return next(req.clone({ setHeaders: headers }));
};
