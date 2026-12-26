import { CommonModule } from '@angular/common';
import { Component, EventEmitter, OnInit, Output, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { ApiClientService } from '../../core/api/api-client.service';
import { RestaurantSummary } from '../../core/models/api.models';
import { BuddyCompanionComponent } from '../../shared/components/buddy-companion.component';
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
  imports: [CommonModule, BuddyCompanionComponent],
  template: `
    <div class="dash-stack">
      <!-- Hero Welcome -->
      <section class="card hero-card">
        <div class="hero-copy">
          <span class="badge badge-lavender">AI Food &amp; Nutrition Companion</span>
          <h1 class="hero-title">{{ greeting() }}! 👋</h1>
          <p class="muted" style="margin:0.25rem 0 0.85rem;font-size:0.95rem;">
            What's your food goal today? Every suggestion respects your
            <strong>{{ state.profile()?.diet || 'veg' }}</strong> diet &amp; allergen rules.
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
      </section>

      <!-- Middle Row: Daily Progress + Week at a Glance + AI Meal Plan -->
      <div class="dash-grid-3">
        <section class="card metric-card">
          <div class="card-head">
            <h2 class="card-title">Your Daily Progress</h2>
            <button type="button" class="link-btn" (click)="navigate.emit('health')">Log Meal →</button>
          </div>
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
        </section>

        <section class="card metric-card">
          <div class="card-head">
            <h2 class="card-title">This Week at a Glance</h2>
            <span class="muted" style="font-size:0.78rem;">Logged kcal</span>
          </div>
          <div class="week-bars" aria-label="Weekly logged calories">
            @for (bar of weeklyBars(); track bar.label) {
              <div class="week-col">
                <div class="week-track">
                  <div
                    class="week-fill"
                    [class.mint]="bar.isToday"
                    [style.height.%]="bar.heightPct"
                    [title]="bar.label + ': ' + bar.calories + ' kcal'"
                  ></div>
                </div>
                <span class="muted" style="font-size:0.72rem;">{{ bar.label }}</span>
              </div>
            }
          </div>
        </section>

        <section class="card metric-card">
          <div class="card-head">
            <h2 class="card-title">AI Meal Plan for You</h2>
            <span class="badge badge-lavender">{{ state.foodGoal() }}</span>
          </div>
          <ul class="plan-list">
            <li><span>Breakfast</span><strong>Goal-aligned light start</strong></li>
            <li><span>Lunch</span><strong>Balanced {{ state.profile()?.diet || 'veg' }} meal</strong></li>
            <li><span>Dinner</span><strong>Light evening option</strong></li>
          </ul>
          <button
            type="button"
            class="btn btn-primary btn-sm"
            style="width:100%;margin-top:auto;"
            (click)="navigate.emit('planner')"
          >
            View Full Meal Plan →
          </button>
        </section>
      </div>

      <!-- Companion & Estimated Energy Row -->
      <div class="dash-grid-2">
        <div>
          <app-buddy-companion />
        </div>
        <section class="card energy-card">
          <div class="card-head">
            <h2 class="card-title">⚡ Post-Meal Energy Estimate</h2>
            <span class="badge badge-neutral">Informational Estimate</span>
          </div>
          <p class="muted" style="font-size:0.84rem;margin:0.35rem 0 0.75rem;">
            Based on your logged meals today ({{ state.dailyNutritionTotals().calories }} kcal),
            balanced protein &amp; complex carbs support steady energy. Not a medical measurement.
          </p>
          <div class="energy-pill-row">
            <div class="energy-stat">
              <span class="muted" style="font-size:0.76rem;">Today's Meals</span>
              <strong>{{ todaysMealCount() }} logged</strong>
            </div>
            <div class="energy-stat">
              <span class="muted" style="font-size:0.76rem;">Estimated Focus</span>
              <strong style="color:var(--mint-dark);">
                {{ todaysMealCount() > 0 ? 'Steady (3–4 hrs)' : 'Log a meal to estimate' }}
              </strong>
            </div>
          </div>
        </section>
      </div>

      <!-- Recommended Restaurants (Live Backend Data) -->
      <section class="card">
        <div class="card-head" style="margin-bottom:0.75rem;">
          <div>
            <h2 class="card-title">
              Recommended in {{ state.profile()?.default_city || 'Your City' }}
            </h2>
            <p class="muted" style="margin:0.15rem 0 0;font-size:0.82rem;">
              Live open restaurants matching your dietary profile.
            </p>
          </div>
          <button type="button" class="btn btn-secondary btn-sm" (click)="navigate.emit('catalog')">
            See All →
          </button>
        </div>
        @if (loadingRestaurants()) {
          <p class="muted">Loading restaurants...</p>
        } @else if (!recommended().length) {
          <p class="muted">No open restaurants found right now. Try Discover to adjust filters.</p>
        } @else {
          <div class="rec-grid">
            @for (r of recommended(); track r.id) {
              <button type="button" class="rec-card" (click)="navigate.emit('catalog')">
                <div class="rec-top">
                  <strong>{{ r.name }}</strong>
                  <span class="badge badge-veg">★ {{ r.rating }}</span>
                </div>
                <div class="muted" style="font-size:0.8rem;">
                  {{ r.cuisine }} · {{ r.city }}
                  @if (r.min_eta_minutes) {
                    · {{ r.min_eta_minutes }} min
                  }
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
        margin-bottom: 0.85rem;
      }
      .goal-chip {
        border: 1px solid var(--border);
        background: #ffffff;
        color: var(--ink);
        padding: 0.35rem 0.75rem;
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
        gap: 0.6rem;
        flex-wrap: wrap;
      }
      .dash-grid-3 {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 1rem;
      }
      .dash-grid-2 {
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 1rem;
        align-items: start;
      }
      .metric-card {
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
        border-radius: 999px;
        background: var(--surface-muted);
        overflow: hidden;
      }
      .bar-fill {
        height: 100%;
        border-radius: 999px;
      }
      .bar-lavender {
        background: linear-gradient(90deg, #8b5cf6, #6d28d9);
      }
      .bar-mint {
        background: linear-gradient(90deg, #34d399, #10b981);
      }
      .week-bars {
        display: grid;
        grid-template-columns: repeat(7, 1fr);
        gap: 0.45rem;
        align-items: end;
        height: 112px;
        padding-top: 0.5rem;
      }
      .week-col {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 0.3rem;
        height: 100%;
      }
      .week-track {
        flex: 1;
        width: 100%;
        max-width: 24px;
        background: var(--surface-muted);
        border-radius: 8px;
        display: flex;
        align-items: flex-end;
        overflow: hidden;
      }
      .week-fill {
        width: 100%;
        border-radius: 8px;
        background: linear-gradient(180deg, #a78bfa, #7c3aed);
      }
      .week-fill.mint {
        background: linear-gradient(180deg, #34d399, #10b981);
      }
      .plan-list {
        list-style: none;
        padding: 0;
        margin: 0;
        display: flex;
        flex-direction: column;
        gap: 0.45rem;
        font-size: 0.84rem;
      }
      .plan-list li {
        display: flex;
        justify-content: space-between;
        gap: 0.5rem;
        padding: 0.4rem 0.6rem;
        border-radius: 10px;
        background: var(--surface-soft);
      }
      .energy-pill-row {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 0.65rem;
      }
      .energy-stat {
        background: var(--surface-soft);
        border: 1px solid var(--border);
        border-radius: 12px;
        padding: 0.6rem 0.75rem;
        display: flex;
        flex-direction: column;
        gap: 0.15rem;
      }
      .rec-grid {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
        gap: 0.75rem;
      }
      .rec-card {
        text-align: left;
        padding: 0.75rem;
        border-radius: 14px;
        border: 1px solid var(--border);
        background: var(--surface-soft);
        cursor: pointer;
      }
      .rec-card:hover {
        border-color: var(--accent);
      }
      .rec-top {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 0.4rem;
        margin-bottom: 0.25rem;
      }
      @media (max-width: 1120px) {
        .dash-grid-3 {
          grid-template-columns: 1fr;
        }
        .dash-grid-2 {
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
        heightPct: cals > 0 ? Math.max(12, Math.min(100, Math.round((cals / target) * 100))) : 8,
        isToday: iso === todayStr,
      });
    }
    return out;
  });

  greeting(): string {
    const hr = new Date().getHours();
    if (hr < 12) return 'Good Morning';
    if (hr < 17) return 'Good Afternoon';
    return 'Good Evening';
  }

  pct(val: number, max: number): number {
    return Math.min(100, Math.round((val / Math.max(1, max)) * 100));
  }

  async ngOnInit(): Promise<void> {
    this.loadingRestaurants.set(true);
    try {
      const prof = this.state.profile();
      const res = await firstValueFrom(
        this.api.searchRestaurants({
          city: prof?.default_city || undefined,
          is_open: true,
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
