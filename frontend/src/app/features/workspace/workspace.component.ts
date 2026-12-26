import { CommonModule } from '@angular/common';
import { Component, OnInit, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { AuthService } from '../../core/auth/auth.service';
import { OrderOut, OrderPreviewResponse } from '../../core/models/api.models';
import { ConfirmationModalComponent } from '../../shared/components/confirmation-modal.component';
import { BuddyCompanionComponent } from '../../shared/components/buddy-companion.component';
import { RoamingPetStageComponent } from '../../shared/components/roaming-pet-stage.component';
import { PaiseToRupeesPipe } from '../../shared/pipes/paise-to-rupees.pipe';
import { AppStateService } from '../../shared/state/app-state.service';
import { CartPanelComponent } from '../cart/cart-panel.component';
import { CatalogPageComponent } from '../catalog/catalog.component';
import { GenieChatComponent } from '../genie-chat/genie-chat.component';
import { OrdersPageComponent } from '../orders/orders-page.component';
import { ProfilePageComponent } from '../profile/profile-page.component';

type ActiveTab = 'chat' | 'catalog' | 'orders' | 'profile';

@Component({
  selector: 'app-workspace',
  standalone: true,
  imports: [
    CommonModule,
    GenieChatComponent,
    CatalogPageComponent,
    OrdersPageComponent,
    ProfilePageComponent,
    CartPanelComponent,
    ConfirmationModalComponent,
    BuddyCompanionComponent,
    RoamingPetStageComponent,
    PaiseToRupeesPipe,
  ],
  template: `
    <div class="app-shell">
      <header class="topbar">
        <div class="topbar-inner">
          <div class="brand">
            <strong>Twiggy Genie</strong>
            <span class="badge badge-neutral">
              {{ state.selectedPet().monogram }} {{ state.selectedPet().name }}
            </span>
            @if (state.profile(); as p) {
              <span class="badge badge-veg">{{ p.diet }}</span>
              @if (p.default_city) {
                <span class="badge badge-neutral">{{ p.default_city }}</span>
              }
              @if (p.default_budget_paise) {
                <span class="badge badge-neutral">
                  Budget {{ p.default_budget_paise | paiseToRupees }}
                </span>
              }
              @for (alg of p.allergens; track alg) {
                <span class="badge badge-nonveg">no {{ alg }}</span>
              }
            }
          </div>

          <button
            type="button"
            class="btn btn-secondary btn-sm mobile-menu-btn"
            [attr.aria-expanded]="mobileMenuOpen()"
            aria-controls="workspace-nav"
            (click)="mobileMenuOpen.set(!mobileMenuOpen())"
          >
            {{ mobileMenuOpen() ? 'Close Menu' : 'Menu' }}
          </button>

          <nav
            id="workspace-nav"
            class="nav-tabs"
            [class.mobile-open]="mobileMenuOpen()"
            aria-label="Main Sections"
          >
            <button
              type="button"
              class="btn btn-sm"
              [class.btn-primary]="activeTab() === 'chat'"
              [class.btn-secondary]="activeTab() !== 'chat'"
              (click)="selectTab('chat')"
            >
              Genie Chat
            </button>
            <button
              type="button"
              class="btn btn-sm"
              [class.btn-primary]="activeTab() === 'catalog'"
              [class.btn-secondary]="activeTab() !== 'catalog'"
              (click)="selectTab('catalog')"
            >
              Restaurants & Menus
            </button>
            <button
              type="button"
              class="btn btn-sm"
              [class.btn-primary]="activeTab() === 'orders'"
              [class.btn-secondary]="activeTab() !== 'orders'"
              (click)="selectTab('orders')"
            >
              Orders ({{ state.orders().length }})
            </button>
            <button
              type="button"
              class="btn btn-sm"
              [class.btn-primary]="activeTab() === 'profile'"
              [class.btn-secondary]="activeTab() !== 'profile'"
              (click)="selectTab('profile')"
            >
              Profile
            </button>
            <button type="button" class="btn btn-secondary btn-sm" (click)="signOut()">
              Sign Out
            </button>
          </nav>
        </div>
      </header>

      <main class="main-grid">
        <div class="primary-col">
          @if (orderPlacedBanner(); as order) {
            <div class="banner-success" style="margin-bottom:0.85rem;">
              Order <strong>{{ order.id }}</strong> placed ({{ order.status }}) · Total
              {{ order.total_paise | paiseToRupees }} · ETA {{ order.eta_minutes }} min.
            </div>
          }

          @switch (activeTab()) {
            @case ('chat') {
              <app-genie-chat (openPreviewModal)="openModal($event)" />
            }
            @case ('catalog') {
              <app-catalog-page />
            }
            @case ('orders') {
              <app-orders-page />
            }
            @case ('profile') {
              <app-profile-page />
            }
          }
        </div>

        <div class="side-col">
          <app-buddy-companion />
          <app-cart-panel
            (previewReady)="openModal($event)"
            (browseCatalog)="selectTab('catalog')"
          />
        </div>
      </main>

      <app-confirmation-modal
        [preview]="modalPreview()"
        (close)="modalPreview.set(null)"
        (placed)="onOrderPlaced($event)"
      />

      <app-roaming-pet-stage
        [modalOpen]="modalPreview() !== null"
        (interact)="focusGenieChat()"
      />
    </div>
  `,
  styles: [
    `
      .topbar {
        background: var(--surface);
        border-bottom: 1px solid var(--border);
        position: sticky;
        top: 0;
        z-index: 20;
      }
      .topbar-inner {
        max-width: 1240px;
        margin: 0 auto;
        padding: 0.75rem 1rem;
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 0.75rem;
        flex-wrap: wrap;
      }
      .brand {
        display: flex;
        align-items: center;
        gap: 0.45rem;
        flex-wrap: wrap;
      }
      .nav-tabs {
        display: flex;
        gap: 0.45rem;
        flex-wrap: wrap;
      }
      .mobile-menu-btn {
        display: none;
      }
      @media (max-width: 768px) {
        .mobile-menu-btn {
          display: inline-flex;
        }
        .nav-tabs {
          display: none;
          width: 100%;
          padding-top: 0.5rem;
          border-top: 1px solid var(--border);
        }
        .nav-tabs.mobile-open {
          display: flex;
        }
      }
      .main-grid {
        max-width: 1240px;
        margin: 1rem auto;
        padding: 0 1rem 7.5rem;
        display: grid;
        grid-template-columns: minmax(0, 1fr) 340px;
        gap: 1rem;
        align-items: start;
      }
      .side-col {
        position: sticky;
        top: 4.5rem;
      }
      @media (max-width: 960px) {
        .main-grid {
          grid-template-columns: 1fr;
        }
        .side-col {
          position: static;
        }
      }
    `,
  ],
})
export class WorkspaceComponent implements OnInit {
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);
  readonly state = inject(AppStateService);

  readonly activeTab = signal<ActiveTab>('chat');
  readonly mobileMenuOpen = signal(false);
  readonly modalPreview = signal<OrderPreviewResponse | null>(null);
  readonly orderPlacedBanner = signal<OrderOut | null>(null);

  selectTab(tab: ActiveTab): void {
    this.activeTab.set(tab);
    this.mobileMenuOpen.set(false);
    if (tab !== 'orders') {
      this.orderPlacedBanner.set(null);
    }
  }

  focusGenieChat(): void {
    this.selectTab('chat');
    if (typeof document !== 'undefined') {
      setTimeout(() => {
        const input = document.querySelector<HTMLInputElement>('app-genie-chat input[name="draft"]');
        input?.focus();
      }, 40);
    }
  }

  async ngOnInit(): Promise<void> {
    await this.state.refreshBootstrap();
  }

  openModal(preview: OrderPreviewResponse): void {
    this.modalPreview.set(preview);
  }

  onOrderPlaced(order: OrderOut): void {
    this.modalPreview.set(null);
    this.orderPlacedBanner.set(order);
    this.state.setBuddyState('order-placed', `Order ${order.id} placed!`, 5000);
    this.activeTab.set('orders');
  }

  signOut(): void {
    this.auth.logout();
    this.state.resetAll();
    void this.router.navigate(['/auth']);
  }
}
