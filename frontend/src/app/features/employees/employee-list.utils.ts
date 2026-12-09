import { Employee } from '../../core/services/api.service';

export type SortKey =
  | 'name'
  | 'email'
  | 'employee_number'
  | 'national_insurance_number'
  | 'tax_code'
  | 'employment_status'
  | 'employment_start_date'
  | 'job_title';

export type SortDirection = 'asc' | 'desc';

function sortValue(employee: Employee, key: SortKey): string {
  switch (key) {
    case 'name':
      return (employee.last_name + ' ' + employee.first_name).toLowerCase();
    case 'job_title':
      return (employee.job_title ?? '').toLowerCase();
    default:
      return String(employee[key]).toLowerCase();
  }
}

/** A null key keeps the order returned by the API. */
export function sortEmployees(
  list: Employee[],
  key: SortKey | null,
  direction: SortDirection,
): Employee[] {
  if (!key) {
    return list;
  }
  const factor = direction === 'asc' ? 1 : -1;
  return [...list].sort(
    (a, b) =>
      factor * sortValue(a, key).localeCompare(sortValue(b, key), undefined, { numeric: true }),
  );
}

export function matchesQuery(employee: Employee, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) {
    return true;
  }
  return [
    employee.first_name + ' ' + employee.last_name,
    employee.email,
    employee.employee_number,
    employee.national_insurance_number,
  ].some((field) => field.toLowerCase().includes(q)) ||
    employee.national_insurance_number.toLowerCase().includes(q.replace(/\s/g, ''));
}

/** An empty status means "all statuses". */
export function filterEmployees(list: Employee[], query: string, status: string): Employee[] {
  return list.filter(
    (e) => (!status || e.employment_status === status) && matchesQuery(e, query),
  );
}
