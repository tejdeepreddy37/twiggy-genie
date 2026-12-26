import { CommonModule } from '@angular/common';
import { Component, EventEmitter, OnInit, Output, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { ApiClientService } from '../../core/api/api-client.service';
import { OrderStatus } from '../../core/models/api.models';
import { PaiseToRupeesPipe } from '../../shared/pipes/paise-to-rupees.pipe';
import { AppStateService } from '../../shared/state/app-state.service';

const LIFECYCLE_STEPS: OrderStatus[] = [
  'PLACED',
  'ACCEPTED',
  'PREPARING',
  'OUT_FOR_DELIVERY',
  'DELIVERED',
];

@Component({
  selector: 'app-orders-page',
  standalone: true,
  imports: [CommonModule, PaiseToRupeesPipe],
  template: `
    <section class="card">
      <div class="orders-head">
        <div>
          <h2 style="margin:0;font-size:1.15rem;">Order History & Live Tracking</h2>
          <p class="muted" style="margin:0.2rem 0 0;font-size:0.84rem;">
            Simulated delivery status advances deterministically over time until delivered or cancelled.
          </p>
        </div>
        <button type="button" class="btn btn-secondary btn-sm" (click)="refreshAll()">
          Refresh Orders
        </button>
      </div>

      @if (notice()) {
        <div class="banner-success" style="margin-top:0.75rem;">{{ notice() }}</div>
      }
      @if (errorMsg()) {
        <div class="banner-error" style="margin-top:0.75rem;">{{ errorMsg() }}</div>
      }

      @if (!state.orders().length) {
        <div class="empty-orders">
          <div class="empty-ico" aria-hidden="true">🧾</div>
          <h3 style="margin:0;font-size:1.1rem;">No orders placed yet</h3>
          <p class="muted" style="margin:0.3rem 0 0.9rem;max-width:42ch;font-size:0.88rem;">
            Once you place an order, real-time tracking steps (PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED) will appear here.
          </p>
          <button type="button" class="btn btn-primary" (click)="discover.emit()">
            Discover Restaurants →
          </button>
        </div>
      } @else {
        <div class="orders-list">
          @for (order of state.orders(); track order.id) {
            <article class="order-card">
              <div class="order-top">
                <div>
                  <strong>{{ order.restaurant_name }}</strong>
                  <span class="muted" style="margin-left:0.5rem;font-size:0.82rem;">{{ order.id }}</span>
                </div>
                <span
                  class="badge"
                  [class.badge-veg]="order.status === 'DELIVERED'"
                  [class.badge-nonveg]="order.status === 'CANCELLED'"
                  [class.badge-neutral]="
                    order.status !== 'DELIVERED' && order.status !== 'CANCELLED'
                  "
                >
                  {{ order.status }}
                </span>
              </div>

              @if (order.status !== 'CANCELLED') {
                <div class="timeline">
                  @for (step of lifecycleSteps; track step) {
                    <div class="step" [class.active]="isStepReached(order.status, step)">
                      {{ step }}
                    </div>
                  }
                </div>
              }

              <div class="muted" style="font-size:0.83rem;margin-top:0.5rem;">
                Delivering to {{ order.delivery_address }} · ETA {{ order.eta_minutes }} min · Placed
                {{ order.created_at | date: 'short' }}
              </div>

              <ul class="order-items">
                @for (item of order.items; track item.dish_id) {
                  <li>
                    {{ item.quantity }} × {{ item.dish_name_snapshot }} —
                    {{ item.line_total_paise | paiseToRupees }}
                  </li>
                }
              </ul>

              <div class="order-foot">
                <strong>Total: {{ order.total_paise | paiseToRupees }}</strong>
                <div style="display:flex;gap:0.5rem;">
                  <button
                    type="button"
                    class="btn btn-secondary btn-sm"
                    (click)="refreshOne(order.id)"
                  >
                    Track Status
                  </button>
                  @if (canCancel(order.status)) {
                    @if (confirmCancelId() === order.id) {
                      <button
                        type="button"
                        class="btn btn-danger btn-sm"
                        [disabled]="cancellingId() === order.id"
                        (click)="cancelOrder(order.id)"
                      >
                        {{ cancellingId() === order.id ? 'Cancelling...' : 'Confirm Cancel' }}
                      </button>
                      <button
                        type="button"
                        class="btn btn-secondary btn-sm"
                        [disabled]="cancellingId() === order.id"
                        (click)="confirmCancelId.set(null)"
                      >
                        Keep Order
                      </button>
                    } @else {
                      <button
                        type="button"
                        class="btn btn-danger btn-sm"
                        [disabled]="cancellingId() === order.id"
                        (click)="confirmCancelId.set(order.id)"
                      >
                        Cancel Order
                      </button>
                    }
                  }
                </div>
              </div>
            </article>
          }
        </div>
      }
    </section>
  `,
  styles: [
    `
      .orders-head {
        display: flex;
        justify-content: space-between;
        align-items: flex-start;
        gap: 0.75rem;
        flex-wrap: wrap;
      }
      .empty-orders {
        margin-top: 1rem;
        padding: 2.25rem 1.25rem;
        border-radius: 16px;
        border: 1px dashed var(--border);
        background: var(--surface-soft);
        display: flex;
        flex-direction: column;
        align-items: center;
        text-align: center;
      }
      .empty-ico {
        width: 58px;
        height: 58px;
        border-radius: 18px;
        background: var(--accent-soft);
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 1.65rem;
        margin-bottom: 0.7rem;
      }
      .orders-list {
        display: flex;
        flex-direction: column;
        gap: 0.85rem;
        margin-top: 1rem;
      }
      .order-card {
        border: 1px solid var(--border);
        border-radius: 12px;
        padding: 0.85rem;
      }
      .order-top,
      .order-foot {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 0.6rem;
        flex-wrap: wrap;
      }
      .timeline {
        display: grid;
        grid-template-columns: repeat(5, 1fr);
        gap: 0.35rem;
        margin-top: 0.65rem;
      }
      .step {
        font-size: 0.7rem;
        text-align: center;
        padding: 0.25rem 0.2rem;
        border-radius: 6px;
        background: var(--surface-muted);
        color: var(--ink-muted);
        font-weight: 600;
      }
      .step.active {
        background: var(--accent-soft);
        color: var(--accent-dark);
        border: 1px solid var(--accent);
      }
      .order-items {
        margin: 0.55rem 0;
        padding-left: 1.1rem;
        font-size: 0.88rem;
      }
      @media (max-width: 640px) {
        .timeline {
          grid-template-columns: 1fr 1fr;
        }
      }
    `,
  ],
})
export class OrdersPageComponent implements OnInit {
  private readonly api = inject(ApiClientService);
  readonly state = inject(AppStateService);

  @Output() discover = new EventEmitter<void>();
  readonly lifecycleSteps = LIFECYCLE_STEPS;

  readonly cancellingId = signal<string | null>(null);
  readonly confirmCancelId = signal<string | null>(null);
  readonly notice = signal<string | null>(null);
  readonly errorMsg = signal<string | null>(null);

  async ngOnInit(): Promise<void> {
    await this.state.refreshOrders();
  }

  isStepReached(current: OrderStatus, step: OrderStatus): boolean {
    const idxCur = LIFECYCLE_STEPS.indexOf(current);
    const idxStep = LIFECYCLE_STEPS.indexOf(step);
    return idxCur >= 0 && idxStep >= 0 && idxStep <= idxCur;
  }

  canCancel(status: OrderStatus): boolean {
    return status === 'PLACED' || status === 'ACCEPTED' || status === 'PREPARING';
  }

  async refreshAll(): Promise<void> {
    this.errorMsg.set(null);
    await this.state.refreshOrders();
  }

  async refreshOne(orderId: string): Promise<void> {
    this.errorMsg.set(null);
    try {
      const updated = await firstValueFrom(this.api.trackOrder(orderId));
      this.state.orders.set(
        this.state.orders().map((o) => (o.id === orderId ? updated : o)),
      );
    } catch (err) {
      this.errorMsg.set(this.state.extractError(err));
    }
  }

  async cancelOrder(orderId: string): Promise<void> {
    this.cancellingId.set(orderId);
    this.confirmCancelId.set(null);
    this.errorMsg.set(null);
    this.notice.set(null);
    try {
      const res = await firstValueFrom(this.api.cancelOrder(orderId));
      this.notice.set(
        `Order ${res.order_id} cancelled (simulated refund: ₹${(res.refunded_paise / 100).toFixed(2)}).`,
      );
      await this.state.refreshOrders();
    } catch (err) {
      this.errorMsg.set(this.state.extractError(err));
    } finally {
      this.cancellingId.set(null);
    }
  }
}
