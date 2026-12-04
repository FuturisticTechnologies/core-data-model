import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { retry } from 'rxjs';

import { writeRequestInterceptor } from './write-request.interceptor';

describe('writeRequestInterceptor', () => {
  let client: HttpClient;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(withInterceptors([writeRequestInterceptor])),
        provideHttpClientTesting(),
      ],
    });
    client = TestBed.inject(HttpClient);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    document.cookie = 'csrf_token=; max-age=0; path=/';
    http.verify();
  });

  it('adds an Idempotency-Key to POSTs on protected endpoints', () => {
    client.post('/api/v1/employees', {}).subscribe();
    const req = http.expectOne('/api/v1/employees');
    expect(req.request.headers.get('Idempotency-Key')).toBeTruthy();
    req.flush({});
  });

  it('leaves GETs and unprotected endpoints alone', () => {
    client.get('/api/v1/employees').subscribe();
    client.post('/api/v1/health', {}).subscribe();
    const get = http.expectOne((r) => r.method === 'GET');
    const post = http.expectOne('/api/v1/health');
    expect(get.request.headers.has('Idempotency-Key')).toBeFalse();
    expect(post.request.headers.has('Idempotency-Key')).toBeFalse();
    get.flush([]);
    post.flush({});
  });

  it('reuses the same key when the request is retried', () => {
    client.post('/api/v1/employees', {}).pipe(retry(1)).subscribe({ error: () => undefined });
    const first = http.expectOne('/api/v1/employees');
    const key = first.request.headers.get('Idempotency-Key');
    first.flush('boom', { status: 500, statusText: 'Server Error' });

    const second = http.expectOne('/api/v1/employees');
    expect(second.request.headers.get('Idempotency-Key')).toBe(key);
    second.flush({});
  });

  it('uses a new key for a separate submission', () => {
    client.post('/api/v1/employees', {}).subscribe();
    client.post('/api/v1/employees', {}).subscribe();
    const [a, b] = http.match('/api/v1/employees');
    expect(a.request.headers.get('Idempotency-Key')).not.toBe(b.request.headers.get('Idempotency-Key'));
    a.flush({});
    b.flush({});
  });

  it('does not overwrite headers supplied by the caller', () => {
    document.cookie = 'csrf_token=abc123; path=/';
    client
      .post('/api/v1/employees', {}, { headers: { 'Idempotency-Key': 'mine', 'X-CSRF-Token': 'own' } })
      .subscribe();
    const req = http.expectOne('/api/v1/employees');
    expect(req.request.headers.get('Idempotency-Key')).toBe('mine');
    expect(req.request.headers.get('X-CSRF-Token')).toBe('own');
    req.flush({});
  });

  it('sends the CSRF header when the token cookie is present', () => {
    document.cookie = 'csrf_token=abc123; path=/';
    client.post('/api/v1/tenants', {}).subscribe();
    const req = http.expectOne('/api/v1/tenants');
    expect(req.request.headers.get('X-CSRF-Token')).toBe('abc123');
    req.flush({});
  });
});
