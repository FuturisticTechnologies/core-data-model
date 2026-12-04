import { AbstractControl, ValidationErrors, ValidatorFn } from '@angular/forms';

// Mirrors NI_NUMBER_RE in backend/app/schemas/employee.py
export const NI_NUMBER_PATTERN = /^[A-CEGHJ-PR-TW-Z]{2}\d{6}[A-D]$/;

// Mirrors _TAX_CODE_RE in backend/app/schemas/employee.py
export const TAX_CODE_PATTERN = /^(BR|D0|D1|NT|0T|K[0-9]{1,4}|[0-9]{1,4}([LMNT]|X)?)$/i;

export function normaliseNiNumber(value: unknown): string {
  return String(value ?? '').replace(/\s/g, '').toUpperCase();
}

export function normaliseTaxCode(value: unknown): string {
  return String(value ?? '').trim().toUpperCase();
}

export function niNumberValidator(): ValidatorFn {
  return (control: AbstractControl): ValidationErrors | null => {
    const value = normaliseNiNumber(control.value);
    if (!value) {
      return null;
    }
    return NI_NUMBER_PATTERN.test(value) ? null : { niNumber: true };
  };
}

export function taxCodeValidator(): ValidatorFn {
  return (control: AbstractControl): ValidationErrors | null => {
    const value = normaliseTaxCode(control.value);
    if (!value) {
      return null;
    }
    return TAX_CODE_PATTERN.test(value) ? null : { taxCode: true };
  };
}
