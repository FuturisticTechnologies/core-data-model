import { Employee } from '../../core/services/api.service';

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
  ].some((field) => field.toLowerCase().includes(q));
}

/** An empty status means "all statuses". */
export function filterEmployees(list: Employee[], query: string, status: string): Employee[] {
  return list.filter(
    (e) => (!status || e.employment_status === status) && matchesQuery(e, query),
  );
}
