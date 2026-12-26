import { CommonModule } from '@angular/common';
import { Component, EventEmitter, Input, OnChanges, OnInit, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { ApiClientService } from '../../core/api/api-client.service';
import { DishOut, RestaurantSummary } from '../../core/models/api.models';
import { resolveDishImage } from '../../shared/models/food-images';
import { PaiseToRupeesPipe } from '../../shared/pipes/paise-to-rupees.pipe';
import { AppStateService } from '../../shared/state/app-state.service';

interface PlannedSlot {
  slot: 'Breakfast' | 'Lunch' | 'Snacks' | 'Dinner';
  subtitle: string;
  dish: DishOut | null;
  restaurant: RestaurantSummary | null;
}

@Component({
  selector: 'app-health-page',
  standalone: true,
  imports: [CommonModule, FormsModule, PaiseToRupeesPipe],
  template: `
    <div class="health-stack">
      @if (mode === 'planner') {
        <!-- DISTINCT MEAL PLANNER VIEW -->
        <section class="card planner-hero">
          <div class="head-row">
            <div>
              <span class="badge badge-lavender">{{ state.foodGoal() }}</span>
              <h2 style="margin:0.35rem 0 0;font-size:1.25rem;">Daily Meal Planner</h2>
              <p class="muted" style="margin:0.2rem 0 0;font-size:0.85rem;">
                Built from real open restaurant menus in
                <strong>{{ state.profile()?.default_city || 'your city' }}</strong>, filtered for your
                <strong>{{ state.profile()?.diet || 'veg' }}</strong> diet
                @if (state.profile()?.allergens?.length) {
                  (excluding {{ state.profile()?.allergens?.join(', ') }})
                }
                @if (state.profile()?.default_budget_paise) {
                  within {{ state.profile()!.default_budget_paise! | paiseToRupees }}
                }.
              </p>
            </div>
            <div class="planner-actions">
              <button type="button" class="btn btn-secondary btn-sm" (click)="loadPlannerDishes()" [disabled]="loadingPlan()">
                {{ loadingPlan() ? 'Refreshing...' : 'Refresh Plan' }}
              </button>
              <button type="button" class="btn btn-primary btn-sm" (click)="askGenieForPlan.emit()">
                Ask Genie AI →
              </button>
            </div>
          </div>

          <div class="day-strip" aria-label="Planning horizon">
            @for (d of weekDays; track d) {
              <button
                type="button"
                class="day-pill"
                [class.active]="selectedDay() === d"
                (click)="selectedDay.set(d)"
              >
                {{ d }}
              </button>
            }
          </div>
        </section>

        @if (planNotice()) {
          <div class="banner-success">{{ planNotice() }}</div>
        }
        @if (planError()) {
          <div class="banner-error">{{ planError() }}</div>
        }

        @if (loadingPlan()) {
          <section class="card"><p class="muted">Finding real restaurant dishes for {{ selectedDay() }}...</p></section>
        } @else {
          <div class="slots-grid">
            @for (s of mealSlots(); track s.slot) {
              <section class="card slot-card">
                <div class="head-row">
                  <div>
                    <span class="badge badge-neutral">{{ selectedDay() }}</span>
                    <h3 style="margin:0.3rem 0 0;font-size:1.02rem;">{{ s.slot }}</h3>
                    <p class="muted" style="margin:0.1rem 0 0;font-size:0.78rem;">{{ s.subtitle }}</p>
                  </div>
                </div>

                @if (s.dish && s.restaurant) {
                  <div class="slot-dish">
                    <img
                      class="slot-photo"
                      [src]="dishImg(s.dish.name, s.restaurant.cuisine)"
                      [alt]="s.dish.name"
                      loading="lazy"
                    />
                    <div class="head-row">
                      <strong>{{ s.dish.name }}</strong>
                      <span class="badge badge-veg">{{ s.dish.veg_type }}</span>
                    </div>
                    <div class="muted" style="font-size:0.8rem;">
                      {{ s.restaurant.name }} · ★ {{ s.dish.rating }} · Prep {{ s.dish.prep_minutes }}m
                      @if (s.dish.allergens.length) {
                        · Allergens: {{ s.dish.allergens.join(', ') }}
                      }
                    </div>
                    <div class="muted" style="font-size:0.76rem;">
                      Nutritional breakdown not provided by restaurant.
                    </div>
                    <div class="slot-foot">
                      <strong>{{ s.dish.price_paise | paiseToRupees }}</strong>
                      <div style="display:flex;gap:0.4rem;">
                        <button
                          type="button"
                          class="btn btn-secondary btn-sm"
                          (click)="askGenieForPlan.emit()"
                        >
                          Ask Genie
                        </button>
                        <button
                          type="button"
                          class="btn btn-primary btn-sm"
                          [disabled]="addingDishId() === s.dish.id"
                          (click)="addPlannedDish(s.dish)"
                        >
                          {{ addingDishId() === s.dish.id ? 'Adding...' : 'Add to Cart' }}
                        </button>
                      </div>
                    </div>
                  </div>
                } @else {
                  <div class="empty-slot">
                    <p class="muted" style="margin:0;font-size:0.82rem;">
                      No matching open dish found under your current filters for {{ s.slot.toLowerCase() }}.
                    </p>
                    <button type="button" class="btn btn-secondary btn-sm" (click)="askGenieForPlan.emit()">
                      Ask Genie AI
                    </button>
                  </div>
                }
              </section>
            }
          </div>
        }
      } @else {
        <!-- MY HEALTH & PERSONAL MEAL TRACKING VIEW -->
        <section class="card">
          <div class="head-row">
            <div>
              <h2 style="margin:0;font-size:1.2rem;">My Health &amp; Nutrition</h2>
              <p class="muted" style="margin:0.2rem 0 0;font-size:0.85rem;">
                Personal daily meal tracker aligned with your
                <strong>{{ state.profile()?.diet || 'veg' }}</strong> profile.
              </p>
            </div>
            <span class="badge badge-lavender">{{ state.foodGoal() }}</span>
          </div>

          <div class="summary-grid" style="margin-top:1rem;">
            <div class="stat-box">
              <span class="muted">Calories Today</span>
              <strong>{{ state.dailyNutritionTotals().calories }} / {{ state.dailyCalorieTarget() }} kcal</strong>
            </div>
            <div class="stat-box">
              <span class="muted">Protein</span>
              <strong>{{ state.dailyNutritionTotals().proteinG }} g</strong>
            </div>
            <div class="stat-box">
              <span class="muted">Carbohydrates</span>
              <strong>{{ state.dailyNutritionTotals().carbsG }} g</strong>
            </div>
            <div class="stat-box">
              <span class="muted">Fat</span>
              <strong>{{ state.dailyNutritionTotals().fatG }} g</strong>
            </div>
          </div>

          <div class="disclaimer-note">
            <strong>Note:</strong> User-entered nutrition values are personal estimates unless verified by a reliable data source. Not a medical diagnosis or clinical nutrition service.
          </div>
        </section>

        <section class="card">
          <h3 style="margin:0 0 0.75rem;font-size:1.05rem;">Log a Meal</h3>
          <form (ngSubmit)="addMeal()" class="log-form">
            <label class="field-col field-wide">
              <span>Meal Name *</span>
              <input
                class="input"
                type="text"
                name="mealName"
                placeholder="e.g. Paneer Millet Bowl"
                [(ngModel)]="mealName"
                required
              />
            </label>
            <label class="field-col">
              <span>Calories (kcal) *</span>
              <div class="unit-input">
                <input
                  class="input"
                  type="number"
                  name="calories"
                  min="1"
                  max="5000"
                  placeholder="0"
                  [(ngModel)]="calories"
                  required
                />
                <span class="unit-tag">kcal</span>
              </div>
            </label>
            <label class="field-col">
              <span>Protein (g)</span>
              <div class="unit-input">
                <input
                  class="input"
                  type="number"
                  name="proteinG"
                  min="0"
                  max="500"
                  placeholder="0"
                  [(ngModel)]="proteinG"
                />
                <span class="unit-tag">g</span>
              </div>
            </label>
            <label class="field-col">
              <span>Carbs (g)</span>
              <div class="unit-input">
                <input
                  class="input"
                  type="number"
                  name="carbsG"
                  min="0"
                  max="1000"
                  placeholder="0"
                  [(ngModel)]="carbsG"
                />
                <span class="unit-tag">g</span>
              </div>
            </label>
            <label class="field-col">
              <span>Fat (g)</span>
              <div class="unit-input">
                <input
                  class="input"
                  type="number"
                  name="fatG"
                  min="0"
                  max="500"
                  placeholder="0"
                  [(ngModel)]="fatG"
                />
                <span class="unit-tag">g</span>
              </div>
            </label>
            <div class="field-submit">
              <button type="submit" class="btn btn-primary">
                Log Meal
              </button>
            </div>
          </form>
          @if (errorMsg()) {
            <div class="banner-error" style="margin-top:0.65rem;">{{ errorMsg() }}</div>
          }
          @if (notice()) {
            <div class="banner-success" style="margin-top:0.65rem;">{{ notice() }}</div>
          }
        </section>

        <section class="card">
          <h3 style="margin:0 0 0.75rem;font-size:1.05rem;">Meal History</h3>
          @if (!state.mealLogs().length) {
            <div class="empty-history">
              <strong>No meals logged yet.</strong>
              <p class="muted" style="margin:0.25rem 0 0;font-size:0.84rem;">
                Enter a meal name and calories above to start tracking your daily intake. Saved locally on this device.
              </p>
            </div>
          } @else {
            <div class="history-list">
              @for (m of state.mealLogs(); track m.id) {
                <div class="history-row">
                  <div>
                    <strong>{{ m.name }}</strong>
                    <div class="muted" style="font-size:0.8rem;">
                      {{ m.calories }} kcal · Protein {{ m.proteinG }}g · Carbs {{ m.carbsG }}g · Fat {{ m.fatG }}g ·
                      {{ m.loggedAt | date: 'short' }}
                    </div>
                  </div>
                  <button
                    type="button"
                    class="btn btn-secondary btn-sm"
                    (click)="state.removeMealLog(m.id)"
                  >
                    Remove
                  </button>
                </div>
              }
            </div>
          }
        </section>
      }
    </div>
  `,
  styles: [
    `
      .health-stack {
        display: flex;
        flex-direction: column;
        gap: 1rem;
      }
      .planner-hero {
        background: linear-gradient(125deg, #ffffff 0%, #f3edff 70%, #ecfdf5 100%);
      }
      .head-row {
        display: flex;
        justify-content: space-between;
        align-items: flex-start;
        gap: 0.75rem;
        flex-wrap: wrap;
      }
      .planner-actions {
        display: flex;
        gap: 0.45rem;
        flex-wrap: wrap;
      }
      .day-strip {
        display: flex;
        gap: 0.4rem;
        flex-wrap: wrap;
        margin-top: 0.9rem;
      }
      .day-pill {
        border: 1px solid var(--border);
        background: #ffffff;
        color: var(--ink);
        padding: 0.3rem 0.72rem;
        border-radius: 999px;
        font-size: 0.8rem;
        font-weight: 600;
        cursor: pointer;
      }
      .day-pill.active {
        background: var(--accent-soft);
        border-color: var(--accent);
        color: var(--accent-dark);
      }
      .slots-grid {
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 1rem;
      }
      .slot-card {
        display: flex;
        flex-direction: column;
        gap: 0.75rem;
      }
      .slot-dish {
        padding: 0.75rem;
        border-radius: 12px;
        background: var(--surface-soft);
        border: 1px solid var(--border);
        display: flex;
        flex-direction: column;
        gap: 0.35rem;
        margin-top: auto;
      }
      .slot-photo {
        width: 100%;
        height: 136px;
        object-fit: cover;
        border-radius: 10px;
        display: block;
        margin-bottom: 0.25rem;
      }
      .slot-foot {
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-top: 0.35rem;
      }
      .empty-slot,
      .empty-history {
        padding: 0.85rem;
        border-radius: 12px;
        background: var(--surface-soft);
        border: 1px dashed var(--border);
        display: flex;
        flex-direction: column;
        gap: 0.5rem;
        align-items: flex-start;
      }
      .summary-grid {
        display: grid;
        grid-template-columns: repeat(4, minmax(0, 1fr));
        gap: 0.65rem;
      }
      .stat-box {
        background: var(--surface-soft);
        border: 1px solid var(--border);
        border-radius: 12px;
        padding: 0.65rem 0.8rem;
        display: flex;
        flex-direction: column;
        gap: 0.2rem;
        font-size: 0.85rem;
      }
      .disclaimer-note {
        margin-top: 0.85rem;
        padding: 0.55rem 0.75rem;
        border-radius: 10px;
        background: var(--surface-soft);
        border: 1px solid var(--border);
        font-size: 0.78rem;
        color: var(--ink-muted);
      }
      .log-form {
        display: grid;
        grid-template-columns: 2fr repeat(4, 1fr) auto;
        gap: 0.6rem;
        align-items: end;
      }
      .field-col {
        display: flex;
        flex-direction: column;
        gap: 0.25rem;
        font-size: 0.8rem;
        font-weight: 600;
      }
      .unit-input {
        display: flex;
        align-items: center;
        gap: 0.25rem;
      }
      .unit-tag {
        font-size: 0.76rem;
        color: var(--ink-muted);
        font-weight: 600;
      }
      .field-submit {
        display: flex;
        align-items: flex-end;
      }
      .history-list {
        display: flex;
        flex-direction: column;
        gap: 0.55rem;
      }
      .history-row {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 0.75rem;
        padding: 0.6rem 0.75rem;
        border: 1px solid var(--border);
        border-radius: 12px;
      }
      @media (max-width: 820px) {
        .summary-grid,
        .slots-grid {
          grid-template-columns: repeat(2, 1fr);
        }
        .log-form {
          grid-template-columns: 1fr 1fr;
        }
        .field-wide {
          grid-column: 1 / -1;
        }
      }
      @media (max-width: 560px) {
        .slots-grid {
          grid-template-columns: 1fr;
        }
      }
    `,
  ],
})
export class HealthPageComponent implements OnInit, OnChanges {
  private readonly api = inject(ApiClientService);
  readonly state = inject(AppStateService);

  @Input() mode: 'health' | 'planner' = 'health';
  @Output() askGenieForPlan = new EventEmitter<void>();

  readonly notice = signal<string | null>(null);
  readonly errorMsg = signal<string | null>(null);
  readonly planNotice = signal<string | null>(null);
  readonly planError = signal<string | null>(null);
  readonly loadingPlan = signal(false);
  readonly addingDishId = signal<string | null>(null);
  readonly weekDays = ['Today', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  readonly selectedDay = signal<string>('Today');
  readonly mealSlots = signal<PlannedSlot[]>([
    { slot: 'Breakfast', subtitle: 'Light morning start', dish: null, restaurant: null },
    { slot: 'Lunch', subtitle: 'Balanced midday meal', dish: null, restaurant: null },
    { slot: 'Snacks', subtitle: 'Evening bite', dish: null, restaurant: null },
    { slot: 'Dinner', subtitle: 'Wholesome dinner option', dish: null, restaurant: null },
  ]);

  mealName = '';
  calories: number | null = null;
  proteinG: number | null = null;
  carbsG: number | null = null;
  fatG: number | null = null;

  dishImg(name: string, cuisine?: string): string {
    return resolveDishImage(name, cuisine);
  }

  async ngOnInit(): Promise<void> {
    if (this.mode === 'planner') {
      await this.loadPlannerDishes();
    }
  }

  async ngOnChanges(): Promise<void> {
    if (this.mode === 'planner' && !this.loadingPlan() && this.mealSlots().every((s) => !s.dish)) {
      await this.loadPlannerDishes();
    }
  }

  addMeal(): void {
    this.errorMsg.set(null);
    this.notice.set(null);
    const name = this.mealName.trim();
    if (!name) {
      this.errorMsg.set('Please enter a meal name.');
      return;
    }
    if (this.calories === null || Number.isNaN(this.calories) || this.calories <= 0) {
      this.errorMsg.set('Please enter calories greater than 0 kcal.');
      return;
    }
    if (
      (this.proteinG !== null && this.proteinG < 0) ||
      (this.carbsG !== null && this.carbsG < 0) ||
      (this.fatG !== null && this.fatG < 0)
    ) {
      this.errorMsg.set('Macronutrient values cannot be negative.');
      return;
    }

    this.state.logMeal({
      name,
      calories: Math.round(this.calories),
      proteinG: Math.max(0, Math.round(this.proteinG || 0)),
      carbsG: Math.max(0, Math.round(this.carbsG || 0)),
      fatG: Math.max(0, Math.round(this.fatG || 0)),
    });
    this.mealName = '';
    this.calories = null;
    this.proteinG = null;
    this.carbsG = null;
    this.fatG = null;
    this.notice.set(`Logged "${name}" to today's personal nutrition tracker.`);
  }

  async loadPlannerDishes(): Promise<void> {
    if (this.loadingPlan()) return;
    this.loadingPlan.set(true);
    this.planError.set(null);
    try {
      const prof = this.state.profile();
      const restRes = await firstValueFrom(
        this.api.searchRestaurants({
          city: prof?.default_city || undefined,
          is_open: true,
          limit: 4,
        }),
      );
      const budgetCap = prof?.default_budget_paise ?? null;
      const picked: Array<{ dish: DishOut; restaurant: RestaurantSummary }> = [];

      for (const rest of restRes.items.slice(0, 3)) {
        const menu = await firstValueFrom(this.api.getMenu(rest.id));
        const eligible = menu.dishes.filter(
          (d) => budgetCap === null || d.price_paise <= budgetCap,
        );
        for (const d of eligible.slice(0, 2)) {
          picked.push({ dish: d, restaurant: menu.restaurant });
        }
      }

      const slotDefs: Array<{ slot: PlannedSlot['slot']; subtitle: string }> = [
        { slot: 'Breakfast', subtitle: 'Light morning start' },
        { slot: 'Lunch', subtitle: 'Balanced midday meal' },
        { slot: 'Snacks', subtitle: 'Evening bite' },
        { slot: 'Dinner', subtitle: 'Wholesome dinner option' },
      ];
      this.mealSlots.set(
        slotDefs.map((def, idx) => ({
          slot: def.slot,
          subtitle: def.subtitle,
          dish: picked[idx]?.dish ?? null,
          restaurant: picked[idx]?.restaurant ?? null,
        })),
      );
    } catch {
      this.planError.set('Unable to load live restaurant dishes for your meal plan right now.');
    } finally {
      this.loadingPlan.set(false);
    }
  }

  async addPlannedDish(dish: DishOut): Promise<void> {
    this.addingDishId.set(dish.id);
    this.planNotice.set(null);
    this.planError.set(null);
    try {
      await firstValueFrom(this.api.addToCart(dish.id, 1));
      await this.state.refreshCart();
      this.planNotice.set(`Added "${dish.name}" to your cart.`);
    } catch (err: unknown) {
      const msg = (err as { error?: { detail?: string } })?.error?.detail || 'Could not add dish to cart.';
      this.planError.set(msg);
    } finally {
      this.addingDishId.set(null);
    }
  }
}
