import { HttpInterceptorFn } from '@angular/common/http';

import { newIdempotencyKey } from '../http/idempotency-key';
import { PROTECTED_API_PATHS } from './auth-token.interceptor';

export const writeRequestInterceptor: HttpInterceptorFn = (req, next) => {
  const isProtectedApi = PROTECTED_API_PATHS.some((path) => req.url.includes(path));
  if (!isProtectedApi || req.method !== 'POST') {
    return next(req);
  }
  return next(req.clone({ setHeaders: { 'Idempotency-Key': newIdempotencyKey() } }));
};
