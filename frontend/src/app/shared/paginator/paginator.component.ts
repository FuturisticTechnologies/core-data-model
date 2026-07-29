import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';

/**
 * Previous/next paginator for APIs that return no total count.
 * The parent decides whether another page exists via `hasNext`.
 */
@Component({
  selector: 'pf-paginator',
  standalone: true,
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: [
    `
      .pf-paginator {
        display: flex;
        align-items: center;
        justify-content: flex-end;
        gap: 12px;
        margin-top: 12px;
        font-size: 13px;
        color: var(--pf-color-ink-muted);
      }

      .pf-paginator__size {
        display: inline-flex;
        align-items: center;
        gap: 8px;
      }

      .pf-paginator__range {
        min-width: 110px;
        text-align: right;
      }

      select,
      button {
        border: 1px solid var(--pf-color-border);
        border-radius: var(--pf-radius);
        background: #fff;
        color: var(--pf-color-ink);
        font: inherit;
        padding: 6px 12px;
      }

      button {
        cursor: pointer;

        &:disabled {
          opacity: 0.5;
          cursor: default;
        }
      }
    `,
  ],
  template: `
    <nav class="pf-paginator" aria-label="Pagination">
      <label class="pf-paginator__size">
        Rows per page
        <select [disabled]="disabled()" (change)="limitChange.emit(+$any($event.target).value)">
          @for (size of pageSizes(); track size) {
            <option [value]="size" [selected]="size === limit()">{{ size }}</option>
          }
        </select>
      </label>
      <span class="pf-paginator__range" aria-live="polite">{{ rangeLabel() }}</span>
      <button type="button" [disabled]="disabled() || offset() === 0" (click)="previous.emit()">
        Previous
      </button>
      <button type="button" [disabled]="disabled() || !hasNext()" (click)="next.emit()">
        Next
      </button>
    </nav>
  `,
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
