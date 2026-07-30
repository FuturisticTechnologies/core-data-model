import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { Employee } from '../../core/services/api.service';
import { EmployeesComponent } from './employees.component';

const base: Employee = {
  id: '1',
  tenant_id: 't1',
  employee_number: 'EMP-0001',
  first_name: 'Ada',
  last_name: 'Lovelace',
  email: 'ada@example.com',
  national_insurance_number: 'AB123456C',
  tax_code: '1257L',
  ni_category: 'A',
  employment_start_date: '2026-04-06',
  employment_status: 'active',
  job_title: 'Engineer',
  created_at: '',
  updated_at: '',
};

describe('EmployeesComponent', () => {
  let component: EmployeesComponent;

  beforeEach(() => {
    TestBed.configureTestingModule({
      imports: [EmployeesComponent],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    });
    const fixture = TestBed.createComponent(EmployeesComponent);
    component = fixture.componentInstance;
    fixture.detectChanges();
    TestBed.inject(HttpTestingController)
      .expectOne((r) => r.url === '/api/v1/employees')
      .flush([
        { ...base, id: '2', first_name: 'Grace', last_name: 'Hopper', employment_status: 'terminated' },
        base,
      ]);
  });

  it('lists distinct statuses for the filter', () => {
    expect(component.statuses()).toEqual(['active', 'terminated']);
  });

  it('narrows the visible rows by search text and status', () => {
    component.query.set('hopper');
    expect(component.visible().map((e) => e.id)).toEqual(['2']);
    component.query.set('');
    component.status.set('active');
    expect(component.visible().map((e) => e.id)).toEqual(['1']);
  });

  it('toggles sort direction when the same column is clicked twice', () => {
    component.sortBy('name');
    expect(component.ariaSort('name')).toBe('ascending');
    expect(component.visible()[0].last_name).toBe('Hopper');
    component.sortBy('name');
    expect(component.ariaSort('name')).toBe('descending');
    expect(component.visible()[0].last_name).toBe('Lovelace');
    component.sortBy('email');
    expect(component.ariaSort('name')).toBe('none');
  });
});
