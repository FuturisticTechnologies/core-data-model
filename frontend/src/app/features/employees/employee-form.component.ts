import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { NonNullableFormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';

import { newIdempotencyKey } from '../../core/http/idempotency-key';
import { ApiService, CatalogItem } from '../../core/services/api.service';
import {
  niNumberValidator,
  normaliseNiNumber,
  normaliseTaxCode,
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
          @if (showError('first_name')) {
            <span class="pf-field-error">{{ errorFor('first_name') }}</span>
          }
        </label>

        <label>
          Last name
          <input formControlName="last_name" autocomplete="family-name" />
          @if (showError('last_name')) {
            <span class="pf-field-error">{{ errorFor('last_name') }}</span>
          }
        </label>

        <label>
          Email
          <input type="email" formControlName="email" autocomplete="off" />
          @if (showError('email')) {
            <span class="pf-field-error">{{ errorFor('email') }}</span>
          }
        </label>

        <label>
          NI number
          <input formControlName="national_insurance_number" placeholder="AB123456C" autocomplete="off" />
          @if (showError('national_insurance_number')) {
            <span class="pf-field-error">{{ errorFor('national_insurance_number') }}</span>
          }
        </label>

        <label>
          Tax code
          <input formControlName="tax_code" placeholder="1257L" autocomplete="off" />
          @if (showError('tax_code')) {
            <span class="pf-field-error">{{ errorFor('tax_code') }}</span>
          }
        </label>

        <label>
          NI category
          <select formControlName="ni_category">
            @for (c of niCategories(); track c.code) {
              <option [value]="c.code">{{ c.code }} - {{ c.label }}</option>
            }
          </select>
          @if (showError('ni_category')) {
            <span class="pf-field-error">{{ errorFor('ni_category') }}</span>
          }
        </label>

        <label>
          Start date
          <input type="date" formControlName="employment_start_date" />
          @if (showError('employment_start_date')) {
            <span class="pf-field-error">{{ errorFor('employment_start_date') }}</span>
          }
        </label>

        <label>
          Status
          <select formControlName="employment_status">
            <option value="active">Active</option>
            <option value="on_leave">On leave</option>
            <option value="terminated">Terminated</option>
          </select>
          @if (showError('employment_status')) {
            <span class="pf-field-error">{{ errorFor('employment_status') }}</span>
          }
        </label>

        <label>
          Job title
          <input formControlName="job_title" />
          @if (showError('job_title')) {
            <span class="pf-field-error">{{ errorFor('job_title') }}</span>
          }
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
  styles: [
    `
      .pf-page {
        max-width: 760px;
      }

      h1 {
        margin: 4px 0;
      }

      .pf-back {
        font-size: 13px;
      }

      .pf-muted {
        color: var(--pf-color-ink-muted);
        margin: 0 0 20px;
      }

      .pf-form {
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 16px;
        background: var(--pf-color-surface);
        border-radius: var(--pf-radius);
        box-shadow: var(--pf-shadow);
        padding: 24px;
      }

      label {
        display: grid;
        gap: 6px;
        font-size: 13px;
        color: var(--pf-color-ink-muted);
        align-content: start;
      }

      input,
      select {
        border: 1px solid var(--pf-color-border);
        border-radius: var(--pf-radius);
        padding: 10px 12px;
        font: inherit;
        color: var(--pf-color-ink);
        background: #fff;
      }

      input.ng-invalid.ng-touched,
      select.ng-invalid.ng-touched {
        border-color: var(--pf-color-danger);
      }

      .pf-field-error,
      .pf-error {
        color: var(--pf-color-danger);
        font-size: 12px;
        margin: 0;
      }

      .pf-error,
      .pf-form__actions {
        grid-column: 1 / -1;
      }

      .pf-form__actions {
        display: flex;
        justify-content: flex-end;
        align-items: center;
        gap: 16px;
      }

      button {
        border: 0;
        border-radius: var(--pf-radius);
        background: var(--pf-color-primary);
        color: #fff;
        padding: 11px 16px;
        font-weight: 600;
        cursor: pointer;

        &:disabled {
          opacity: 0.6;
          cursor: default;
        }
      }

      @media (max-width: 640px) {
        .pf-form {
          grid-template-columns: 1fr;
        }
      }
    `,
  ],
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

  // Reused for double-clicks and retries of the same submission; a changed form is a new submission.
  private submissionKey = newIdempotencyKey();

  constructor() {
    this.form.valueChanges.pipe(takeUntilDestroyed()).subscribe(() => {
      this.submissionKey = newIdempotencyKey();
    });
  }

  ngOnInit(): void {
    this.api.framework().subscribe({
      next: (framework) => this.niCategories.set(framework.ni_categories),
      error: () => this.error.set('Could not load NI categories'),
    });
  }

  showError(name: string): boolean {
    const control = this.form.get(name);
    return !!control && control.invalid && (control.touched || control.dirty);
  }

  errorFor(name: string): string {
    const errors = this.form.get(name)?.errors;
    if (!errors) {
      return '';
    }
    if (errors['required']) {
      return 'This field is required';
    }
    if (errors['email']) {
      return 'Enter a valid email address';
    }
    if (errors['niNumber']) {
      return 'Use the format AB123456C';
    }
    if (errors['taxCode']) {
      return 'Enter a valid tax code, e.g. 1257L';
    }
    if (errors['maxlength']) {
      return 'Maximum ' + errors['maxlength'].requiredLength + ' characters';
    }
    return 'Invalid value';
  }

  submit(): void {
    if (this.form.invalid || this.saving()) {
      this.form.markAllAsTouched();
      return;
    }
    this.saving.set(true);
    this.error.set(null);
    const v = this.form.getRawValue();
    this.api
      .createEmployee(
        {
          ...v,
          national_insurance_number: normaliseNiNumber(v.national_insurance_number),
          tax_code: normaliseTaxCode(v.tax_code),
          job_title: v.job_title.trim() || null,
        },
        this.submissionKey,
      )
      .subscribe({
        next: () => {
          this.saving.set(false);
          void this.router.navigateByUrl('/employees');
        },
        error: (err) => {
          this.saving.set(false);
          const detail = err?.error?.detail;
          this.error.set(
            typeof detail === 'string'
              ? detail
              : 'Could not create employee. Check the form and try again.',
          );
        },
      });
  }
}
