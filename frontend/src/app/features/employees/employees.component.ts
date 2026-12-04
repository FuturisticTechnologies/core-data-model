import { CommonModule } from '@angular/common';
import {
  ChangeDetectionStrategy,
  Component,
  OnInit,
  computed,
  inject,
  signal,
} from '@angular/core';
import { RouterLink } from '@angular/router';

import { ApiService, Employee } from '../../core/services/api.service';
import { PaginatorComponent } from '../../shared/paginator/paginator.component';
import {
  SortDirection,
  SortKey,
  filterEmployees,
  sortEmployees,
} from './employee-list.utils';

@Component({
  selector: 'pf-employees',
  standalone: true,
  imports: [CommonModule, RouterLink, PaginatorComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="pf-page">
      <header class="pf-page__header">
        <div>
          <h1>Employees</h1>
          <p class="pf-muted">
            Milestone 2 employee structure with tenant scope, employee number and NI category.
          </p>
        </div>
        <a class="pf-button" routerLink="/employees/new">New employee</a>
      </header>

      @if (loading()) {
        <p class="pf-muted">Loading...</p>
      } @else if (error()) {
        <p class="pf-error">Could not load employees: {{ error() }}</p>
      } @else if (employees().length === 0) {
        <div class="pf-empty">
          <p>No employees yet.</p>
          <p class="pf-muted">Use <strong>New employee</strong> to add the first one.</p>
        </div>
      } @else {
        <div class="pf-toolbar">
          <input
            type="search"
            class="pf-toolbar__search"
            placeholder="Search name, email, employee no. or NI number"
            aria-label="Search employees"
            [value]="query()"
            (input)="query.set($any($event.target).value)"
          />
          <select
            aria-label="Filter by status"
            [value]="status()"
            (change)="status.set($any($event.target).value)"
          >
            <option value="">All statuses</option>
            @for (s of statuses(); track s) {
              <option [value]="s">{{ s }}</option>
            }
          </select>
          <span class="pf-muted pf-toolbar__count">
            {{ visible().length }} of {{ employees().length }}
          </span>
        </div>

        <div class="pf-table-wrap">
          <table class="pf-table">
            <thead>
              <tr>
                @for (col of columns; track col.key) {
                  <th [attr.aria-sort]="ariaSort(col.key)">
                    <button type="button" class="pf-sort" (click)="sortBy(col.key)">
                      {{ col.label }}
                      <span class="pf-sort__icon" aria-hidden="true">{{ sortIcon(col.key) }}</span>
                    </button>
                  </th>
                }
              </tr>
            </thead>
            <tbody>
              @for (e of visible(); track e.id) {
                <tr>
                  <td>{{ e.first_name }} {{ e.last_name }}</td>
                  <td>{{ e.email }}</td>
                  <td><code>{{ e.employee_number }}</code></td>
                  <td><code>{{ e.national_insurance_number }} / {{ e.ni_category }}</code></td>
                  <td><code>{{ e.tax_code }}</code></td>
                  <td>{{ e.employment_status }}</td>
                  <td>{{ e.employment_start_date }}</td>
                  <td>{{ e.job_title ?? '-' }}</td>
                </tr>
              }
            </tbody>
          </table>
          @if (visible().length === 0) {
            <p class="pf-no-match">No employees match your search.</p>
          }
        </div>

        <pf-paginator
          [offset]="offset()"
          [limit]="pageSize()"
          [count]="employees().length"
          [hasNext]="hasNext()"
          [disabled]="busy()"
          (previous)="previousPage()"
          (next)="nextPage()"
          (limitChange)="changePageSize($event)"
        />
      }
    </section>
  `,
  styles: [
    `
      .pf-page {
        max-width: 1180px;
      }

      h1 {
        margin: 0 0 4px;
      }

      .pf-page__header {
        display: flex;
        justify-content: space-between;
        align-items: flex-start;
        gap: 16px;
      }

      .pf-button {
        background: var(--pf-color-primary);
        color: #fff;
        padding: 10px 16px;
        border-radius: var(--pf-radius);
        font-weight: 600;
        font-size: 14px;
        white-space: nowrap;

        &:hover {
          background: var(--pf-color-primary-strong);
          text-decoration: none;
        }
      }

      .pf-muted {
        color: var(--pf-color-ink-muted);
        margin: 0;
      }

      .pf-error {
        color: var(--pf-color-danger);
      }

      .pf-toolbar {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 12px;
        margin-top: 24px;
      }

      .pf-toolbar__search {
        flex: 1 1 280px;
        max-width: 420px;
      }

      .pf-toolbar input,
      .pf-toolbar select {
        border: 1px solid var(--pf-color-border);
        border-radius: var(--pf-radius);
        padding: 9px 12px;
        font: inherit;
        background: #fff;
        color: var(--pf-color-ink);
      }

      .pf-toolbar__count {
        margin-left: auto;
        font-size: 13px;
      }

      .pf-sort {
        all: unset;
        cursor: pointer;
        display: inline-flex;
        gap: 6px;
        align-items: center;

        &:focus-visible {
          outline: 2px solid var(--pf-color-primary);
          outline-offset: 2px;
        }
      }

      .pf-sort__icon {
        font-size: 9px;
        min-width: 10px;
      }

      .pf-no-match {
        padding: 24px;
        text-align: center;
        color: var(--pf-color-ink-muted);
        margin: 0;
      }

      .pf-empty {
        margin-top: 24px;
        padding: 24px;
        background: var(--pf-color-surface);
        border: 1px dashed var(--pf-color-border);
        border-radius: var(--pf-radius);
      }
    `,
  ],
})
export class EmployeesComponent implements OnInit {
  private readonly api = inject(ApiService);

  readonly employees = signal<Employee[]>([]);
  readonly loading = signal(true);
  readonly error = signal<string | null>(null);

  readonly busy = signal(false);
  readonly pageSize = signal(25);
  readonly offset = signal(0);

  readonly query = signal('');
  readonly status = signal('');
  readonly sortKey = signal<SortKey | null>(null);
  readonly sortDirection = signal<SortDirection>('asc');

  readonly columns: { key: SortKey; label: string }[] = [
    { key: 'name', label: 'Employee' },
    { key: 'email', label: 'Email' },
    { key: 'employee_number', label: 'Employee no.' },
    { key: 'national_insurance_number', label: 'NI' },
    { key: 'tax_code', label: 'Tax' },
    { key: 'employment_status', label: 'Status' },
    { key: 'employment_start_date', label: 'Start date' },
    { key: 'job_title', label: 'Role' },
  ];

  // Offset of the final page once discovered; the API does not return a total count.
  private readonly lastOffset = signal<number | null>(null);

  readonly hasNext = computed(() => {
    const last = this.lastOffset();
    return last !== null ? this.offset() < last : this.employees().length >= this.pageSize();
  });

  readonly statuses = computed(() =>
    [...new Set(this.employees().map((e) => e.employment_status))].sort(),
  );

  readonly visible = computed(() =>
    sortEmployees(
      filterEmployees(this.employees(), this.query(), this.status()),
      this.sortKey(),
      this.sortDirection(),
    ),
  );

  sortBy(key: SortKey): void {
    if (this.sortKey() === key) {
      this.sortDirection.update((d) => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      this.sortKey.set(key);
      this.sortDirection.set('asc');
    }
  }

  ariaSort(key: SortKey): 'ascending' | 'descending' | 'none' {
    if (this.sortKey() !== key) {
      return 'none';
    }
    return this.sortDirection() === 'asc' ? 'ascending' : 'descending';
  }

  sortIcon(key: SortKey): string {
    if (this.sortKey() !== key) {
      return '';
    }
    return this.sortDirection() === 'asc' ? '▲' : '▼';
  }

  ngOnInit(): void {
    this.load();
  }

  nextPage(): void {
    this.offset.update((o) => o + this.pageSize());
    this.load();
  }

  previousPage(): void {
    this.offset.update((o) => Math.max(0, o - this.pageSize()));
    this.load();
  }

  changePageSize(size: number): void {
    this.pageSize.set(size);
    this.offset.set(0);
    this.lastOffset.set(null);
    this.load();
  }

  private load(): void {
    this.busy.set(true);
    this.api.listEmployees({ limit: this.pageSize(), offset: this.offset() }).subscribe({
      next: (list) => {
        if (list.length === 0 && this.offset() > 0) {
          // The previous page was exactly full: step back and remember where the data ends.
          const previous = Math.max(0, this.offset() - this.pageSize());
          this.lastOffset.set(previous);
          this.offset.set(previous);
          this.load();
          return;
        }
        this.employees.set(list);
        this.loading.set(false);
        this.busy.set(false);
      },
      error: (err) => {
        this.error.set(err?.message ?? 'Unknown error');
        this.loading.set(false);
        this.busy.set(false);
      },
    });
  }
}
