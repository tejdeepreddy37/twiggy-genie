import { CommonModule } from '@angular/common';
import { Component, EventEmitter, Input, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { AppStateService } from '../../shared/state/app-state.service';

@Component({
  selector: 'app-health-page',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <div class="health-stack">
      <section class="card">
        <div class="head-row">
          <div>
            <h2 style="margin:0;font-size:1.2rem;">
              {{ mode === 'planner' ? 'AI Meal Planner' : 'My Health & Nutrition' }}
            </h2>
            <p class="muted" style="margin:0.2rem 0 0;font-size:0.85rem;">
              Personal meal tracking &amp; informational estimates aligned with your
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
            <strong>{{ state.dailyNutritionTotals().proteinG }}g</strong>
          </div>
          <div class="stat-box">
            <span class="muted">Carbs</span>
            <strong>{{ state.dailyNutritionTotals().carbsG }}g</strong>
          </div>
          <div class="stat-box">
            <span class="muted">Fat</span>
            <strong>{{ state.dailyNutritionTotals().fatG }}g</strong>
          </div>
        </div>
      </section>

      @if (mode === 'planner') {
        <section class="card">
          <h3 style="margin:0 0 0.5rem;font-size:1.05rem;">Goal-Aligned Meal Suggestions</h3>
          <p class="muted" style="margin:0 0 0.85rem;font-size:0.85rem;">
            Ask Genie AI to find real restaurant dishes matching your goal ({{ state.foodGoal() }}),
            diet ({{ state.profile()?.diet || 'veg' }}), and budget.
          </p>
          <button type="button" class="btn btn-primary" (click)="askGenieForPlan.emit()">
            Ask Genie AI to Plan &amp; Search Dishes →
          </button>
        </section>
      }

      <section class="card">
        <h3 style="margin:0 0 0.75rem;font-size:1.05rem;">Log a Meal</h3>
        <form (ngSubmit)="addMeal()" class="log-form">
          <input
            class="input"
            type="text"
            name="mealName"
            placeholder="Meal name (e.g. Paneer Bowl)"
            [(ngModel)]="mealName"
            required
          />
          <input
            class="input"
            type="number"
            name="calories"
            min="1"
            placeholder="kcal"
            [(ngModel)]="calories"
            required
          />
          <input
            class="input"
            type="number"
            name="proteinG"
            min="0"
            placeholder="Protein (g)"
            [(ngModel)]="proteinG"
          />
          <input
            class="input"
            type="number"
            name="carbsG"
            min="0"
            placeholder="Carbs (g)"
            [(ngModel)]="carbsG"
          />
          <input
            class="input"
            type="number"
            name="fatG"
            min="0"
            placeholder="Fat (g)"
            [(ngModel)]="fatG"
          />
          <button type="submit" class="btn btn-primary" [disabled]="!mealName.trim() || !calories">
            Log Meal
          </button>
        </form>
        @if (notice()) {
          <div class="banner-success" style="margin-top:0.65rem;">{{ notice() }}</div>
        }
      </section>

      <section class="card">
        <h3 style="margin:0 0 0.75rem;font-size:1.05rem;">Meal History</h3>
        @if (!state.mealLogs().length) {
          <p class="muted" style="margin:0;">No meals logged yet.</p>
        } @else {
          <div class="history-list">
            @for (m of state.mealLogs(); track m.id) {
              <div class="history-row">
                <div>
                  <strong>{{ m.name }}</strong>
                  <div class="muted" style="font-size:0.8rem;">
                    {{ m.calories }} kcal · P {{ m.proteinG }}g · C {{ m.carbsG }}g · F {{ m.fatG }}g ·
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
    </div>
  `,
  styles: [
    `
      .health-stack {
        display: flex;
        flex-direction: column;
        gap: 1rem;
      }
      .head-row {
        display: flex;
        justify-content: space-between;
        align-items: flex-start;
        gap: 0.75rem;
        flex-wrap: wrap;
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
      .log-form {
        display: grid;
        grid-template-columns: 2fr repeat(4, 1fr) auto;
        gap: 0.5rem;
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
        .summary-grid {
          grid-template-columns: repeat(2, 1fr);
        }
        .log-form {
          grid-template-columns: 1fr 1fr;
        }
      }
    `,
  ],
})
export class HealthPageComponent {
  readonly state = inject(AppStateService);

  @Input() mode: 'health' | 'planner' = 'health';
  @Output() askGenieForPlan = new EventEmitter<void>();

  readonly notice = signal<string | null>(null);
  mealName = '';
  calories: number | null = 450;
  proteinG = 22;
  carbsG = 48;
  fatG = 14;

  addMeal(): void {
    const name = this.mealName.trim();
    if (!name || !this.calories || this.calories <= 0) return;
    this.state.logMeal({
      name,
      calories: Math.round(this.calories),
      proteinG: Math.max(0, Math.round(this.proteinG || 0)),
      carbsG: Math.max(0, Math.round(this.carbsG || 0)),
      fatG: Math.max(0, Math.round(this.fatG || 0)),
    });
    this.mealName = '';
    this.notice.set(`Logged "${name}" to today's nutrition tracker.`);
  }
}
