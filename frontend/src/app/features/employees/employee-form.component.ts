import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import { NonNullableFormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';

import { ApiService, CatalogItem } from '../../core/services/api.service';
import {
  niNumberValidator,
  taxCodeValidator,
} from '../../core/validators/employee.validators';

@Component({
  selector: 'pf-employee-form',
  standalone: true,
  imports: [CommonModule, ReactiveFormsModule, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <section class="pf-page">
      <header>
        <a routerLink="/employees" class="pf-back">&larr; Employees</a>
        <h1>New employee</h1>
        <p class="pf-muted">Create an employee record for the current tenant.</p>
      </header>

      <form class="pf-form" [formGroup]="form" (ngSubmit)="submit()" novalidate>
        <label>
          First name
          <input formControlName="first_name" autocomplete="given-name" />
        </label>

        <label>
          Last name
          <input formControlName="last_name" autocomplete="family-name" />
        </label>

        <label>
          Email
          <input type="email" formControlName="email" autocomplete="off" />
        </label>

        <label>
          NI number
          <input formControlName="national_insurance_number" placeholder="AB123456C" autocomplete="off" />
        </label>

        <label>
          Tax code
          <input formControlName="tax_code" placeholder="1257L" autocomplete="off" />
        </label>

        <label>
          NI category
          <select formControlName="ni_category">
            @for (c of niCategories(); track c.code) {
              <option [value]="c.code">{{ c.code }} - {{ c.label }}</option>
            }
          </select>
        </label>

        <label>
          Start date
          <input type="date" formControlName="employment_start_date" />
        </label>

        <label>
          Status
          <select formControlName="employment_status">
            <option value="active">Active</option>
            <option value="on_leave">On leave</option>
            <option value="terminated">Terminated</option>
          </select>
        </label>

        <label>
          Job title
          <input formControlName="job_title" />
        </label>

        @if (error()) {
          <p class="pf-error">{{ error() }}</p>
        }

        <div class="pf-form__actions">
          <a routerLink="/employees" class="pf-link-button">Cancel</a>
          <button type="submit" [disabled]="saving()">{{ saving() ? 'Saving...' : 'Create employee' }}</button>
        </div>
      </form>
    </section>
  `,
})
export class EmployeeFormComponent implements OnInit {
  private readonly fb = inject(NonNullableFormBuilder);
  private readonly api = inject(ApiService);
  private readonly router = inject(Router);

  readonly niCategories = signal<CatalogItem[]>([]);
  readonly saving = signal(false);
  readonly error = signal<string | null>(null);

  readonly form = this.fb.group({
    first_name: ['', [Validators.required, Validators.maxLength(100)]],
    last_name: ['', [Validators.required, Validators.maxLength(100)]],
    email: ['', [Validators.required, Validators.email]],
    national_insurance_number: ['', [Validators.required, niNumberValidator()]],
    tax_code: ['1257L', [Validators.required, taxCodeValidator()]],
    ni_category: ['A', Validators.required],
    employment_start_date: ['', Validators.required],
    employment_status: ['active', Validators.required],
    job_title: ['', Validators.maxLength(150)],
  });

  ngOnInit(): void {
    this.api.framework().subscribe({
      next: (framework) => this.niCategories.set(framework.ni_categories),
      error: () => this.error.set('Could not load NI categories'),
    });
  }
}
