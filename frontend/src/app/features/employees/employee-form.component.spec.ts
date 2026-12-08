import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

import { EmployeeFormComponent } from './employee-form.component';

describe('EmployeeFormComponent', () => {
  let http: HttpTestingController;
  let component: EmployeeFormComponent;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [EmployeeFormComponent],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(EmployeeFormComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
    http.expectOne('/api/v1/framework').flush({
      pay_frequencies: [],
      contract_types: [],
      roles: [],
      permissions: [],
      ni_categories: [{ code: 'A', label: 'Standard' }],
    });
  });

  afterEach(() => http.verify());

  it('is invalid until required fields are filled', () => {
    expect(component.form.invalid).toBeTrue();
    component.form.patchValue({
      first_name: 'Ada',
      last_name: 'Lovelace',
      email: 'ada@example.com',
      national_insurance_number: 'AB123456C',
      employment_start_date: '2026-04-06',
    });
    expect(component.form.valid).toBeTrue();
  });

  it('posts a normalised payload and returns to the list', () => {
    const navigate = spyOn(TestBed.inject(Router), 'navigateByUrl');
    component.form.patchValue({
      first_name: 'Ada',
      last_name: 'Lovelace',
      email: 'ada@example.com',
      national_insurance_number: 'ab 12 34 56 c',
      tax_code: '1257l',
      employment_start_date: '2026-04-06',
    });
    component.submit();
    const req = http.expectOne('/api/v1/employees');
    expect(req.request.method).toBe('POST');
    expect(req.request.body.national_insurance_number).toBe('AB123456C');
    expect(req.request.body.tax_code).toBe('1257L');
    expect(req.request.body.job_title).toBeNull();
    req.flush({});
    expect(navigate).toHaveBeenCalledWith('/employees');
  });

  it('surfaces the API error detail', () => {
    component.form.patchValue({
      first_name: 'Ada',
      last_name: 'Lovelace',
      email: 'ada@example.com',
      national_insurance_number: 'AB123456C',
      employment_start_date: '2026-04-06',
    });
    component.submit();
    http.expectOne('/api/v1/employees').flush({ detail: 'Duplicate employee' }, { status: 409, statusText: 'Conflict' });
    expect(component.error()).toBe('Duplicate employee');
    expect(component.saving()).toBeFalse();
  });
});
