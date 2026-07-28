import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';

/**
 * Previous/next paginator for APIs that return no total count.
 * The parent decides whether another page exists via `hasNext`.
 */
@Component({
  selector: 'pf-paginator',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: ``,
})
export class PaginatorComponent {
  readonly offset = input.required<number>();
  readonly limit = input.required<number>();
  /** Number of items on the current page. */
  readonly count = input.required<number>();
  readonly hasNext = input(false);
  readonly disabled = input(false);
  readonly pageSizes = input<number[]>([10, 25, 50, 100]);

  readonly previous = output<void>();
  readonly next = output<void>();
  readonly limitChange = output<number>();

  readonly rangeLabel = computed(() =>
    this.count() === 0
      ? 'No results'
      : 'Showing ' + (this.offset() + 1) + '\u2013' + (this.offset() + this.count()),
  );
}
