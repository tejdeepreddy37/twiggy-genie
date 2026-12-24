import { CommonModule } from '@angular/common';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ALLOWED_ALLERGENS, ALLOWED_CITIES, DietType } from '../../core/models/api.models';
import { AppStateService } from '../../shared/state/app-state.service';

@Component({
  selector: 'app-profile-page',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <section class="card" style="max-width:700px;">
      <div class="header-row">
        <div>
          <h2 style="margin:0;">Profile & Safety Preferences</h2>
          <p class="muted" style="margin:0.2rem 0 0;font-size:0.85rem;">
            Changes increment your server profile version and apply immediately to cart & orders.
          </p>
        </div>
        @if (state.profile(); as prof) {
          <span class="badge badge-neutral">v{{ prof.version }}</span>
        }
      </div>

      @if (savedBanner()) {
        <div class="banner-success" style="margin:0.85rem 0;">{{ savedBanner() }}</div>
      }
      @if (errorMsg()) {
        <div class="banner-error" style="margin:0.85rem 0;">{{ errorMsg() }}</div>
      }

      <form (ngSubmit)="save()" class="form-grid" style="margin-top:1rem;">
        <div class="two-col">
          <label>
            <span>Dietary Preference</span>
            <select class="select" name="diet" [(ngModel)]="diet">
              <option value="veg">veg</option>
              <option value="jain">jain</option>
              <option value="eggetarian">eggetarian</option>
              <option value="nonveg">nonveg</option>
            </select>
          </label>
          <label>
            <span>Default City</span>
            <select class="select" name="city" [(ngModel)]="city">
              @for (c of cities; track c) {
                <option [value]="c">{{ c }}</option>
              }
            </select>
          </label>
        </div>

        <div class="two-col">
          <label>
            <span>Default Budget (₹ Rupees)</span>
            <input
              class="input"
              type="number"
              min="1"
              name="budgetRupees"
              [(ngModel)]="budgetRupees"
            />
          </label>
          <label>
            <span>Delivery Address</span>
            <input class="input" type="text" name="address" [(ngModel)]="address" />
          </label>
        </div>

        <div class="two-col">
          <label>
            <span>Delivery Latitude</span>
            <input class="input" type="number" step="0.0001" name="lat" [(ngModel)]="lat" />
          </label>
          <label>
            <span>Delivery Longitude</span>
            <input class="input" type="number" step="0.0001" name="lng" [(ngModel)]="lng" />
          </label>
        </div>

        <div>
          <span style="display:block;font-size:0.85rem;font-weight:600;margin-bottom:0.4rem;">
            Allergens Strictly Excluded
          </span>
          <div class="chips">
            @for (alg of allergensList; track alg) {
              <label class="chip">
                <input
                  type="checkbox"
                  [checked]="allergens().includes(alg)"
                  (change)="toggle(alg)"
                />
                <span>{{ alg }}</span>
              </label>
            }
          </div>
        </div>

        <div style="display:flex;justify-content:flex-end;">
          <button type="submit" class="btn btn-primary" [disabled]="saving()">
            {{ saving() ? 'Saving...' : 'Save Preferences' }}
          </button>
        </div>
      </form>
    </section>
  `,
  styles: [
    `
      .header-row {
        display: flex;
        justify-content: space-between;
        align-items: flex-start;
        gap: 0.75rem;
      }
      .form-grid {
        display: flex;
        flex-direction: column;
        gap: 0.85rem;
      }
      .form-grid label span {
        display: block;
        font-size: 0.85rem;
        font-weight: 600;
        margin-bottom: 0.25rem;
      }
      .two-col {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 0.75rem;
      }
      .chips {
        display: flex;
        flex-wrap: wrap;
        gap: 0.45rem;
      }
      .chip {
        display: inline-flex;
        align-items: center;
        gap: 0.35rem;
        padding: 0.3rem 0.6rem;
        border: 1px solid var(--border);
        border-radius: 999px;
        font-size: 0.85rem;
        cursor: pointer;
      }
      @media (max-width: 600px) {
        .two-col {
          grid-template-columns: 1fr;
        }
      }
    `,
  ],
})
export class ProfilePageComponent implements OnInit {
  readonly state = inject(AppStateService);
  readonly allergensList = ALLOWED_ALLERGENS;
  readonly cities = ALLOWED_CITIES;

  readonly allergens = signal<string[]>([]);
  readonly saving = signal(false);
  readonly savedBanner = signal<string | null>(null);
  readonly errorMsg = signal<string | null>(null);

  diet: DietType = 'veg';
  city = 'Bengaluru';
  budgetRupees: number | null = 500;
  address = '';
  lat: number | null = null;
  lng: number | null = null;

  async ngOnInit(): Promise<void> {
    const prof = this.state.profile() ?? (await this.state.refreshProfile());
    if (prof) {
      this.diet = prof.diet;
      this.city = prof.default_city || 'Bengaluru';
      this.budgetRupees = prof.default_budget_paise
        ? Math.round(prof.default_budget_paise / 100)
        : null;
      this.address = prof.default_address || '';
      this.lat = prof.default_lat;
      this.lng = prof.default_lng;
      this.allergens.set([...prof.allergens]);
    }
  }

  toggle(alg: string): void {
    const cur = this.allergens();
    this.allergens.set(cur.includes(alg) ? cur.filter((a) => a !== alg) : [...cur, alg]);
  }

  async save(): Promise<void> {
    this.saving.set(true);
    this.savedBanner.set(null);
    this.errorMsg.set(null);
    try {
      const updated = await this.state.updateProfile({
        diet: this.diet,
        default_city: this.city,
        allergens: this.allergens(),
        default_budget_paise:
          this.budgetRupees && this.budgetRupees > 0 ? Math.round(this.budgetRupees * 100) : null,
        default_address: this.address.trim() || null,
        default_lat: this.lat,
        default_lng: this.lng,
      });
      this.savedBanner.set(`Saved profile preferences (version ${updated.version}).`);
    } catch (err) {
      this.errorMsg.set(this.state.extractError(err));
    } finally {
      this.saving.set(false);
    }
  }
}
