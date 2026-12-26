import { CommonModule } from '@angular/common';
import { Component, EventEmitter, Output, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { ApiClientService } from '../../core/api/api-client.service';
import { OrderPreviewResponse } from '../../core/models/api.models';
import { resolveDishImage } from '../../shared/models/food-images';
import { PaiseToRupeesPipe } from '../../shared/pipes/paise-to-rupees.pipe';
import { AppStateService } from '../../shared/state/app-state.service';

@Component({
  selector: 'app-cart-panel',
  standalone: true,
  imports: [CommonModule, PaiseToRupeesPipe],
  template: `
    <div class="cart-page">
      <div class="page-head">
        <div>
          <h1 style="margin:0;font-size:1.45rem;">My Cart</h1>
          <p class="muted" style="margin:0.2rem 0 0;font-size:0.88rem;">
            Review your items, adjust quantities, and proceed to a verified order preview.
          </p>
        </div>
        <div style="display:flex;gap:0.5rem;flex-wrap:wrap;">
          <button type="button" class="btn btn-secondary btn-sm" (click)="browseCatalog.emit()">
            ← Continue Browsing
          </button>
          @if (state.cart()?.items?.length) {
            <button
              type="button"
              class="btn btn-danger btn-sm"
              [disabled]="busy()"
              (click)="clearCart()"
            >
              Clear Cart
            </button>
          }
        </div>
      </div>

      @if (errorMsg()) {
        <div class="banner-error err-action-bar">
          <span>{{ errorMsg() }}</span>
          @if (needsProfileSetup()) {
            <button type="button" class="btn btn-primary btn-sm" (click)="goToProfile.emit()">
              Go to Profile &amp; Settings →
            </button>
          }
        </div>
      }

      @if (state.cart(); as cart) {
        <section class="cart-kpis" aria-label="Cart summary metrics">
          <div class="card ckpi">
            <span class="muted ckpi-lbl">Items in Cart</span>
            <strong class="ckpi-val">{{ totalItemCount() }}</strong>
          </div>
          <div class="card ckpi">
            <span class="muted ckpi-lbl">Cart Subtotal</span>
            <strong class="ckpi-val">{{ cart.total_paise | paiseToRupees }}</strong>
          </div>
          <div class="card ckpi">
            <span class="muted ckpi-lbl">Delivery Check</span>
            <strong class="ckpi-val" [class.ok]="!missingDelivery()">
              {{ missingDelivery() ? 'Address Needed' : 'Ready' }}
            </strong>
          </div>
        </section>

        @if (!cart.items.length) {
          <section class="card empty-cart">
            <div class="empty-icon" aria-hidden="true">🛒</div>
            <h2 style="margin:0;font-size:1.15rem;">Your cart is empty</h2>
            <p class="muted" style="margin:0.3rem 0 1rem;max-width:42ch;font-size:0.9rem;">
              Explore open restaurants in Discover or ask Genie AI for dish recommendations tailored to your diet and budget.
            </p>
            <button type="button" class="btn btn-primary" (click)="browseCatalog.emit()">
              Browse Restaurants &amp; Menus
            </button>
          </section>
        } @else {
          <div class="cart-grid">
            <!-- Cart Items Column -->
            <section class="card items-card">
              <div class="rest-strip">
                <div>
                  <strong style="font-size:1rem;">{{ cart.restaurant?.name || 'Active Restaurant' }}</strong>
                  @if (cart.restaurant) {
                    <div class="muted" style="font-size:0.8rem;">
                      {{ cart.restaurant.city }} · {{ cart.restaurant.is_open ? 'Open now' : 'Currently closed' }} · Cart v{{ cart.version }}
                    </div>
                  }
                </div>
                <span class="badge badge-lavender">{{ totalItemCount() }} item(s)</span>
              </div>

              <div class="cart-list">
                @for (item of cart.items; track item.dish_id) {
                  <div class="cart-row">
                    <img
                      class="dish-thumb"
                      [src]="dishImage(item.name)"
                      [alt]="item.name"
                      width="76"
                      height="64"
                      loading="lazy"
                    />
                    <div class="item-info">
                      <div class="item-title">{{ item.name }}</div>
                      <div class="muted" style="font-size:0.8rem;">
                        {{ item.unit_price_paise | paiseToRupees }} each
                        @if (item.allergens.length) {
                          · Allergens: {{ item.allergens.join(', ') }}
                        }
                      </div>
                      <button
                        type="button"
                        class="remove-link"
                        [disabled]="busy()"
                        (click)="setQuantity(item.dish_id, 0)"
                      >
                        Remove
                      </button>
                    </div>
                    <div class="item-right">
                      <div class="qty-controls">
                        <button
                          type="button"
                          class="qty-btn"
                          [disabled]="busy()"
                          (click)="setQuantity(item.dish_id, item.quantity - 1)"
                          aria-label="Decrease quantity"
                        >
                          −
                        </button>
                        <span class="qty-val">{{ item.quantity }}</span>
                        <button
                          type="button"
                          class="qty-btn"
                          [disabled]="busy() || item.quantity >= 20"
                          (click)="setQuantity(item.dish_id, item.quantity + 1)"
                          aria-label="Increase quantity"
                        >
                          +
                        </button>
                      </div>
                      <strong class="line-total">{{ item.line_total_paise | paiseToRupees }}</strong>
                    </div>
                  </div>
                }
              </div>
            </section>

            <!-- Summary & Checkout Column -->
            <aside class="card summary-card" aria-label="Checkout Summary">
              <h2 style="margin:0 0 0.85rem;font-size:1.1rem;">Order Summary</h2>

              <div class="delivery-box" [class.delivery-missing]="missingDelivery()">
                <div class="delivery-head">
                  <strong>Delivery Destination</strong>
                  <button type="button" class="link-btn" (click)="goToProfile.emit()">
                    {{ missingDelivery() ? 'Set Now →' : 'Edit' }}
                  </button>
                </div>
                @if (state.profile(); as prof) {
                  @if (!missingDelivery()) {
                    <div style="font-size:0.84rem;margin-top:0.25rem;">
                      {{ prof.default_address }}
                    </div>
                    <div class="muted" style="font-size:0.78rem;margin-top:0.15rem;">
                      {{ prof.default_city }} · Coordinates verified
                    </div>
                  } @else {
                    <div style="font-size:0.82rem;margin-top:0.25rem;">
                      Delivery locality and street address are required before checkout.
                    </div>
                  }
                }
              </div>

              <div class="price-lines">
                <div class="price-row">
                  <span class="muted">Items Subtotal</span>
                  <span>{{ cart.total_paise | paiseToRupees }}</span>
                </div>
                <div class="price-row">
                  <span class="muted">Platform Charges</span>
                  <span class="muted">Calculated at preview</span>
                </div>
                <div class="price-row total-row">
                  <strong>Final Payable</strong>
                  <strong class="final-amt">{{ cart.total_paise | paiseToRupees }}</strong>
                </div>
              </div>

              @if (cart.total_paise > 200000) {
                <div class="banner-warn" style="margin:0.65rem 0;font-size:0.8rem;">
                  Orders above ₹2,000 require explicit second confirmation during preview.
                </div>
              }

              <button
                type="button"
                class="btn btn-primary"
                style="width:100%;margin-top:0.85rem;height:46px;"
                [disabled]="busy()"
                (click)="previewCheckout()"
              >
                {{ busy() ? 'Generating Preview...' : 'Proceed to Checkout →' }}
              </button>
              <p class="muted" style="margin:0.65rem 0 0;font-size:0.76rem;text-align:center;">
                Dietary, allergen, and budget checks run server-side before order placement.
              </p>
            </aside>
          </div>
        }
      } @else {
        <section class="card"><p class="muted">Loading your cart...</p></section>
      }
    </div>
  `,
  styles: [
    `
      .cart-page {
        display: flex;
        flex-direction: column;
        gap: 1rem;
      }
      .cart-kpis {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 0.85rem;
      }
      .ckpi {
        padding: 0.85rem 1rem;
        display: flex;
        flex-direction: column;
        gap: 0.2rem;
      }
      .ckpi-lbl { font-size: 0.78rem; font-weight: 600; }
      .ckpi-val { font-size: 1.2rem; font-weight: 800; color: var(--ink); }
      .ckpi-val.ok { color: #166534; }
      @media (max-width: 600px) {
        .cart-kpis { grid-template-columns: 1fr; }
      }
      .page-head {
        display: flex;
        justify-content: space-between;
        align-items: flex-end;
        gap: 0.75rem;
        flex-wrap: wrap;
      }
      .err-action-bar {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 0.75rem;
        flex-wrap: wrap;
      }
      .empty-cart {
        padding: 2.5rem 1.5rem;
        display: flex;
        flex-direction: column;
        align-items: center;
        text-align: center;
      }
      .empty-icon {
        width: 64px;
        height: 64px;
        border-radius: 20px;
        background: var(--accent-soft);
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 1.85rem;
        margin-bottom: 0.85rem;
      }
      .cart-grid {
        display: grid;
        grid-template-columns: minmax(0, 1.55fr) minmax(290px, 0.95fr);
        gap: 1.15rem;
        align-items: start;
      }
      .rest-strip {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 0.75rem;
        padding-bottom: 0.85rem;
        border-bottom: 1px solid var(--border);
        margin-bottom: 0.85rem;
        flex-wrap: wrap;
      }
      .cart-list {
        display: flex;
        flex-direction: column;
        gap: 0.85rem;
      }
      .cart-row {
        display: flex;
        align-items: center;
        gap: 0.85rem;
        padding-bottom: 0.85rem;
        border-bottom: 1px solid var(--border);
      }
      .cart-row:last-child {
        border-bottom: none;
        padding-bottom: 0;
      }
      .dish-thumb {
        width: 76px;
        height: 64px;
        object-fit: cover;
        border-radius: 12px;
        border: 1px solid var(--border);
        flex-shrink: 0;
      }
      .item-info {
        flex: 1;
        min-width: 0;
      }
      .item-title {
        font-weight: 700;
        font-size: 0.95rem;
        margin-bottom: 0.15rem;
      }
      .remove-link {
        border: none;
        background: transparent;
        color: var(--danger);
        font-size: 0.78rem;
        font-weight: 600;
        padding: 0;
        margin-top: 0.25rem;
        cursor: pointer;
      }
      .item-right {
        display: flex;
        flex-direction: column;
        align-items: flex-end;
        gap: 0.35rem;
        flex-shrink: 0;
      }
      .qty-controls {
        display: inline-flex;
        align-items: center;
        border: 1px solid var(--border);
        border-radius: 999px;
        padding: 0.15rem;
        background: var(--surface-soft);
      }
      .qty-btn {
        width: 28px;
        height: 28px;
        border-radius: 50%;
        border: none;
        background: #ffffff;
        color: var(--ink);
        font-weight: 700;
        cursor: pointer;
      }
      .qty-val {
        min-width: 1.8rem;
        text-align: center;
        font-weight: 700;
        font-size: 0.88rem;
      }
      .line-total {
        font-size: 0.95rem;
      }
      .summary-card {
        position: sticky;
        top: 5rem;
      }
      .delivery-box {
        padding: 0.75rem 0.85rem;
        border-radius: 12px;
        background: #ecfdf5;
        border: 1px solid #a7f3d0;
        margin-bottom: 0.95rem;
      }
      .delivery-box.delivery-missing {
        background: #fef3c7;
        border-color: #fde68a;
      }
      .delivery-head {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 0.5rem;
        font-size: 0.85rem;
      }
      .link-btn {
        border: none;
        background: transparent;
        color: var(--accent-dark);
        font-weight: 700;
        font-size: 0.8rem;
        cursor: pointer;
        padding: 0;
      }
      .price-lines {
        display: flex;
        flex-direction: column;
        gap: 0.55rem;
      }
      .price-row {
        display: flex;
        justify-content: space-between;
        font-size: 0.88rem;
      }
      .total-row {
        padding-top: 0.65rem;
        border-top: 1px solid var(--border);
        font-size: 1rem;
      }
      .final-amt {
        font-size: 1.2rem;
        color: var(--accent-dark);
      }
      @media (max-width: 900px) {
        .cart-grid {
          grid-template-columns: 1fr;
        }
        .summary-card {
          position: static;
        }
      }
      @media (max-width: 520px) {
        .cart-row {
          flex-wrap: wrap;
        }
        .item-right {
          width: 100%;
          flex-direction: row;
          justify-content: space-between;
          align-items: center;
        }
      }
    `,
  ],
})
export class CartPanelComponent {
  private readonly api = inject(ApiClientService);
  readonly state = inject(AppStateService);

  @Output() previewReady = new EventEmitter<OrderPreviewResponse>();
  @Output() browseCatalog = new EventEmitter<void>();
  @Output() goToProfile = new EventEmitter<void>();

  readonly busy = signal(false);
  readonly errorMsg = signal<string | null>(null);
  readonly needsProfileSetup = signal(false);

  dishImage(dishName: string): string {
    return resolveDishImage(dishName, null);
  }

  totalItemCount(): number {
    return (this.state.cart()?.items ?? []).reduce((s, i) => s + i.quantity, 0);
  }

  missingDelivery(): boolean {
    const prof = this.state.profile();
    return !prof?.default_address?.trim() || prof.default_lat == null || prof.default_lng == null;
  }

  async setQuantity(dishId: string, nextQty: number): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    this.errorMsg.set(null);
    this.needsProfileSetup.set(false);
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
    this.needsProfileSetup.set(false);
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
    // Always fetch latest profile in case user just saved in Profile & Settings
    const prof = this.state.profile() ?? (await this.state.refreshProfile());
    if (!prof?.default_address?.trim() || prof.default_lat == null || prof.default_lng == null) {
      this.needsProfileSetup.set(true);
      this.errorMsg.set(
        'Delivery address and location are required before checkout. Please update them in Profile & Settings.',
      );
      return;
    }
    this.busy.set(true);
    this.errorMsg.set(null);
    this.needsProfileSetup.set(false);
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
