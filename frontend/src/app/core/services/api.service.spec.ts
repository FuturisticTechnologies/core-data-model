import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { IDEMPOTENCY_KEY } from '../http/idempotency-key';
import { ApiService } from './api.service';

describe('ApiService', () => {
  let api: ApiService;
  let http: HttpTestingController;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    api = TestBed.inject(ApiService);
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('sends limit and offset when listing employees', () => {
    api.listEmployees({ limit: 25, offset: 50 }).subscribe();
    const req = http.expectOne((r) => r.url === '/api/v1/employees');
    expect(req.request.params.get('limit')).toBe('25');
    expect(req.request.params.get('offset')).toBe('50');
    req.flush([]);
  });

  it('clamps the page size to the backend maximum', () => {
    api.listEmployees({ limit: 5000 }).subscribe();
    const req = http.expectOne((r) => r.url === '/api/v1/employees');
    expect(req.request.params.get('limit')).toBe('500');
    req.flush([]);
  });

  it('fetches a single employee by id', () => {
    api.getEmployee('e1').subscribe();
    const req = http.expectOne('/api/v1/employees/e1');
    expect(req.request.method).toBe('GET');
    req.flush({});
  });

  it('passes an explicit idempotency key through the request context', () => {
    api.createEmployee({} as never, 'key-1').subscribe();
    const req = http.expectOne('/api/v1/employees');
    expect(req.request.context.get(IDEMPOTENCY_KEY)).toBe('key-1');
    req.flush({});
  });

  it('lists employment contracts', () => {
    api.listEmploymentContracts().subscribe((rows) => expect(rows.length).toBe(0));
    const req = http.expectOne('/api/v1/employment-contracts');
    expect(req.request.method).toBe('GET');
    req.flush([]);
  });

  it('posts a new tenant', () => {
    const payload = { name: 'Acme', legal_name: 'Acme Ltd', slug: 'acme' };
    api.createTenant(payload).subscribe();
    const req = http.expectOne('/api/v1/tenants');
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual(payload);
    req.flush({});
  });

  it('posts a new employment contract', () => {
    const payload = { employee_id: 'e1', effective_from: '2026-04-06' };
    api.createEmploymentContract(payload).subscribe();
    const req = http.expectOne('/api/v1/employment-contracts');
    expect(req.request.method).toBe('POST');
    expect(req.request.body).toEqual(payload);
    req.flush({});
  });
});
