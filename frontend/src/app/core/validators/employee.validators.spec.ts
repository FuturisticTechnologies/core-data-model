import { FormControl } from '@angular/forms';

import { niNumberValidator, taxCodeValidator } from './employee.validators';

describe('employee validators', () => {
  it('accepts a valid NI number regardless of spacing and case', () => {
    expect(niNumberValidator()(new FormControl('ab 12 34 56 c'))).toBeNull();
  });

  it('rejects NI numbers with disallowed prefixes or bad length', () => {
    expect(niNumberValidator()(new FormControl('QQ123456C'))).toEqual({ niNumber: true });
    expect(niNumberValidator()(new FormControl('AB12345C'))).toEqual({ niNumber: true });
  });

  it('accepts common PAYE tax codes', () => {
    for (const code of ['1257L', 'br', 'K100', '0T', 'NT']) {
      expect(taxCodeValidator()(new FormControl(code))).toBeNull();
    }
  });

  it('rejects unknown tax codes', () => {
    expect(taxCodeValidator()(new FormControl('ZZZ'))).toEqual({ taxCode: true });
  });
});
