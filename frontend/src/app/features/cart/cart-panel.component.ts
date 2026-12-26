import { CommonModule } from '@angular/common';
import { Component, EventEmitter, Output, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { ApiClientService } from '../../core/api/api-client.service';
import { OrderPreviewResponse } from '../../core/models/api.models';
import { PaiseToRupeesPipe } from '../../shared/pipes/paise-to-rupees.pipe';
import { AppStateService } from '../../shared/state/app-state.service';

@Component({
  selector: 'app-cart-panel',
  standalone: true,
  imports: [CommonModule, PaiseToRupeesPipe],
  template: `
    <aside class="card cart-card" aria-label="Live Cart">
      <div class="cart-head">
        <div>
          <h3 style="margin:0;font-size:1.05rem;">Your Cart</h3>
          @if (state.cart(); as c) {
            @if (c.restaurant) {
              <div style="font-size:0.82rem;" class="muted">
                {{ c.restaurant.name }} · {{ c.restaurant.is_open ? 'Open' : 'Closed' }} · v{{ c.version }}
              </div>
            }
          }
        </div>
        @if (state.cart()?.items?.length) {
          <button
            type="button"
            class="btn btn-secondary btn-sm"
            [disabled]="busy()"
            (click)="clearCart()"
          >
            Clear
          </button>
        }
      </div>

      @if (errorMsg()) {
        <div class="banner-error" style="margin:0.6rem 0;">{{ errorMsg() }}</div>
      }

      @if (state.cart(); as cart) {
        @if (!cart.items.length) {
          <p class="muted" style="font-size:0.9rem;margin:0.85rem 0 0.65rem;">
            Your cart is empty. Ask Twiggy Genie or browse restaurants to add dishes.
          </p>
          <button
            type="button"
            class="btn btn-secondary btn-sm"
            (click)="browseCatalog.emit()"
          >
            Browse Restaurants & Menus
          </button>
        } @else {
          <div class="cart-list">
            @for (item of cart.items; track item.dish_id) {
              <div class="cart-row">
                <div style="flex:1;">
                  <div style="font-weight:600;font-size:0.92rem;">{{ item.name }}</div>
                  <div class="muted" style="font-size:0.78rem;">
                    {{ item.unit_price_paise | paiseToRupees }} each
                    @if (item.allergens.length) {
                      · allergens: {{ item.allergens.join(', ') }}
                    }
                  </div>
                </div>
                <div class="qty-controls">
                  <button
                    type="button"
                    class="btn btn-secondary btn-sm"
                    [disabled]="busy()"
                    (click)="setQuantity(item.dish_id, item.quantity - 1)"
                    aria-label="Decrease quantity"
                  >
                    −
                  </button>
                  <span style="min-width:1.4rem;text-align:center;font-weight:600;">
                    {{ item.quantity }}
                  </span>
                  <button
                    type="button"
                    class="btn btn-secondary btn-sm"
                    [disabled]="busy() || item.quantity >= 20"
                    (click)="setQuantity(item.dish_id, item.quantity + 1)"
                    aria-label="Increase quantity"
                  >
                    +
                  </button>
                </div>
                <strong style="min-width:4.8rem;text-align:right;font-size:0.9rem;">
                  {{ item.line_total_paise | paiseToRupees }}
                </strong>
              </div>
            }
          </div>

          <div class="cart-footer">
            <div class="total-line">
              <span>Cart Total</span>
              <strong style="font-size:1.1rem;">{{ cart.total_paise | paiseToRupees }}</strong>
            </div>
            @if (cart.total_paise > 200000) {
              <div class="banner-warn" style="margin:0.5rem 0;font-size:0.8rem;">
                Above ₹2,000: checkout will require explicit second confirmation.
              </div>
            }
            <button
              type="button"
              class="btn btn-primary"
              style="width:100%;margin-top:0.5rem;"
              [disabled]="busy()"
              (click)="previewCheckout()"
            >
              {{ busy() ? 'Generating Preview...' : 'Preview & Confirm Order' }}
            </button>
          </div>
        }
      } @else {
        <p class="muted" style="font-size:0.88rem;">Loading cart...</p>
      }
    </aside>
  `,
  styles: [
    `
      .cart-head {
        display: flex;
        justify-content: space-between;
        align-items: flex-start;
        gap: 0.5rem;
      }
      .cart-list {
        display: flex;
        flex-direction: column;
        gap: 0.65rem;
        margin: 0.75rem 0;
      }
      .cart-row {
        display: flex;
        align-items: center;
        gap: 0.5rem;
        padding-bottom: 0.55rem;
        border-bottom: 1px solid var(--border);
      }
      .qty-controls {
        display: inline-flex;
        align-items: center;
        gap: 0.25rem;
      }
      .total-line {
        display: flex;
        justify-content: space-between;
        align-items: center;
      }
    `,
  ],
})
export class CartPanelComponent {
  private readonly api = inject(ApiClientService);
  readonly state = inject(AppStateService);

  @Output() previewReady = new EventEmitter<OrderPreviewResponse>();
  @Output() browseCatalog = new EventEmitter<void>();

  readonly busy = signal(false);
  readonly errorMsg = signal<string | null>(null);

  async setQuantity(dishId: string, nextQty: number): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    this.errorMsg.set(null);
    try {
      const updated = await firstValueFrom(this.api.updateCartItem(dishId, Math.max(0, nextQty)));
      this.state.applyCartUpdate(updated);
    } catch (err) {
      this.errorMsg.set(this.state.extractError(err));
    } finally {
      this.busy.set(false);
    }
  }

  async clearCart(): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    this.errorMsg.set(null);
    try {
      await firstValueFrom(this.api.clearCart());
      this.state.pendingPreview.set(null);
      await this.state.refreshCart();
    } catch (err) {
      this.errorMsg.set(this.state.extractError(err));
    } finally {
      this.busy.set(false);
    }
  }

  async previewCheckout(): Promise<void> {
    if (this.busy()) return;
    const prof = this.state.profile();
    if (!prof?.default_address?.trim() || prof.default_lat == null || prof.default_lng == null) {
      this.errorMsg.set(
        'Delivery address and location are required before checkout. Please set them in Profile first.',
      );
      return;
    }
    this.busy.set(true);
    this.errorMsg.set(null);
    this.state.setBuddyState('thinking', 'Validating cart & delivery ETA...');
    try {
      const payload = {
        delivery_address: prof.default_address.trim(),
        delivery_lat: prof.default_lat,
        delivery_lng: prof.default_lng,
      };
      const preview = await firstValueFrom(this.api.previewOrder(payload));
      this.state.pendingPreview.set(preview);
      this.state.setBuddyState('success', 'Order preview ready to confirm!', 3500);
      this.previewReady.emit(preview);
    } catch (err) {
      this.errorMsg.set(this.state.extractError(err));
      this.state.setBuddyState('idle');
    } finally {
      this.busy.set(false);
    }
  }
}
