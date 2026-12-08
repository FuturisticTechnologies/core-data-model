import { ComponentFixture, TestBed } from '@angular/core/testing';

import { PaginatorComponent } from './paginator.component';

describe('PaginatorComponent', () => {
  let fixture: ComponentFixture<PaginatorComponent>;
  let el: HTMLElement;

  function setup(inputs: Record<string, unknown>): void {
    fixture = TestBed.createComponent(PaginatorComponent);
    for (const [key, value] of Object.entries(inputs)) {
      fixture.componentRef.setInput(key, value);
    }
    fixture.detectChanges();
    el = fixture.nativeElement;
  }

  const buttons = () => Array.from(el.querySelectorAll('button'));

  beforeEach(() => TestBed.configureTestingModule({ imports: [PaginatorComponent] }));

  it('shows the range for the current page', () => {
    setup({ offset: 25, limit: 25, count: 25, hasNext: true });
    expect(el.querySelector('.pf-paginator__range')?.textContent).toContain('26\u201350');
  });

  it('disables previous on the first page and next on the last page', () => {
    setup({ offset: 0, limit: 25, count: 10, hasNext: false });
    const [previous, next] = buttons();
    expect(previous.disabled).toBeTrue();
    expect(next.disabled).toBeTrue();
  });

  it('emits next, previous and page size changes', () => {
    setup({ offset: 25, limit: 25, count: 25, hasNext: true });
    const events: string[] = [];
    fixture.componentInstance.next.subscribe(() => events.push('next'));
    fixture.componentInstance.previous.subscribe(() => events.push('previous'));
    fixture.componentInstance.limitChange.subscribe((n) => events.push('limit:' + n));

    const [previous, next] = buttons();
    next.click();
    previous.click();
    const select = el.querySelector('select') as HTMLSelectElement;
    select.value = '50';
    select.dispatchEvent(new Event('change'));

    expect(events).toEqual(['next', 'previous', 'limit:50']);
  });
});
