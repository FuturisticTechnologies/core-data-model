import { CommonModule } from '@angular/common';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { NonNullableFormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { Router, RouterLink } from '@angular/router';

import { ApiService } from '../../core/services/api.service';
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
      <h1>New employee</h1>
    </section>
  `,
})
export class EmployeeFormComponent {
  private readonly fb = inject(NonNullableFormBuilder);
  private readonly api = inject(ApiService);
  private readonly router = inject(Router);

  readonly niCategories = signal<CatalogItem[]>([{ code: 'A', label: 'Standard' }]);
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
}
