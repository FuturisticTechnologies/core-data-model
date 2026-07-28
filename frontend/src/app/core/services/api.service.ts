import { HttpClient, HttpContext, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

import { environment } from '../../../environments/environment';
import { IDEMPOTENCY_KEY } from '../http/idempotency-key';

export interface PageOptions {
  limit?: number;
  offset?: number;
}

/** Backend list endpoints reject limit > 500. */
export const MAX_PAGE_SIZE = 500;

export interface HealthStatus {
  status: string;
  version: string;
  environment: string;
}

export interface MilestoneInfo {
  milestone: string;
  title: string;
  period: string;
  status: string;
}

export interface Employee {
  id: string;
  tenant_id: string;
  employee_number: string;
  first_name: string;
  last_name: string;
  email: string;
  national_insurance_number: string;
  tax_code: string;
  ni_category: string;
  employment_start_date: string;
  employment_status: string;
  job_title: string | null;
  created_at: string;
  updated_at: string;
}

export interface Tenant {
  id: string;
  name: string;
  legal_name: string;
  slug: string;
  company_registration_number: string | null;
  paye_reference: string | null;
  accounts_office_reference: string | null;
  default_pay_frequency: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface EmploymentContract {
  id: string;
  tenant_id: string;
  employee_id: string;
  contract_type: string;
  pay_frequency: string;
  annual_salary: string | null;
  weekly_hours: string | null;
  effective_from: string;
  effective_to: string | null;
  currency: string;
  is_primary: boolean;
  created_at: string;
  updated_at: string;
}

export interface EmployeeCreate {
  tenant_id?: string | null;
  employee_number?: string | null;
  first_name: string;
  last_name: string;
  email: string;
  national_insurance_number: string;
  tax_code?: string;
  ni_category?: string;
  employment_start_date: string;
  employment_status?: string;
  job_title?: string | null;
}

export interface EmploymentContractCreate {
  tenant_id?: string | null;
  employee_id: string;
  contract_type?: string;
  pay_frequency?: string;
  annual_salary?: number | null;
  weekly_hours?: number | null;
  effective_from: string;
  effective_to?: string | null;
  currency?: string;
  is_primary?: boolean;
}

export interface TenantCreate {
  name: string;
  legal_name: string;
  slug: string;
  company_registration_number?: string | null;
  paye_reference?: string | null;
  accounts_office_reference?: string | null;
  default_pay_frequency?: string;
  status?: string;
}

export interface PayFrequency {
  code: string;
  label: string;
  periods_per_tax_year: number;
  hmrc_payment_frequency: string;
}

export interface CatalogItem {
  code: string;
  label: string;
}

export interface RoleCatalogItem {
  code: string;
  name: string;
  description: string;
}

export interface PermissionCatalogItem {
  code: string;
  description: string;
}

export interface PayrollFramework {
  pay_frequencies: PayFrequency[];
  contract_types: CatalogItem[];
  ni_categories: CatalogItem[];
  roles: RoleCatalogItem[];
  permissions: PermissionCatalogItem[];
}

/**
 * Thin wrapper around HttpClient for the backend API.
 *
 * Feature modules keep state locally for now; the service gives the Angular
 * shell a typed contract over the FastAPI BFF surface.
 */
@Injectable({ providedIn: 'root' })
export class ApiService {
  private readonly http = inject(HttpClient);
  private readonly base = environment.apiBaseUrl;

  private keyContext(idempotencyKey?: string): HttpContext {
    const context = new HttpContext();
    return idempotencyKey ? context.set(IDEMPOTENCY_KEY, idempotencyKey) : context;
  }

  health(): Observable<HealthStatus> {
    return this.http.get<HealthStatus>(`${this.base}/health`);
  }

  milestone(): Observable<MilestoneInfo> {
    return this.http.get<MilestoneInfo>(`${this.base}/meta/milestone`);
  }

  listEmployees(options: PageOptions = {}): Observable<Employee[]> {
    let params = new HttpParams();
    if (options.limit !== undefined) {
      params = params.set('limit', Math.min(MAX_PAGE_SIZE, Math.max(1, options.limit)));
    }
    if (options.offset !== undefined) {
      params = params.set('offset', Math.max(0, options.offset));
    }
    return this.http.get<Employee[]>(`${this.base}/employees`, { params });
  }

  getEmployee(id: string): Observable<Employee> {
    return this.http.get<Employee>(`${this.base}/employees/${id}`);
  }

  createEmployee(payload: EmployeeCreate, idempotencyKey?: string): Observable<Employee> {
    return this.http.post<Employee>(`${this.base}/employees`, payload, {
      context: this.keyContext(idempotencyKey),
    });
  }

  listTenants(): Observable<Tenant[]> {
    return this.http.get<Tenant[]>(`${this.base}/tenants`);
  }

  createTenant(payload: TenantCreate, idempotencyKey?: string): Observable<Tenant> {
    return this.http.post<Tenant>(`${this.base}/tenants`, payload, {
      context: this.keyContext(idempotencyKey),
    });
  }

  listEmploymentContracts(): Observable<EmploymentContract[]> {
    return this.http.get<EmploymentContract[]>(`${this.base}/employment-contracts`);
  }

  getEmploymentContract(id: string): Observable<EmploymentContract> {
    return this.http.get<EmploymentContract>(`${this.base}/employment-contracts/${id}`);
  }

  createEmploymentContract(
    payload: EmploymentContractCreate,
    idempotencyKey?: string,
  ): Observable<EmploymentContract> {
    return this.http.post<EmploymentContract>(`${this.base}/employment-contracts`, payload, {
      context: this.keyContext(idempotencyKey),
    });
  }

  framework(): Observable<PayrollFramework> {
    return this.http.get<PayrollFramework>(`${this.base}/framework`);
  }
}
