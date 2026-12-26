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

export type ActiveTab =
  | 'home'
  | 'chat'
  | 'catalog'
  | 'cart'
  | 'orders'
  | 'health'
  | 'planner'
  | 'profile';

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
    <div class="app-layout">
      <!-- Full-Height Desktop Left Sidebar -->
      <aside class="sidebar-nav" aria-label="Primary Navigation">
        <div class="sidebar-brand">
          <button type="button" class="brand-btn" (click)="selectTab('home')">
            <span class="brand-icon" aria-hidden="true">🍽️</span>
            <span class="brand-copy">
              <strong>Twiggy Genie</strong>
              <small>AI Food &amp; Nutrition</small>
            </span>
          </button>
        </div>

        <nav class="side-links">
          <button
            type="button"
            class="side-item"
            [class.active]="activeTab() === 'home'"
            (click)="selectTab('home')"
          >
            <span class="nav-ico" aria-hidden="true">🏠</span>
            <span>Home</span>
          </button>
          <button
            type="button"
            class="side-item"
            [class.active]="activeTab() === 'chat'"
            (click)="selectTab('chat')"
          >
            <span class="nav-ico" aria-hidden="true">✨</span>
            <span>Genie AI</span>
          </button>
          <button
            type="button"
            class="side-item"
            [class.active]="activeTab() === 'catalog'"
            (click)="selectTab('catalog')"
          >
            <span class="nav-ico" aria-hidden="true">🔍</span>
            <span>Discover</span>
          </button>
          <button
            type="button"
            class="side-item"
            [class.active]="activeTab() === 'cart'"
            (click)="selectTab('cart')"
          >
            <span class="nav-ico" aria-hidden="true">🛒</span>
            <span class="nav-label">My Cart</span>
            @if (cartItemCount() > 0) {
              <span class="nav-count">{{ cartItemCount() }}</span>
            }
          </button>
          <button
            type="button"
            class="side-item"
            [class.active]="activeTab() === 'orders'"
            (click)="selectTab('orders')"
          >
            <span class="nav-ico" aria-hidden="true">🧾</span>
            <span class="nav-label">Orders</span>
            @if (state.orders().length > 0) {
              <span class="nav-count nav-count-muted">{{ state.orders().length }}</span>
            }
          </button>
          <button
            type="button"
            class="side-item"
            [class.active]="activeTab() === 'health'"
            (click)="selectTab('health')"
          >
            <span class="nav-ico" aria-hidden="true">💚</span>
            <span>My Health</span>
          </button>
          <button
            type="button"
            class="side-item"
            [class.active]="activeTab() === 'planner'"
            (click)="selectTab('planner')"
          >
            <span class="nav-ico" aria-hidden="true">🗓️</span>
            <span>Meal Planner</span>
          </button>
          <button
            type="button"
            class="side-item"
            [class.active]="activeTab() === 'profile'"
            (click)="selectTab('profile')"
          >
            <span class="nav-ico" aria-hidden="true">⚙️</span>
            <span>Profile &amp; Settings</span>
          </button>
        </nav>

        <div class="sidebar-footer">
          <div class="companion-pill">
            <div class="companion-avatar">{{ state.selectedPet().monogram }}</div>
            <div style="min-width:0;">
              <strong style="font-size:0.84rem;display:block;">{{ state.selectedPet().name }}</strong>
              <span class="muted" style="font-size:0.72rem;display:block;">{{ state.selectedPet().title }}</span>
            </div>
          </div>
          <button type="button" class="btn btn-secondary btn-sm signout-btn" (click)="signOut()">
            Sign Out
          </button>
        </div>
      </aside>

      <!-- Main Column: Topbar + Content -->
      <div class="content-shell">
        <header class="topbar">
          <div class="topbar-inner">
            <div class="mobile-brand-cluster">
              <button type="button" class="brand-btn mobile-only" (click)="selectTab('home')">
                <span class="brand-icon" aria-hidden="true">🍽️</span>
                <strong>Twiggy Genie</strong>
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
                placeholder="Search dishes, cuisines, restaurants..."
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
                class="cart-quick-btn"
                (click)="selectTab('cart')"
                [class.active]="activeTab() === 'cart'"
                aria-label="Open My Cart"
              >
                🛒
                <span class="hide-sm">Cart</span>
                @if (cartItemCount() > 0) {
                  <span class="cart-pill-count">{{ cartItemCount() }}</span>
                }
              </button>
              <button
                type="button"
                class="btn btn-secondary btn-sm mobile-menu-btn"
                [attr.aria-expanded]="mobileMenuOpen()"
                aria-controls="mobile-drawer"
                (click)="mobileMenuOpen.set(!mobileMenuOpen())"
              >
                {{ mobileMenuOpen() ? 'Close' : 'Menu' }}
              </button>
            </div>
          </div>

          @if (mobileMenuOpen()) {
            <nav id="mobile-drawer" class="mobile-drawer" aria-label="Mobile sections">
              <button type="button" class="btn btn-secondary btn-sm" (click)="selectTab('health')">
                My Health
              </button>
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

        <main class="main-col">
          @if (orderPlacedBanner(); as order) {
            <div class="banner-success" style="margin-bottom:1rem;">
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
                <app-genie-chat
                  (openPreviewModal)="openModal($event)"
                  (navigateTab)="selectTab($event)"
                />
              </div>
            }
            @case ('catalog') {
              <app-catalog-page (openCart)="selectTab('cart')" />
            }
            @case ('cart') {
              <app-cart-panel
                (previewReady)="openModal($event)"
                (browseCatalog)="selectTab('catalog')"
                (goToProfile)="selectTab('profile')"
              />
            }
            @case ('orders') {
              <app-orders-page (discover)="selectTab('catalog')" />
            }
            @case ('health') {
              <app-health-page mode="health" (askGenieForPlan)="selectTab('chat')" />
            }
            @case ('planner') {
              <app-health-page mode="planner" (askGenieForPlan)="selectTab('chat')" />
            }
            @case ('profile') {
              <app-profile-page (goToCart)="selectTab('cart')" />
            }
          }
        </main>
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
          [class.active]="activeTab() === 'cart'"
          (click)="selectTab('cart')"
        >
          <span>🛒</span>
          <span>Cart{{ cartItemCount() > 0 ? ' (' + cartItemCount() + ')' : '' }}</span>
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
      </nav>

      @if (modalPreview(); as preview) {
        <app-confirmation-modal
          [preview]="preview"
          (closed)="modalPreview.set(null)"
          (placed)="onOrderPlaced($event)"
        />
      }
    </div>
  `,
  styles: [
    `
      .app-layout {
        min-height: 100vh;
        display: grid;
        grid-template-columns: 248px minmax(0, 1fr);
        background: var(--bg);
      }

      /* Full-height Desktop Sidebar */
      .sidebar-nav {
        position: sticky;
        top: 0;
        height: 100vh;
        display: flex;
        flex-direction: column;
        background: #ffffff;
        border-right: 1px solid var(--border);
        padding: 1.1rem 0.9rem;
        box-shadow: 4px 0 24px rgba(91, 33, 182, 0.04);
        z-index: 40;
      }
      .sidebar-brand {
        padding: 0.25rem 0.35rem 1.15rem;
        border-bottom: 1px solid var(--border);
        margin-bottom: 0.95rem;
      }
      .brand-btn {
        border: none;
        background: transparent;
        display: inline-flex;
        align-items: center;
        gap: 0.65rem;
        cursor: pointer;
        padding: 0;
        text-align: left;
        color: var(--ink);
      }
      .brand-icon {
        width: 38px;
        height: 38px;
        border-radius: 12px;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        background: linear-gradient(135deg, #ede9fe, #dcfce7);
        font-size: 1.15rem;
        flex-shrink: 0;
      }
      .brand-copy strong {
        display: block;
        font-size: 1rem;
        letter-spacing: -0.01em;
      }
      .brand-copy small {
        display: block;
        font-size: 0.72rem;
        color: var(--ink-muted);
      }
      .side-links {
        display: flex;
        flex-direction: column;
        gap: 0.3rem;
        flex: 1;
        overflow-y: auto;
      }
      .side-item {
        width: 100%;
        height: 44px;
        display: flex;
        align-items: center;
        gap: 0.65rem;
        padding: 0 0.85rem;
        border-radius: 12px;
        border: none;
        background: transparent;
        color: var(--ink-muted);
        font-weight: 600;
        font-size: 0.9rem;
        cursor: pointer;
        text-align: left;
        transition: background 0.15s ease, color 0.15s ease;
      }
      .side-item:hover {
        background: var(--surface-soft);
        color: var(--ink);
      }
      .side-item.active {
        background: var(--accent-soft);
        color: var(--accent-dark);
      }
      .nav-ico {
        font-size: 1.05rem;
        width: 1.35rem;
        text-align: center;
        flex-shrink: 0;
      }
      .nav-label {
        flex: 1;
      }
      .nav-count {
        background: var(--accent);
        color: #ffffff;
        font-size: 0.72rem;
        font-weight: 700;
        padding: 0.1rem 0.48rem;
        border-radius: 999px;
      }
      .nav-count-muted {
        background: var(--surface-soft);
        color: var(--accent-dark);
        border: 1px solid var(--border);
      }
      .sidebar-footer {
        padding-top: 0.85rem;
        border-top: 1px solid var(--border);
        display: flex;
        flex-direction: column;
        gap: 0.6rem;
      }
      .companion-pill {
        display: flex;
        align-items: center;
        gap: 0.6rem;
        padding: 0.55rem 0.65rem;
        border-radius: 12px;
        background: var(--surface-soft);
        border: 1px solid var(--border);
      }
      .companion-avatar {
        width: 32px;
        height: 32px;
        border-radius: 10px;
        background: var(--accent-soft);
        color: var(--accent-dark);
        font-weight: 800;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
      }
      .signout-btn {
        width: 100%;
      }

      /* Right Content Shell */
      .content-shell {
        min-width: 0;
        display: flex;
        flex-direction: column;
      }
      .topbar {
        position: sticky;
        top: 0;
        z-index: 35;
        background: rgba(255, 255, 255, 0.92);
        backdrop-filter: blur(12px);
        border-bottom: 1px solid var(--border);
      }
      .topbar-inner {
        max-width: 1280px;
        margin: 0 auto;
        padding: 0.7rem 1.4rem;
        display: flex;
        align-items: center;
        gap: 0.9rem;
      }
      .mobile-brand-cluster {
        display: flex;
        align-items: center;
        gap: 0.65rem;
      }
      .mobile-only {
        display: none;
      }
      .location-pill {
        border: 1px solid var(--border);
        background: var(--surface-soft);
        color: var(--ink);
        padding: 0.42rem 0.8rem;
        border-radius: 999px;
        font-size: 0.82rem;
        font-weight: 600;
        cursor: pointer;
        white-space: nowrap;
      }
      .location-pill:hover {
        border-color: var(--accent);
      }
      .global-search {
        flex: 1;
        min-width: 0;
        max-width: 520px;
      }
      .search-input {
        border-radius: 999px;
        padding: 0.5rem 1rem;
        background: var(--surface-soft);
        border-color: var(--border);
        width: 100%;
      }
      .top-actions {
        display: flex;
        align-items: center;
        gap: 0.55rem;
        margin-left: auto;
      }
      .cart-quick-btn {
        display: inline-flex;
        align-items: center;
        gap: 0.35rem;
        border: 1px solid var(--border);
        background: #ffffff;
        color: var(--ink);
        border-radius: 999px;
        padding: 0.4rem 0.8rem;
        font-size: 0.83rem;
        font-weight: 700;
        cursor: pointer;
        white-space: nowrap;
      }
      .cart-quick-btn.active,
      .cart-quick-btn:hover {
        border-color: var(--accent);
        background: var(--accent-soft);
        color: var(--accent-dark);
      }
      .cart-pill-count {
        background: var(--accent);
        color: #ffffff;
        border-radius: 999px;
        font-size: 0.72rem;
        padding: 0.05rem 0.42rem;
      }
      .mobile-menu-btn,
      .mobile-drawer,
      .mobile-bottom-nav {
        display: none;
      }

      .main-col {
        max-width: 1280px;
        width: 100%;
        margin: 0 auto;
        padding: 1.35rem 1.4rem 2.5rem;
        min-width: 0;
      }
      .chat-with-companion {
        display: flex;
        flex-direction: column;
        gap: 1rem;
      }

      @media (max-width: 960px) {
        .app-layout {
          grid-template-columns: 210px minmax(0, 1fr);
        }
        .topbar-inner,
        .main-col {
          padding-left: 1rem;
          padding-right: 1rem;
        }
      }

      @media (max-width: 768px) {
        .app-layout {
          grid-template-columns: 1fr;
        }
        .sidebar-nav,
        .hide-sm {
          display: none;
        }
        .mobile-only,
        .mobile-menu-btn {
          display: inline-flex;
        }
        .topbar-inner {
          flex-wrap: wrap;
          gap: 0.55rem;
          padding: 0.65rem 0.9rem;
        }
        .global-search {
          order: 3;
          max-width: 100%;
          flex-basis: 100%;
        }
        .mobile-drawer {
          display: flex;
          gap: 0.5rem;
          flex-wrap: wrap;
          padding: 0.65rem 0.9rem;
          border-top: 1px solid var(--border);
          background: #ffffff;
        }
        .main-col {
          padding: 0.95rem 0.9rem 5.5rem;
        }
        .mobile-bottom-nav {
          display: grid;
          grid-template-columns: repeat(5, 1fr);
          position: fixed;
          left: 0;
          right: 0;
          bottom: 0;
          background: rgba(255, 255, 255, 0.97);
          backdrop-filter: blur(12px);
          border-top: 1px solid var(--border);
          padding: 0.42rem 0.25rem;
          z-index: 45;
        }
        .mnav-btn {
          border: none;
          background: transparent;
          display: flex;
          flex-direction: column;
          align-items: center;
          gap: 0.12rem;
          font-size: 0.68rem;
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

  cartItemCount(): number {
    return (this.state.cart()?.items ?? []).reduce((sum, i) => sum + i.quantity, 0);
  }

  async ngOnInit(): Promise<void> {
    await this.state.refreshBootstrap();
  }

  selectTab(tab: ActiveTab): void {
    this.activeTab.set(tab);
    this.mobileMenuOpen.set(false);
    if (tab !== 'orders') {
      this.orderPlacedBanner.set(null);
    }
    if (typeof window !== 'undefined') {
      window.scrollTo({ top: 0, behavior: 'smooth' });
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
