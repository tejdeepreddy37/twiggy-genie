import { CommonModule } from '@angular/common';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { AuthService } from '../../core/auth/auth.service';
import { OrderOut, OrderPreviewResponse } from '../../core/models/api.models';
import { BuddyCompanionComponent } from '../../shared/components/buddy-companion.component';
import { ConfirmationModalComponent } from '../../shared/components/confirmation-modal.component';
import { PaiseToRupeesPipe } from '../../shared/pipes/paise-to-rupees.pipe';
import { AppStateService } from '../../shared/state/app-state.service';
import { CartPanelComponent } from '../cart/cart-panel.component';
import { CatalogPageComponent } from '../catalog/catalog.component';
import { GenieChatComponent } from '../genie-chat/genie-chat.component';
import { HealthPageComponent } from '../health/health-page.component';
import { HomeDashboardComponent } from '../home/home-dashboard.component';
import { OrdersPageComponent } from '../orders/orders-page.component';
import { ProfilePageComponent } from '../profile/profile-page.component';

type ActiveTab = 'home' | 'chat' | 'catalog' | 'orders' | 'health' | 'planner' | 'profile';

@Component({
  selector: 'app-workspace',
  standalone: true,
  imports: [
    CommonModule,
    FormsModule,
    HomeDashboardComponent,
    GenieChatComponent,
    CatalogPageComponent,
    OrdersPageComponent,
    HealthPageComponent,
    ProfilePageComponent,
    CartPanelComponent,
    ConfirmationModalComponent,
    BuddyCompanionComponent,
    PaiseToRupeesPipe,
  ],
  template: `
    <div class="app-shell">
      <header class="topbar">
        <div class="topbar-inner">
          <div class="brand-cluster">
            <button type="button" class="brand-btn" (click)="selectTab('home')">
              <span class="brand-icon" aria-hidden="true">🍽️</span>
              <span>
                <strong>Twiggy Genie</strong>
                <small class="brand-sub">AI Food &amp; Nutrition Companion</small>
              </span>
            </button>

            <button
              type="button"
              class="location-pill"
              (click)="selectTab('profile')"
              title="Change delivery location"
            >
              📍 {{ state.profile()?.default_city || 'Set Location' }}
            </button>
          </div>

          <form class="global-search" (ngSubmit)="submitGlobalSearch()">
            <input
              class="input search-input"
              type="search"
              name="globalSearch"
              [(ngModel)]="searchDraft"
              placeholder="Search dishes, cuisines, restaurants or ask Genie..."
              aria-label="Global restaurant and dish search"
            />
          </form>

          <div class="top-actions">
            @if (state.profile(); as p) {
              <span class="badge badge-veg hide-sm">{{ p.diet }}</span>
              @if (p.default_budget_paise) {
                <span class="badge badge-lavender hide-sm">
                  {{ p.default_budget_paise | paiseToRupees }}
                </span>
              }
            }
            <button
              type="button"
              class="btn btn-secondary btn-sm mobile-menu-btn"
              [attr.aria-expanded]="mobileMenuOpen()"
              aria-controls="mobile-drawer"
              (click)="mobileMenuOpen.set(!mobileMenuOpen())"
            >
              {{ mobileMenuOpen() ? 'Close' : 'Menu' }}
            </button>
            <button type="button" class="btn btn-secondary btn-sm hide-sm" (click)="signOut()">
              Sign Out
            </button>
          </div>
        </div>

        @if (mobileMenuOpen()) {
          <nav id="mobile-drawer" class="mobile-drawer" aria-label="Mobile sections">
            <button type="button" class="btn btn-secondary btn-sm" (click)="selectTab('planner')">
              Meal Planner
            </button>
            <button type="button" class="btn btn-secondary btn-sm" (click)="selectTab('profile')">
              Profile &amp; Settings
            </button>
            <button type="button" class="btn btn-danger btn-sm" (click)="signOut()">
              Sign Out
            </button>
          </nav>
        }
      </header>

      <div class="workspace-frame">
        <!-- Desktop Left Sidebar -->
        <aside class="sidebar-nav card" aria-label="Primary Navigation">
          <nav class="side-links">
            <button
              type="button"
              class="side-item"
              [class.active]="activeTab() === 'home'"
              (click)="selectTab('home')"
            >
              🏠 Home
            </button>
            <button
              type="button"
              class="side-item"
              [class.active]="activeTab() === 'chat'"
              (click)="selectTab('chat')"
            >
              ✨ Genie AI
            </button>
            <button
              type="button"
              class="side-item"
              [class.active]="activeTab() === 'catalog'"
              (click)="selectTab('catalog')"
            >
              🔍 Discover
            </button>
            <button
              type="button"
              class="side-item"
              [class.active]="activeTab() === 'orders'"
              (click)="selectTab('orders')"
            >
              🧾 Orders ({{ state.orders().length }})
            </button>
            <button
              type="button"
              class="side-item"
              [class.active]="activeTab() === 'health'"
              (click)="selectTab('health')"
            >
              💚 My Health
            </button>
            <button
              type="button"
              class="side-item"
              [class.active]="activeTab() === 'planner'"
              (click)="selectTab('planner')"
            >
              🗓️ Meal Planner
            </button>
            <button
              type="button"
              class="side-item"
              [class.active]="activeTab() === 'profile'"
              (click)="selectTab('profile')"
            >
              ⚙️ Profile &amp; Settings
            </button>
          </nav>

          <div class="pro-box">
            <strong>{{ state.selectedPet().monogram }} {{ state.selectedPet().name }}</strong>
            <p class="muted" style="margin:0.2rem 0 0;font-size:0.76rem;">
              {{ state.selectedPet().title }} · Active Companion
            </p>
          </div>
        </aside>

        <!-- Center Main Content -->
        <main class="main-col">
          @if (orderPlacedBanner(); as order) {
            <div class="banner-success" style="margin-bottom:0.85rem;">
              Order <strong>{{ order.id }}</strong> placed ({{ order.status }}) · Total
              {{ order.total_paise | paiseToRupees }} · ETA {{ order.eta_minutes }} min.
            </div>
          }

          @switch (activeTab()) {
            @case ('home') {
              <app-home-dashboard (navigate)="selectTab($event)" />
            }
            @case ('chat') {
              <div class="chat-with-companion">
                <app-buddy-companion />
                <app-genie-chat (openPreviewModal)="openModal($event)" />
              </div>
            }
            @case ('catalog') {
              <app-catalog-page />
            }
            @case ('orders') {
              <app-orders-page />
            }
            @case ('health') {
              <app-health-page mode="health" (askGenieForPlan)="selectTab('chat')" />
            }
            @case ('planner') {
              <app-health-page mode="planner" (askGenieForPlan)="selectTab('chat')" />
            }
            @case ('profile') {
              <app-profile-page />
            }
          }
        </main>

        <!-- Right Sticky Cart Column -->
        <aside class="cart-col">
          <app-cart-panel
            (previewReady)="openModal($event)"
            (browseCatalog)="selectTab('catalog')"
          />
        </aside>
      </div>

      <!-- Mobile Bottom Navigation Bar -->
      <nav class="mobile-bottom-nav" aria-label="Mobile Bottom Navigation">
        <button
          type="button"
          class="mnav-btn"
          [class.active]="activeTab() === 'home'"
          (click)="selectTab('home')"
        >
          <span>🏠</span>
          <span>Home</span>
        </button>
        <button
          type="button"
          class="mnav-btn"
          [class.active]="activeTab() === 'chat'"
          (click)="selectTab('chat')"
        >
          <span>✨</span>
          <span>Genie</span>
        </button>
        <button
          type="button"
          class="mnav-btn"
          [class.active]="activeTab() === 'catalog'"
          (click)="selectTab('catalog')"
        >
          <span>🔍</span>
          <span>Discover</span>
        </button>
        <button
          type="button"
          class="mnav-btn"
          [class.active]="activeTab() === 'orders'"
          (click)="selectTab('orders')"
        >
          <span>🧾</span>
          <span>Orders</span>
        </button>
        <button
          type="button"
          class="mnav-btn"
          [class.active]="activeTab() === 'health'"
          (click)="selectTab('health')"
        >
          <span>💚</span>
          <span>Health</span>
        </button>
      </nav>

      <app-confirmation-modal
        [preview]="modalPreview()"
        (close)="modalPreview.set(null)"
        (placed)="onOrderPlaced($event)"
      />
    </div>
  `,
  styles: [
    `
      .topbar {
        background: rgba(255, 255, 255, 0.92);
        backdrop-filter: blur(12px);
        border-bottom: 1px solid var(--border);
        position: sticky;
        top: 0;
        z-index: 30;
      }
      .topbar-inner {
        max-width: 1400px;
        margin: 0 auto;
        padding: 0.65rem 1rem;
        display: flex;
        align-items: center;
        gap: 0.85rem;
        justify-content: space-between;
      }
      .brand-cluster {
        display: flex;
        align-items: center;
        gap: 0.65rem;
        flex-shrink: 0;
      }
      .brand-btn {
        border: none;
        background: transparent;
        display: inline-flex;
        align-items: center;
        gap: 0.5rem;
        text-align: left;
        cursor: pointer;
        padding: 0;
        color: var(--ink);
      }
      .brand-icon {
        width: 36px;
        height: 36px;
        border-radius: 12px;
        background: var(--accent-soft);
        display: grid;
        place-items: center;
        font-size: 1.15rem;
      }
      .brand-sub {
        display: block;
        font-size: 0.7rem;
        color: var(--ink-muted);
      }
      .location-pill {
        border: 1px solid var(--border);
        background: var(--surface-soft);
        color: var(--ink);
        border-radius: 999px;
        padding: 0.35rem 0.75rem;
        font-size: 0.8rem;
        font-weight: 600;
        cursor: pointer;
      }
      .global-search {
        flex: 1;
        max-width: 440px;
      }
      .search-input {
        border-radius: 999px;
        background: var(--surface-soft);
      }
      .top-actions {
        display: flex;
        align-items: center;
        gap: 0.45rem;
        flex-shrink: 0;
      }
      .mobile-menu-btn,
      .mobile-drawer,
      .mobile-bottom-nav {
        display: none;
      }
      .workspace-frame {
        max-width: 1400px;
        margin: 1rem auto;
        padding: 0 1rem 3rem;
        display: grid;
        grid-template-columns: 220px minmax(0, 1fr) 330px;
        gap: 1rem;
        align-items: start;
      }
      .sidebar-nav {
        position: sticky;
        top: 4.8rem;
        display: flex;
        flex-direction: column;
        gap: 1rem;
        padding: 0.85rem;
      }
      .side-links {
        display: flex;
        flex-direction: column;
        gap: 0.3rem;
      }
      .side-item {
        text-align: left;
        border: none;
        background: transparent;
        color: var(--ink-muted);
        font-weight: 600;
        font-size: 0.9rem;
        padding: 0.55rem 0.75rem;
        border-radius: 12px;
        cursor: pointer;
      }
      .side-item:hover {
        background: var(--surface-soft);
        color: var(--ink);
      }
      .side-item.active {
        background: var(--accent-soft);
        color: var(--accent-dark);
      }
      .pro-box {
        background: linear-gradient(135deg, #f5f3ff, #ecfdf5);
        border: 1px solid var(--border);
        border-radius: 14px;
        padding: 0.7rem 0.8rem;
        font-size: 0.85rem;
      }
      .cart-col {
        position: sticky;
        top: 4.8rem;
      }
      .chat-with-companion {
        display: flex;
        flex-direction: column;
        gap: 0.75rem;
      }
      @media (max-width: 1100px) {
        .workspace-frame {
          grid-template-columns: 200px minmax(0, 1fr);
        }
        .cart-col {
          grid-column: 1 / -1;
          position: static;
        }
      }
      @media (max-width: 768px) {
        .topbar-inner {
          flex-wrap: wrap;
        }
        .global-search {
          order: 3;
          max-width: 100%;
          flex-basis: 100%;
        }
        .hide-sm,
        .sidebar-nav {
          display: none;
        }
        .mobile-menu-btn {
          display: inline-flex;
        }
        .mobile-drawer {
          display: flex;
          gap: 0.5rem;
          flex-wrap: wrap;
          padding: 0.65rem 1rem;
          border-top: 1px solid var(--border);
          background: var(--surface);
        }
        .workspace-frame {
          grid-template-columns: 1fr;
          padding-bottom: 5.5rem;
        }
        .mobile-bottom-nav {
          display: grid;
          grid-template-columns: repeat(5, 1fr);
          position: fixed;
          left: 0;
          right: 0;
          bottom: 0;
          background: rgba(255, 255, 255, 0.96);
          backdrop-filter: blur(10px);
          border-top: 1px solid var(--border);
          padding: 0.4rem 0.25rem;
          z-index: 45;
        }
        .mnav-btn {
          border: none;
          background: transparent;
          display: flex;
          flex-direction: column;
          align-items: center;
          gap: 0.1rem;
          font-size: 0.7rem;
          font-weight: 600;
          color: var(--ink-muted);
          cursor: pointer;
          padding: 0.25rem;
        }
        .mnav-btn.active {
          color: var(--accent-dark);
        }
      }
    `,
  ],
})
export class WorkspaceComponent implements OnInit {
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);
  readonly state = inject(AppStateService);

  readonly activeTab = signal<ActiveTab>('home');
  readonly mobileMenuOpen = signal(false);
  readonly modalPreview = signal<OrderPreviewResponse | null>(null);
  readonly orderPlacedBanner = signal<OrderOut | null>(null);
  searchDraft = '';

  async ngOnInit(): Promise<void> {
    await this.state.refreshBootstrap();
  }

  selectTab(tab: ActiveTab): void {
    this.activeTab.set(tab);
    this.mobileMenuOpen.set(false);
    if (tab !== 'orders') {
      this.orderPlacedBanner.set(null);
    }
  }

  submitGlobalSearch(): void {
    this.state.globalSearchQuery.set(this.searchDraft.trim());
    this.selectTab('catalog');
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
