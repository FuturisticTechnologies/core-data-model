import { Employee } from '../../core/services/api.service';
import { filterEmployees, sortEmployees } from './employee-list.utils';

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

const grace: Employee = {
  ...base,
  id: '2',
  employee_number: 'EMP-0002',
  first_name: 'Grace',
  last_name: 'Hopper',
  email: 'grace@example.com',
  national_insurance_number: 'CD654321A',
  employment_status: 'terminated',
  job_title: null,
};
const list = [grace, base];

describe('employee list utils', () => {
  it('filters by name, email, employee number and NI number', () => {
    expect(filterEmployees(list, 'ada love', '')).toEqual([base]);
    expect(filterEmployees(list, 'GRACE@', '')).toEqual([grace]);
    expect(filterEmployees(list, 'emp-0002', '')).toEqual([grace]);
    expect(filterEmployees(list, 'ab1234', '')).toEqual([base]);
    expect(filterEmployees(list, 'ab 12 34', '')).toEqual([base]);
  });

  it('filters by status', () => {
    expect(filterEmployees(list, '', 'terminated')).toEqual([grace]);
  });

  it('sorts in both directions and keeps API order without a key', () => {
    expect(sortEmployees(list, 'name', 'asc')).toEqual([grace, base].sort((a, b) => a.last_name.localeCompare(b.last_name)));
    expect(sortEmployees(list, 'name', 'desc')[0]).toBe(grace);
    expect(sortEmployees(list, null, 'asc')).toBe(list);
  });

  it('sorts missing job titles first when ascending', () => {
    expect(sortEmployees(list, 'job_title', 'asc')[0]).toBe(grace);
  });
});
