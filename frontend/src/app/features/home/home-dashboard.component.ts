import { CommonModule } from '@angular/common';
import { Component, EventEmitter, OnInit, Output, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { ApiClientService } from '../../core/api/api-client.service';
import { DishOut, RestaurantSummary } from '../../core/models/api.models';
import { BuddyCompanionComponent } from '../../shared/components/buddy-companion.component';
import { resolveCuisineImage, resolveDishImage } from '../../shared/models/food-images';
import { PaiseToRupeesPipe } from '../../shared/pipes/paise-to-rupees.pipe';
import { AppStateService, FoodGoal } from '../../shared/state/app-state.service';
import { ActiveTab } from '../workspace/workspace.component';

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
      <!-- 1. Hero Welcome & Food Goals -->
      <section class="card hero-card">
        <div class="hero-content">
          <div class="hero-text">
            <span class="badge badge-lavender">AI Food &amp; Nutrition Companion</span>
            <h1 class="hero-title">{{ greeting() }}! 👋</h1>
            <p class="muted hero-sub">
              Every recommendation respects your <strong>{{ state.profile()?.diet || 'veg' }}</strong> diet@if (state.profile()?.allergens?.length) { and excludes <strong>{{ state.profile()?.allergens?.join(', ') }}</strong>}.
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
            </div>
          </div>
          <div class="hero-visual">
            <img
              [src]="heroFoodImg"
              alt="Fresh healthy bowl"
              class="hero-photo"
              loading="eager"
            />
          </div>
        </div>
      </section>

      <!-- 2. Consistent 4-Card KPI Grid -->
      <section class="kpi-grid" aria-label="Your Daily Progress">
        <div class="card kpi-card">
          <div class="kpi-top">
            <span class="kpi-title">Daily Calories</span>
            <span class="kpi-ico" aria-hidden="true">🔥</span>
          </div>
          <div class="kpi-val">{{ state.dailyNutritionTotals().calories }} <small>kcal</small></div>
          <div class="bar-track"><div class="bar-fill bar-mint" [style.width.%]="pct(state.dailyNutritionTotals().calories, state.dailyCalorieTarget())"></div></div>
          <span class="muted kpi-sub">Goal: {{ state.dailyCalorieTarget() }} kcal</span>
        </div>

        <div class="card kpi-card">
          <div class="kpi-top">
            <span class="kpi-title">Protein Intake</span>
            <span class="kpi-ico" aria-hidden="true">💪</span>
          </div>
          <div class="kpi-val">{{ state.dailyNutritionTotals().proteinG }} <small>g</small></div>
          <div class="bar-track"><div class="bar-fill bar-lavender" [style.width.%]="pct(state.dailyNutritionTotals().proteinG, 120)"></div></div>
          <span class="muted kpi-sub">Target: 120 g</span>
        </div>

        <div class="card kpi-card">
          <div class="kpi-top">
            <span class="kpi-title">Meals Logged</span>
            <span class="kpi-ico" aria-hidden="true">🍽️</span>
          </div>
          <div class="kpi-val">{{ todaysMealCount() }} <small>today</small></div>
          <button type="button" class="kpi-link" (click)="navigate.emit('health')">
            {{ todaysMealCount() > 0 ? 'Add another meal →' : 'Log first meal →' }}
          </button>
          <span class="muted kpi-sub">Personal tracker</span>
        </div>

        <div class="card kpi-card">
          <div class="kpi-top">
            <span class="kpi-title">Weekly Progress</span>
            <span class="kpi-ico" aria-hidden="true">📈</span>
          </div>
          <div class="kpi-val">{{ weeklyTotalCalories() }} <small>kcal</small></div>
          <div class="bar-track"><div class="bar-fill bar-lavender" [style.width.%]="pct(weeklyTotalCalories(), state.dailyCalorieTarget() * 7)"></div></div>
          <span class="muted kpi-sub">Last 7 days logged</span>
        </div>
      </section>

      <!-- 3. Quick Actions + Weekly Chart + Activity -->
      <div class="dash-grid-2">
        <section class="card">
          <div class="card-head">
            <h2 class="card-title">This Week at a Glance</h2>
            <button type="button" class="link-btn" (click)="navigate.emit('health')">My Health →</button>
          </div>
          @if (weeklyTotalCalories() === 0) {
            <div class="empty-box">
              <strong>No meals logged yet this week.</strong>
              <p class="muted" style="margin:0.2rem 0 0.6rem;font-size:0.82rem;">
                Log your meals in My Health to build your real 7-day nutrition chart.
              </p>
              <button type="button" class="btn btn-secondary btn-sm" (click)="navigate.emit('health')">
                Log a Meal
              </button>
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

        <section class="card activity-card">
          <div class="card-head">
            <h2 class="card-title">Live Cart &amp; Orders</h2>
            <button type="button" class="link-btn" (click)="navigate.emit('cart')">Open Cart →</button>
          </div>
          <div class="activity-grid">
            <button type="button" class="activity-box" (click)="navigate.emit('cart')">
              <span class="muted" style="font-size:0.76rem;">My Cart</span>
              @if (state.cart()?.items?.length) {
                <strong>{{ cartCount() }} item(s) · {{ state.cart()!.total_paise | paiseToRupees }}</strong>
                <span class="muted" style="font-size:0.78rem;">{{ state.cart()!.restaurant?.name || 'Active cart' }}</span>
              } @else {
                <strong>Empty</strong>
                <span class="muted" style="font-size:0.78rem;">Browse Discover to add dishes</span>
              }
            </button>
            <button type="button" class="activity-box" (click)="navigate.emit('orders')">
              <span class="muted" style="font-size:0.76rem;">Latest Order</span>
              @if (latestOrder(); as ord) {
                <strong>{{ ord.restaurant_name }}</strong>
                <span class="muted" style="font-size:0.78rem;">{{ ord.status }} · {{ ord.total_paise | paiseToRupees }}</span>
              } @else {
                <strong>No orders yet</strong>
                <span class="muted" style="font-size:0.78rem;">View live tracking here</span>
              }
            </button>
          </div>
          <app-buddy-companion />
        </section>
      </div>

      <!-- 4. Recommended Restaurants with Real Cuisine Photography -->
      <section class="card">
        <div class="card-head" style="margin-bottom:0.85rem;">
          <div>
            <h2 class="card-title">
              Recommended in {{ state.profile()?.default_city || 'Your City' }}
            </h2>
            <p class="muted" style="margin:0.15rem 0 0;font-size:0.82rem;">
              Live open restaurants matching your dietary profile.
            </p>
          </div>
          <button type="button" class="btn btn-secondary btn-sm" (click)="navigate.emit('catalog')">
            Explore All →
          </button>
        </div>

        @if (loadingRestaurants()) {
          <p class="muted">Loading restaurants...</p>
        } @else if (!recommended().length) {
          <div class="empty-box">
            <p class="muted" style="margin:0;">No open restaurants found right now. Try Discover to adjust filters.</p>
          </div>
        } @else {
          <div class="rec-grid">
            @for (r of recommended(); track r.id) {
              <button type="button" class="rec-card" (click)="openInDiscover(r)">
                <div class="rec-img-wrap">
                  <img
                    class="rec-img"
                    [src]="cuisineImg(r)"
                    [alt]="r.cuisine + ' food at ' + r.name"
                    loading="lazy"
                  />
                  <span class="rating-chip">★ {{ r.rating }}</span>
                </div>
                <div class="rec-body">
                  <strong class="rec-name">{{ r.name }}</strong>
                  <div class="muted" style="font-size:0.8rem;">
                    {{ r.cuisine }} · {{ priceTier(r.price_band) }}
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

      <!-- 5. Featured Real Dishes -->
      @if (featuredDishes().length) {
        <section class="card">
          <div class="card-head" style="margin-bottom:0.85rem;">
            <div>
              <h2 class="card-title">Featured Dishes for You</h2>
              <p class="muted" style="margin:0.15rem 0 0;font-size:0.82rem;">
                Profile-safe dishes from open restaurants near you.
              </p>
            </div>
            <button type="button" class="btn btn-secondary btn-sm" (click)="navigate.emit('planner')">
              Meal Planner →
            </button>
          </div>
          <div class="dish-grid">
            @for (item of featuredDishes(); track item.dish.id) {
              <div class="feat-dish">
                <img
                  class="feat-img"
                  [src]="dishImg(item.dish.name, item.restaurant.cuisine)"
                  [alt]="item.dish.name"
                  loading="lazy"
                />
                <div class="feat-body">
                  <strong>{{ item.dish.name }}</strong>
                  <span class="muted" style="font-size:0.78rem;">{{ item.restaurant.name }}</span>
                  <div class="feat-foot">
                    <strong>{{ item.dish.price_paise | paiseToRupees }}</strong>
                    <button
                      type="button"
                      class="btn btn-primary btn-sm"
                      [disabled]="addingDishId() === item.dish.id"
                      (click)="addFeaturedDish(item.dish)"
                    >
                      {{ addingDishId() === item.dish.id ? 'Adding...' : 'Add' }}
                    </button>
                  </div>
                </div>
              </div>
            }
          </div>
        </section>
      }
    </div>
  `,
  styles: [
    `
      .dash-stack { display: flex; flex-direction: column; gap: 1.15rem; }
      .hero-card { background: linear-gradient(125deg, #ffffff 0%, #f3edff 65%, #ecfdf5 100%); }
      .hero-content { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(200px, 0.8fr); gap: 1.25rem; align-items: center; }
      .hero-title { margin: 0.45rem 0 0; font-size: 1.65rem; line-height: 1.2; letter-spacing: -0.02em; }
      .hero-sub { margin: 0.3rem 0 0.85rem; font-size: 0.92rem; }
      .hero-photo { width: 100%; height: 180px; object-fit: cover; border-radius: 16px; border: 1px solid var(--border); }
      .goal-chips { display: flex; flex-wrap: wrap; gap: 0.45rem; margin-bottom: 0.9rem; }
      .goal-chip { border: 1px solid var(--border); background: #fff; color: var(--ink); padding: 0.36rem 0.78rem; border-radius: 999px; font-size: 0.82rem; font-weight: 600; cursor: pointer; }
      .goal-chip.active { background: var(--accent-soft); border-color: var(--accent); color: var(--accent-dark); }
      .hero-actions { display: flex; gap: 0.55rem; flex-wrap: wrap; }

      .kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0.95rem; }
      .kpi-card { display: flex; flex-direction: column; gap: 0.45rem; padding: 1rem; }
      .kpi-top { display: flex; justify-content: space-between; align-items: center; }
      .kpi-title { font-size: 0.82rem; font-weight: 600; color: var(--ink-muted); }
      .kpi-ico { font-size: 1.1rem; }
      .kpi-val { font-size: 1.45rem; font-weight: 800; color: var(--ink); letter-spacing: -0.02em; }
      .kpi-val small { font-size: 0.78rem; font-weight: 600; color: var(--ink-muted); }
      .kpi-sub { font-size: 0.74rem; margin-top: auto; }
      .kpi-link { border: none; background: transparent; padding: 0; text-align: left; color: var(--accent-dark); font-size: 0.8rem; font-weight: 700; cursor: pointer; }

      .bar-track { height: 7px; background: var(--accent-soft); border-radius: 999px; overflow: hidden; }
      .bar-fill { height: 100%; border-radius: 999px; }
      .bar-lavender { background: linear-gradient(90deg, var(--accent), #a78bfa); }
      .bar-mint { background: linear-gradient(90deg, var(--mint), #34d399); }

      .dash-grid-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 1rem; align-items: stretch; }
      .card-head { display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; flex-wrap: wrap; }
      .card-title { margin: 0; font-size: 1.05rem; }
      .link-btn { border: none; background: transparent; color: var(--accent-dark); font-weight: 700; font-size: 0.82rem; cursor: pointer; padding: 0; }
      .empty-box { margin-top: 0.75rem; padding: 1rem; border-radius: 12px; background: var(--surface-soft); border: 1px dashed var(--border); }

      .week-bars { display: grid; grid-template-columns: repeat(7, 1fr); gap: 0.45rem; align-items: end; height: 155px; margin-top: 0.75rem; }
      .week-col { display: flex; flex-direction: column; align-items: center; gap: 0.2rem; height: 100%; }
      .week-val { font-size: 0.65rem; color: var(--ink-muted); min-height: 0.85rem; }
      .week-track { width: 100%; max-width: 26px; flex: 1; background: var(--surface-soft); border-radius: 999px; display: flex; align-items: flex-end; overflow: hidden; }
      .week-fill { width: 100%; border-radius: 999px; background: linear-gradient(180deg, #c4b5fd, var(--accent)); }
      .week-fill.mint { background: linear-gradient(180deg, #6ee7b7, var(--mint)); }
      .today-lbl { color: var(--accent-dark); font-weight: 700; }

      .activity-card { display: flex; flex-direction: column; gap: 0.8rem; }
      .activity-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0.65rem; }
      .activity-box { text-align: left; background: var(--surface-soft); border: 1px solid var(--border); border-radius: 12px; padding: 0.7rem 0.8rem; display: flex; flex-direction: column; gap: 0.15rem; cursor: pointer; }
      .activity-box:hover { border-color: var(--accent); }

      .rec-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 0.9rem; }
      .rec-card { text-align: left; padding: 0; border-radius: 16px; border: 1px solid var(--border); background: #fff; overflow: hidden; cursor: pointer; transition: transform 0.15s ease, box-shadow 0.15s ease; }
      .rec-card:hover { transform: translateY(-2px); box-shadow: 0 12px 24px rgba(109, 40, 217, 0.1); border-color: var(--accent); }
      .rec-img-wrap { position: relative; height: 132px; overflow: hidden; }
      .rec-img { width: 100%; height: 100%; object-fit: cover; display: block; }
      .rating-chip { position: absolute; top: 0.55rem; right: 0.55rem; background: rgba(255, 255, 255, 0.94); color: #166534; font-weight: 700; font-size: 0.74rem; padding: 0.18rem 0.5rem; border-radius: 999px; }
      .rec-body { padding: 0.75rem; display: flex; flex-direction: column; gap: 0.2rem; }
      .rec-name { font-size: 0.94rem; color: var(--ink); }
      .rec-cta { font-size: 0.78rem; font-weight: 700; color: var(--accent-dark); margin-top: 0.2rem; }

      .dish-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 0.85rem; }
      .feat-dish { border: 1px solid var(--border); border-radius: 14px; overflow: hidden; background: #fff; display: flex; flex-direction: column; }
      .feat-img { width: 100%; height: 120px; object-fit: cover; display: block; }
      .feat-body { padding: 0.7rem; display: flex; flex-direction: column; gap: 0.2rem; flex: 1; }
      .feat-foot { display: flex; justify-content: space-between; align-items: center; margin-top: auto; padding-top: 0.45rem; }

      @media (max-width: 1024px) {
        .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
        .dash-grid-2 { grid-template-columns: 1fr; }
      }
      @media (max-width: 680px) {
        .hero-content { grid-template-columns: 1fr; }
        .hero-photo { height: 150px; }
      }
      @media (max-width: 480px) {
        .kpi-grid, .activity-grid { grid-template-columns: 1fr; }
      }
    `,
  ],
})
export class HomeDashboardComponent implements OnInit {
  private readonly api = inject(ApiClientService);
  readonly state = inject(AppStateService);

  @Output() navigate = new EventEmitter<ActiveTab>();

  readonly goals = GOALS;
  readonly heroFoodImg = '/assets/food/healthy.jpg';
  readonly recommended = signal<RestaurantSummary[]>([]);
  readonly featuredDishes = signal<Array<{ dish: DishOut; restaurant: RestaurantSummary }>>([]);
  readonly loadingRestaurants = signal(false);
  readonly addingDishId = signal<string | null>(null);

  readonly todaysMealCount = computed(() => {
    const today = new Date().toISOString().slice(0, 10);
    return this.state.mealLogs().filter((m) => m.loggedAt.slice(0, 10) === today).length;
  });

  readonly latestOrder = computed(() => this.state.orders()[0] ?? null);

  readonly cartCount = computed(() =>
    (this.state.cart()?.items ?? []).reduce((s, i) => s + i.quantity, 0),
  );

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

  cuisineImg(r: RestaurantSummary): string {
    return resolveCuisineImage(r.cuisine, r.name);
  }

  dishImg(name: string, cuisine?: string): string {
    return resolveDishImage(name, cuisine);
  }

  openInDiscover(r: RestaurantSummary): void {
    this.state.globalSearchQuery.set(r.name);
    this.navigate.emit('catalog');
  }

  async addFeaturedDish(dish: DishOut): Promise<void> {
    this.addingDishId.set(dish.id);
    try {
      await firstValueFrom(this.api.addToCart(dish.id, 1));
      await this.state.refreshCart();
    } finally {
      this.addingDishId.set(null);
    }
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

      // Load a few real featured dishes from the top open restaurants
      const feats: Array<{ dish: DishOut; restaurant: RestaurantSummary }> = [];
      for (const rest of res.items.slice(0, 2)) {
        try {
          const menu = await firstValueFrom(this.api.getMenu(rest.id));
          for (const d of menu.dishes.slice(0, 2)) {
            feats.push({ dish: d, restaurant: menu.restaurant });
          }
        } catch {
          // Ignore individual menu fetch errors on home preview
        }
      }
      this.featuredDishes.set(feats.slice(0, 4));
    } catch {
      this.recommended.set([]);
    } finally {
      this.loadingRestaurants.set(false);
    }
  }
}
