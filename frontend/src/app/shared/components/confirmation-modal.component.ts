import { CommonModule } from '@angular/common';
import {
  Component,
  EventEmitter,
  HostListener,
  Input,
  OnChanges,
  Output,
  SimpleChanges,
  inject,
  signal,
} from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { ApiClientService } from '../../core/api/api-client.service';
import { HighValueAckResponse, OrderOut, OrderPreviewResponse } from '../../core/models/api.models';
import { PaiseToRupeesPipe } from '../pipes/paise-to-rupees.pipe';
import { AppStateService } from '../state/app-state.service';

@Component({
  selector: 'app-confirmation-modal',
  standalone: true,
  imports: [CommonModule, PaiseToRupeesPipe],
  template: `
    @if (preview) {
      <div class="modal-backdrop" role="dialog" aria-modal="true" aria-label="Confirm Order">
        <div class="card modal-panel">
          <div class="modal-header">
            <div>
              <h2 style="margin:0;font-size:1.2rem;">Review & Confirm Order</h2>
              <p class="muted" style="margin:0.2rem 0 0;font-size:0.85rem;">
                {{ preview.restaurant.name }} ({{ preview.restaurant.city }})
              </p>
            </div>
            <button type="button" class="btn btn-secondary btn-sm" (click)="close.emit()">
              Close
            </button>
          </div>

          <div class="modal-section">
            <div style="font-size:0.85rem;" class="muted">
              Delivery to: <strong>{{ preview.delivery_address }}</strong>
              · ETA ~<strong>{{ preview.eta.eta_minutes }} min</strong>
              ({{ preview.eta.prep_minutes }}m prep + {{ preview.eta.travel_minutes }}m travel)
            </div>
            <div style="font-size:0.8rem;" class="muted">
              Restrictions applied: {{ preview.effective_restrictions.diet }}
              @if (preview.effective_restrictions.allergens.length) {
                · no {{ preview.effective_restrictions.allergens.join(', ') }}
              }
              · Expires {{ preview.expires_at | date: 'shortTime' }}
            </div>
          </div>

          <div class="modal-items">
            @for (item of preview.items; track item.dish_id) {
              <div class="item-row">
                <span>{{ item.quantity }} × {{ item.name }}</span>
                <strong>{{ item.line_total_paise | paiseToRupees }}</strong>
              </div>
            }
          </div>

          <div class="total-row">
            <span>Total Payable (Simulated)</span>
            <strong style="font-size:1.15rem;">{{ preview.total_paise | paiseToRupees }}</strong>
          </div>

          @if (preview.requires_high_value_ack) {
            <div class="banner-warn" style="margin-top:0.85rem;">
              <strong>High-Value Safeguard (&gt; ₹2,000.00):</strong>
              This order totals <strong>{{ preview.total_paise | paiseToRupees }}</strong>.
              Complete Step 1 acknowledgement before placing the order.
              @if (highValueAck(); as ack) {
                <div style="margin-top:0.35rem;color:var(--veg);font-weight:600;">
                  ✓ High-value acknowledgement recorded by server at
                  {{ ack.high_value_ack_granted_at | date: 'shortTime' }}
                </div>
              } @else {
                <div style="margin-top:0.6rem;">
                  <button
                    type="button"
                    class="btn btn-primary btn-sm"
                    [disabled]="acknowledging()"
                    (click)="grantHighValueAck()"
                  >
                    {{
                      acknowledging()
                        ? 'Recording Acknowledgement...'
                        : 'Step 1: Explicitly Acknowledge ' + (preview.total_paise | paiseToRupees)
                    }}
                  </button>
                </div>
              }
            </div>
          }

          @if (errorMsg()) {
            <div class="banner-error" style="margin-top:0.75rem;">{{ errorMsg() }}</div>
          }

          <div class="modal-actions">
            <button
              type="button"
              class="btn btn-secondary"
              [disabled]="placing()"
              (click)="close.emit()"
            >
              Cancel
            </button>
            <button
              type="button"
              class="btn btn-primary"
              [disabled]="placing() || (preview.requires_high_value_ack && !highValueAck())"
              (click)="confirmAndPlace()"
            >
              {{
                placing()
                  ? 'Placing Order...'
                  : preview.requires_high_value_ack
                    ? 'Step 2: Confirm & Place Order'
                    : 'Confirm & Place Order'
              }}
            </button>
          </div>
        </div>
      </div>
    }
  `,
  styles: [
    `
      .modal-backdrop {
        position: fixed;
        inset: 0;
        background: rgba(28, 25, 23, 0.55);
        display: grid;
        place-items: center;
        padding: 1rem;
        z-index: 100;
      }
      .modal-panel {
        width: min(520px, 100%);
        max-height: 90vh;
        overflow-y: auto;
      }
      .modal-header {
        display: flex;
        justify-content: space-between;
        align-items: flex-start;
        gap: 0.75rem;
        margin-bottom: 0.75rem;
      }
      .modal-section {
        background: var(--surface-muted);
        border-radius: 10px;
        padding: 0.65rem 0.8rem;
        margin-bottom: 0.75rem;
      }
      .modal-items {
        display: flex;
        flex-direction: column;
        gap: 0.4rem;
        border-top: 1px solid var(--border);
        border-bottom: 1px solid var(--border);
        padding: 0.65rem 0;
      }
      .item-row,
      .total-row {
        display: flex;
        justify-content: space-between;
        gap: 0.5rem;
      }
      .total-row {
        margin-top: 0.75rem;
      }
      .modal-actions {
        display: flex;
        justify-content: flex-end;
        gap: 0.6rem;
        margin-top: 1rem;
      }
    `,
  ],
})
export class ConfirmationModalComponent implements OnChanges {
  private readonly api = inject(ApiClientService);
  private readonly state = inject(AppStateService);

  @Input() preview: OrderPreviewResponse | null = null;
  @Output() close = new EventEmitter<void>();
  @Output() placed = new EventEmitter<OrderOut>();

  readonly highValueAck = signal<HighValueAckResponse | null>(null);
  readonly acknowledging = signal(false);
  readonly placing = signal(false);
  readonly errorMsg = signal<string | null>(null);
  private idempotencyKey = '';
  private previousActiveElement: HTMLElement | null = null;

  @HostListener('document:keydown.escape')
  onEscapeKey(): void {
    if (this.preview && !this.placing() && !this.acknowledging()) {
      this.close.emit();
    }
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['preview']) {
      const prevVal = changes['preview'].previousValue;
      const curVal = changes['preview'].currentValue;
      if (!prevVal && curVal && typeof document !== 'undefined') {
        this.previousActiveElement =
          document.activeElement instanceof HTMLElement ? document.activeElement : null;
      } else if (prevVal && !curVal) {
        const toFocus = this.previousActiveElement;
        this.previousActiveElement = null;
        if (toFocus && typeof toFocus.focus === 'function') {
          setTimeout(() => toFocus.focus(), 0);
        }
      }
      this.highValueAck.set(null);
      this.errorMsg.set(null);
      this.idempotencyKey =
        typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
          ? `web-${crypto.randomUUID()}`
          : `web-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    }
  }

  async grantHighValueAck(): Promise<void> {
    if (!this.preview || this.acknowledging()) return;
    this.acknowledging.set(true);
    this.errorMsg.set(null);
    try {
      const res = await firstValueFrom(
        this.api.acknowledgeHighValue(this.preview.confirmation_token),
      );
      this.highValueAck.set(res);
    } catch (err) {
      this.errorMsg.set(this.state.extractError(err));
    } finally {
      this.acknowledging.set(false);
    }
  }

  async confirmAndPlace(): Promise<void> {
    if (!this.preview || this.placing()) return;
    if (this.preview.requires_high_value_ack && !this.highValueAck()) {
      this.errorMsg.set('Please complete high-value acknowledgement first.');
      return;
    }
    this.placing.set(true);
    this.errorMsg.set(null);
    try {
      const order = await firstValueFrom(
        this.api.placeOrder(this.preview.confirmation_token, this.idempotencyKey),
      );
      this.state.latestPlacedOrder.set(order);
      this.state.pendingPreview.set(null);
      await Promise.all([this.state.refreshCart(), this.state.refreshOrders()]);
      this.placed.emit(order);
    } catch (err) {
      this.errorMsg.set(this.state.extractError(err));
    } finally {
      this.placing.set(false);
    }
  }
}
