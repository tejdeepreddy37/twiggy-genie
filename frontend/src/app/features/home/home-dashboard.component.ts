import { CommonModule } from '@angular/common';
import { Component, EventEmitter, OnInit, Output, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { ApiClientService } from '../../core/api/api-client.service';
import { RestaurantSummary } from '../../core/models/api.models';
import { BuddyCompanionComponent } from '../../shared/components/buddy-companion.component';
import { PaiseToRupeesPipe } from '../../shared/pipes/paise-to-rupees.pipe';
import { AppStateService, FoodGoal } from '../../shared/state/app-state.service';

const GOALS: readonly FoodGoal[] = [
  'Eat Healthy',
  'High Protein',
  'More Energy',
  'Stay in Budget',
];

@Component({
  selector: 'app-home-dashboard',
  standalone: true,
  imports: [CommonModule, BuddyCompanionComponent, PaiseToRupeesPipe],
  template: `
    <div class="dash-stack">
      <!-- Hero Welcome -->
      <section class="card hero-card">
        <div class="hero-copy">
          <span class="badge badge-lavender">AI Food &amp; Nutrition Companion</span>
          <h1 class="hero-title">{{ greeting() }}! 👋</h1>
          <p class="muted" style="margin:0.35rem 0 0.9rem;font-size:0.95rem;max-width:60ch;">
            Choose your focus for today. Every restaurant and dish recommendation respects your
            <strong>{{ state.profile()?.diet || 'veg' }}</strong> diet@if (state.profile()?.allergens?.length) { and excludes <strong>{{ state.profile()?.allergens?.join(', ') }}</strong>}.
          </p>
          <div class="goal-chips" role="group" aria-label="Today's food goal">
            @for (goal of goals; track goal) {
              <button
                type="button"
                class="goal-chip"
                [class.active]="state.foodGoal() === goal"
                (click)="state.setFoodGoal(goal)"
              >
                {{ goal }}
              </button>
            }
          </div>
          <div class="hero-actions">
            <button type="button" class="btn btn-primary" (click)="navigate.emit('chat')">
              Ask Genie AI
            </button>
            <button type="button" class="btn btn-secondary" (click)="navigate.emit('catalog')">
              Discover Restaurants
            </button>
            <button type="button" class="btn btn-secondary" (click)="navigate.emit('planner')">
              Open Meal Planner
            </button>
            <button type="button" class="btn btn-secondary" (click)="navigate.emit('health')">
              Log a Meal
            </button>
          </div>
        </div>
      </section>

      <!-- Middle Row: Daily Progress + Week at a Glance + AI Meal Plan -->
      <div class="dash-grid-3">
        <section class="card metric-card">
          <div class="card-head">
            <h2 class="card-title">Your Daily Progress</h2>
            <button type="button" class="link-btn" (click)="navigate.emit('health')">
              {{ todaysMealCount() > 0 ? 'Log Meal →' : 'Start Logging →' }}
            </button>
          </div>

          @if (todaysMealCount() === 0) {
            <div class="empty-metric">
              <div class="empty-ring">
                <strong>0</strong>
                <span>of {{ state.dailyCalorieTarget() }} kcal</span>
              </div>
              <div style="flex:1;min-width:0;">
                <strong style="font-size:0.9rem;display:block;">No meals logged today</strong>
                <p class="muted" style="margin:0.2rem 0 0.55rem;font-size:0.8rem;">
                  Log your own meals in My Health to track daily calories and macros.
                </p>
                <button type="button" class="btn btn-secondary btn-sm" (click)="navigate.emit('health')">
                  Log First Meal
                </button>
              </div>
            </div>
          } @else {
            <div class="donut-row">
              <svg class="donut-svg" viewBox="0 0 100 100" width="96" height="96" aria-hidden="true">
                <circle cx="50" cy="50" r="40" fill="none" stroke="#ede9fe" stroke-width="10" />
                <circle
                  cx="50"
                  cy="50"
                  r="40"
                  fill="none"
                  stroke="#10b981"
                  stroke-width="10"
                  stroke-linecap="round"
                  [attr.stroke-dasharray]="donutCircumference"
                  [attr.stroke-dashoffset]="donutOffset()"
                  transform="rotate(-90 50 50)"
                />
                <text x="50" y="48" text-anchor="middle" font-size="14" font-weight="700" fill="#1e1b2e">
                  {{ state.dailyNutritionTotals().calories }}
                </text>
                <text x="50" y="62" text-anchor="middle" font-size="9" fill="#645e78">
                  of {{ state.dailyCalorieTarget() }} kcal
                </text>
              </svg>
              <div class="macro-bars">
                <div class="macro-item">
                  <div class="macro-label">
                    <span>Protein</span>
                    <strong>{{ state.dailyNutritionTotals().proteinG }}g / 120g</strong>
                  </div>
                  <div class="bar-track">
                    <div
                      class="bar-fill bar-lavender"
                      [style.width.%]="pct(state.dailyNutritionTotals().proteinG, 120)"
                    ></div>
                  </div>
                </div>
                <div class="macro-item">
                  <div class="macro-label">
                    <span>Carbs</span>
                    <strong>{{ state.dailyNutritionTotals().carbsG }}g / 275g</strong>
                  </div>
                  <div class="bar-track">
                    <div
                      class="bar-fill bar-mint"
                      [style.width.%]="pct(state.dailyNutritionTotals().carbsG, 275)"
                    ></div>
                  </div>
                </div>
                <div class="macro-item">
                  <div class="macro-label">
                    <span>Fat</span>
                    <strong>{{ state.dailyNutritionTotals().fatG }}g / 70g</strong>
                  </div>
                  <div class="bar-track">
                    <div
                      class="bar-fill bar-lavender"
                      [style.width.%]="pct(state.dailyNutritionTotals().fatG, 70)"
                    ></div>
                  </div>
                </div>
              </div>
            </div>
          }
        </section>

        <section class="card metric-card">
          <div class="card-head">
            <h2 class="card-title">This Week at a Glance</h2>
            <span class="muted" style="font-size:0.78rem;">
              {{ weeklyTotalCalories() > 0 ? (weeklyTotalCalories() + ' kcal logged') : '7-day log' }}
            </span>
          </div>
          @if (weeklyTotalCalories() === 0) {
            <div class="empty-week">
              <p class="muted" style="margin:0;font-size:0.83rem;">
                No logged meals in the past 7 days. Bars update automatically as you log meals.
              </p>
            </div>
          } @else {
            <div class="week-bars" aria-label="Weekly logged calories">
              @for (bar of weeklyBars(); track bar.label) {
                <div class="week-col">
                  <span class="week-val">{{ bar.calories > 0 ? bar.calories : '' }}</span>
                  <div class="week-track">
                    <div
                      class="week-fill"
                      [class.mint]="bar.isToday"
                      [style.height.%]="bar.heightPct"
                      [title]="bar.label + ': ' + bar.calories + ' kcal'"
                    ></div>
                  </div>
                  <span class="muted" style="font-size:0.72rem;" [class.today-lbl]="bar.isToday">
                    {{ bar.label }}
                  </span>
                </div>
              }
            </div>
          }
        </section>

        <section class="card metric-card">
          <div class="card-head">
            <h2 class="card-title">AI Meal Plan for You</h2>
            <span class="badge badge-lavender">{{ state.foodGoal() }}</span>
          </div>
          <p class="muted" style="margin:0;font-size:0.82rem;">
            Explore real restaurant dishes matched to your <strong>{{ state.profile()?.diet || 'veg' }}</strong>
            profile and budget.
          </p>
          <ul class="plan-list">
            <li><span>Goal Focus</span><strong>{{ state.foodGoal() }}</strong></li>
            <li>
              <span>Budget Cap</span>
              <strong>
                {{ state.profile()?.default_budget_paise ? (state.profile()!.default_budget_paise! | paiseToRupees) : 'Flexible' }}
              </strong>
            </li>
            <li><span>City</span><strong>{{ state.profile()?.default_city || 'Not set' }}</strong></li>
          </ul>
          <button
            type="button"
            class="btn btn-primary btn-sm"
            style="width:100%;margin-top:auto;"
            (click)="navigate.emit('planner')"
          >
            Open Meal Planner →
          </button>
        </section>
      </div>

      <!-- Companion & Live Order/Cart Activity Row -->
      <div class="dash-grid-2">
        <div>
          <app-buddy-companion />
        </div>
        <section class="card activity-card">
          <div class="card-head">
            <h2 class="card-title">Live Order &amp; Cart Activity</h2>
            <button type="button" class="link-btn" (click)="navigate.emit('orders')">
              View Orders ({{ state.orders().length }}) →
            </button>
          </div>
          <div class="activity-grid">
            <div class="activity-box">
              <span class="muted" style="font-size:0.76rem;">Active Cart</span>
              @if (state.cart()?.items?.length) {
                <strong>{{ state.cart()!.items.length }} item(s) · {{ state.cart()!.total_paise | paiseToRupees }}</strong>
                <span class="muted" style="font-size:0.78rem;">{{ state.cart()!.restaurant?.name || 'Active restaurant' }}</span>
              } @else {
                <strong>Cart is empty</strong>
                <span class="muted" style="font-size:0.78rem;">Add dishes from Discover or Genie AI</span>
              }
            </div>
            <div class="activity-box">
              <span class="muted" style="font-size:0.76rem;">Latest Order</span>
              @if (latestOrder(); as ord) {
                <strong>{{ ord.restaurant_name }}</strong>
                <span class="muted" style="font-size:0.78rem;">
                  {{ ord.status }} · {{ ord.total_paise | paiseToRupees }}
                </span>
              } @else {
                <strong>No orders placed yet</strong>
                <span class="muted" style="font-size:0.78rem;">Orders appear here with live status steps</span>
              }
            </div>
          </div>
          <div class="shortcut-row">
            <button type="button" class="btn btn-secondary btn-sm" (click)="navigate.emit('catalog')">
              Browse Menus
            </button>
            <button type="button" class="btn btn-secondary btn-sm" (click)="navigate.emit('profile')">
              Safety &amp; Address
            </button>
          </div>
        </section>
      </div>

      <!-- Recommended Restaurants (Live Backend Data) -->
      <section class="card">
        <div class="card-head" style="margin-bottom:0.85rem;">
          <div>
            <h2 class="card-title">
              Recommended in {{ state.profile()?.default_city || 'Your City' }}
            </h2>
            <p class="muted" style="margin:0.15rem 0 0;font-size:0.82rem;">
              Live open restaurants from the catalog matching your dietary profile.
            </p>
          </div>
          <button type="button" class="btn btn-secondary btn-sm" (click)="navigate.emit('catalog')">
            Explore All →
          </button>
        </div>
        @if (loadingRestaurants()) {
          <p class="muted">Loading open restaurants...</p>
        } @else if (!recommended().length) {
          <div class="empty-recs">
            <p class="muted" style="margin:0;">
              No open restaurants found right now for {{ state.profile()?.default_city || 'your area' }}.
            </p>
            <button type="button" class="btn btn-secondary btn-sm" (click)="navigate.emit('catalog')">
              Open Discover Filters
            </button>
          </div>
        } @else {
          <div class="rec-grid">
            @for (r of recommended(); track r.id) {
              <button type="button" class="rec-card" (click)="openInDiscover(r)">
                <div class="rec-banner">
                  <span class="cuisine-pill">{{ r.cuisine }}</span>
                  <span class="badge badge-veg">★ {{ r.rating }}</span>
                </div>
                <div class="rec-body">
                  <strong class="rec-name">{{ r.name }}</strong>
                  <div class="muted" style="font-size:0.8rem;">
                    {{ r.city }} · {{ priceTier(r.price_band) }}
                    @if (r.min_eta_minutes) {
                      · ~{{ r.min_eta_minutes }} min
                    }
                  </div>
                  <div class="rec-cta">View Menu →</div>
                </div>
              </button>
            }
          </div>
        }
      </section>
    </div>
  `,
  styles: [
    `
      .dash-stack {
        display: flex;
        flex-direction: column;
        gap: 1rem;
      }
      .hero-card {
        background: linear-gradient(125deg, #ffffff 0%, #f3edff 65%, #ecfdf5 100%);
      }
      .hero-title {
        margin: 0.45rem 0 0;
        font-size: 1.55rem;
        line-height: 1.2;
      }
      .goal-chips {
        display: flex;
        flex-wrap: wrap;
        gap: 0.45rem;
        margin-bottom: 0.9rem;
      }
      .goal-chip {
        border: 1px solid var(--border);
        background: #ffffff;
        color: var(--ink);
        padding: 0.38rem 0.8rem;
        border-radius: 999px;
        font-size: 0.82rem;
        font-weight: 600;
        cursor: pointer;
      }
      .goal-chip.active {
        background: var(--accent-soft);
        border-color: var(--accent);
        color: var(--accent-dark);
      }
      .hero-actions {
        display: flex;
        gap: 0.55rem;
        flex-wrap: wrap;
      }
      .dash-grid-3 {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
        gap: 1rem;
      }
      .dash-grid-2 {
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 1rem;
        align-items: stretch;
      }
      .metric-card,
      .activity-card {
        display: flex;
        flex-direction: column;
        gap: 0.75rem;
      }
      .card-head {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 0.5rem;
        flex-wrap: wrap;
      }
      .card-title {
        margin: 0;
        font-size: 1rem;
      }
      .link-btn {
        border: none;
        background: transparent;
        color: var(--accent-dark);
        font-weight: 600;
        font-size: 0.82rem;
        cursor: pointer;
        padding: 0;
      }
      .empty-metric {
        display: flex;
        align-items: center;
        gap: 0.85rem;
        margin: auto 0;
      }
      .empty-ring {
        width: 84px;
        height: 84px;
        border-radius: 50%;
        border: 7px solid var(--accent-soft);
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
        text-align: center;
      }
      .empty-ring strong {
        font-size: 1.05rem;
        line-height: 1;
      }
      .empty-ring span {
        font-size: 0.62rem;
        color: var(--ink-muted);
      }
      .donut-row {
        display: flex;
        align-items: center;
        gap: 0.85rem;
      }
      .donut-svg {
        flex-shrink: 0;
      }
      .macro-bars {
        flex: 1;
        display: flex;
        flex-direction: column;
        gap: 0.45rem;
      }
      .macro-label {
        display: flex;
        justify-content: space-between;
        font-size: 0.76rem;
        margin-bottom: 0.15rem;
      }
      .bar-track {
        height: 7px;
        background: var(--accent-soft);
        border-radius: 999px;
        overflow: hidden;
      }
      .bar-fill {
        height: 100%;
        border-radius: 999px;
      }
      .bar-lavender {
        background: linear-gradient(90deg, var(--accent), #a78bfa);
      }
      .bar-mint {
        background: linear-gradient(90deg, var(--mint), #34d399);
      }
      .empty-week {
        margin: auto 0;
        padding: 0.85rem;
        border-radius: 12px;
        background: var(--surface-soft);
        border: 1px dashed var(--border);
      }
      .week-bars {
        display: grid;
        grid-template-columns: repeat(7, 1fr);
        gap: 0.4rem;
        align-items: end;
        height: 120px;
        margin-top: auto;
      }
      .week-col {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 0.2rem;
        height: 100%;
      }
      .week-val {
        font-size: 0.65rem;
        color: var(--ink-muted);
        min-height: 0.85rem;
      }
      .week-track {
        width: 100%;
        max-width: 24px;
        flex: 1;
        background: var(--surface-soft);
        border-radius: 999px;
        display: flex;
        align-items: flex-end;
        overflow: hidden;
      }
      .week-fill {
        width: 100%;
        border-radius: 999px;
        background: linear-gradient(180deg, #c4b5fd, var(--accent));
      }
      .week-fill.mint {
        background: linear-gradient(180deg, #6ee7b7, var(--mint));
      }
      .today-lbl {
        color: var(--accent-dark);
        font-weight: 700;
      }
      .plan-list {
        list-style: none;
        padding: 0;
        margin: 0;
        display: flex;
        flex-direction: column;
        gap: 0.4rem;
      }
      .plan-list li {
        display: flex;
        justify-content: space-between;
        gap: 0.5rem;
        font-size: 0.82rem;
        padding: 0.35rem 0.55rem;
        border-radius: 10px;
        background: var(--surface-soft);
      }
      .activity-grid {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 0.65rem;
      }
      .activity-box {
        background: var(--surface-soft);
        border: 1px solid var(--border);
        border-radius: 12px;
        padding: 0.7rem 0.8rem;
        display: flex;
        flex-direction: column;
        gap: 0.2rem;
      }
      .shortcut-row {
        display: flex;
        gap: 0.5rem;
        flex-wrap: wrap;
        margin-top: auto;
      }
      .empty-recs {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 0.75rem;
        flex-wrap: wrap;
      }
      .rec-grid {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
        gap: 0.75rem;
      }
      .rec-card {
        text-align: left;
        padding: 0;
        border-radius: 16px;
        border: 1px solid var(--border);
        background: #ffffff;
        overflow: hidden;
        cursor: pointer;
        transition: border-color 0.15s ease, box-shadow 0.15s ease;
      }
      .rec-card:hover {
        border-color: var(--accent);
        box-shadow: 0 10px 22px rgba(109, 40, 217, 0.08);
      }
      .rec-banner {
        display: flex;
        justify-content: space-between;
        align-items: center;
        padding: 0.65rem 0.75rem;
        background: linear-gradient(120deg, var(--accent-soft) 0%, #ecfdf5 100%);
      }
      .cuisine-pill {
        font-size: 0.74rem;
        font-weight: 700;
        color: var(--accent-dark);
      }
      .rec-body {
        padding: 0.75rem;
        display: flex;
        flex-direction: column;
        gap: 0.25rem;
      }
      .rec-name {
        font-size: 0.94rem;
        color: var(--ink);
      }
      .rec-cta {
        font-size: 0.78rem;
        font-weight: 700;
        color: var(--accent-dark);
        margin-top: 0.25rem;
      }
      @media (max-width: 1120px) {
        .dash-grid-3 {
          grid-template-columns: 1fr;
        }
        .dash-grid-2 {
          grid-template-columns: 1fr;
        }
      }
      @media (max-width: 560px) {
        .activity-grid {
          grid-template-columns: 1fr;
        }
      }
    `,
  ],
})
export class HomeDashboardComponent implements OnInit {
  private readonly api = inject(ApiClientService);
  readonly state = inject(AppStateService);

  @Output() navigate = new EventEmitter<'chat' | 'catalog' | 'orders' | 'health' | 'planner' | 'profile'>();

  readonly goals = GOALS;
  readonly recommended = signal<RestaurantSummary[]>([]);
  readonly loadingRestaurants = signal(false);
  readonly donutCircumference = 2 * Math.PI * 40;

  readonly todaysMealCount = computed(() => {
    const today = new Date().toISOString().slice(0, 10);
    return this.state.mealLogs().filter((m) => m.loggedAt.slice(0, 10) === today).length;
  });

  readonly latestOrder = computed(() => this.state.orders()[0] ?? null);

  readonly donutOffset = computed(() => {
    const target = Math.max(1, this.state.dailyCalorieTarget());
    const ratio = Math.min(1, this.state.dailyNutritionTotals().calories / target);
    return this.donutCircumference * (1 - ratio);
  });

  readonly weeklyBars = computed(() => {
    const labels = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
    const logs = this.state.mealLogs();
    const target = Math.max(1, this.state.dailyCalorieTarget());
    const todayStr = new Date().toISOString().slice(0, 10);
    const out: Array<{ label: string; calories: number; heightPct: number; isToday: boolean }> = [];
    for (let i = 6; i >= 0; i -= 1) {
      const d = new Date();
      d.setDate(d.getDate() - i);
      const iso = d.toISOString().slice(0, 10);
      const cals = logs
        .filter((m) => m.loggedAt.slice(0, 10) === iso)
        .reduce((s, m) => s + m.calories, 0);
      out.push({
        label: labels[d.getDay()],
        calories: cals,
        heightPct: cals > 0 ? Math.max(12, Math.min(100, Math.round((cals / target) * 100))) : 4,
        isToday: iso === todayStr,
      });
    }
    return out;
  });

  readonly weeklyTotalCalories = computed(() =>
    this.weeklyBars().reduce((sum, b) => sum + b.calories, 0),
  );

  greeting(): string {
    const hr = new Date().getHours();
    if (hr < 12) return 'Good Morning';
    if (hr < 17) return 'Good Afternoon';
    return 'Good Evening';
  }

  pct(val: number, max: number): number {
    return Math.min(100, Math.round((val / Math.max(1, max)) * 100));
  }

  priceTier(band: number): string {
    return '₹'.repeat(Math.max(1, Math.min(4, band || 1)));
  }

  openInDiscover(r: RestaurantSummary): void {
    this.state.globalSearchQuery.set(r.name);
    this.navigate.emit('catalog');
  }

  async ngOnInit(): Promise<void> {
    this.loadingRestaurants.set(true);
    try {
      const prof = this.state.profile();
      const res = await firstValueFrom(
        this.api.searchRestaurants({
          city: prof?.default_city || undefined,
          is_open: true,
          delivery_lat: prof?.default_lat ?? undefined,
          delivery_lng: prof?.default_lng ?? undefined,
          limit: 6,
        }),
      );
      this.recommended.set(res.items);
    } catch {
      this.recommended.set([]);
    } finally {
      this.loadingRestaurants.set(false);
    }
  }
}
