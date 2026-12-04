import { HttpContextToken } from '@angular/common/http';

/**
 * Lets a caller pin the Idempotency-Key for a request. When unset the write
 * interceptor generates one.
 */
export const IDEMPOTENCY_KEY = new HttpContextToken<string | null>(() => null);

export function newIdempotencyKey(): string {
  return crypto.randomUUID();
}
