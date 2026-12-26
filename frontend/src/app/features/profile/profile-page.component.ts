import { CommonModule } from '@angular/common';
import { Component, EventEmitter, OnInit, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ALLOWED_ALLERGENS, ALLOWED_CITIES, DietType } from '../../core/models/api.models';
import { AppStateService } from '../../shared/state/app-state.service';

export interface CityLocalityOption {
  label: string;
  lat: number;
  lng: number;
}

export const CITY_LOCALITIES: Record<string, CityLocalityOption[]> = {
  Bengaluru: [
    { label: 'Indiranagar', lat: 12.9784, lng: 77.6408 },
    { label: 'Koramangala', lat: 12.9352, lng: 77.6245 },
    { label: 'MG Road', lat: 12.9716, lng: 77.5946 },
    { label: 'Whitefield', lat: 12.9698, lng: 77.75 },
  ],
  Hyderabad: [
    { label: 'Jubilee Hills', lat: 17.4319, lng: 78.4071 },
    { label: 'Banjara Hills', lat: 17.4156, lng: 78.4347 },
    { label: 'Madhapur', lat: 17.4483, lng: 78.3915 },
    { label: 'Gachibowli', lat: 17.4401, lng: 78.3489 },
  ],
  Chennai: [
    { label: 'Anna Salai', lat: 13.0604, lng: 80.2496 },
    { label: 'T. Nagar', lat: 13.0418, lng: 80.2341 },
    { label: 'Adyar', lat: 13.0012, lng: 80.2565 },
    { label: 'Velachery', lat: 12.9815, lng: 80.218 },
  ],
  Mumbai: [
    { label: 'Bandra West', lat: 19.0596, lng: 72.8295 },
    { label: 'Marine Drive', lat: 18.9432, lng: 72.8235 },
    { label: 'Powai', lat: 19.1176, lng: 72.906 },
    { label: 'Andheri West', lat: 19.1136, lng: 72.8697 },
  ],
  Delhi: [
    { label: 'Connaught Place', lat: 28.6315, lng: 77.2167 },
    { label: 'Hauz Khas', lat: 28.5494, lng: 77.2001 },
    { label: 'Saket', lat: 28.5245, lng: 77.2066 },
    { label: 'Rajouri Garden', lat: 28.6415, lng: 77.1209 },
  ],
  Pune: [
    { label: 'Koregaon Park', lat: 18.5362, lng: 73.894 },
    { label: 'Baner', lat: 18.559, lng: 73.7868 },
    { label: 'Kothrud', lat: 18.5074, lng: 73.8077 },
    { label: 'Viman Nagar', lat: 18.5679, lng: 73.9143 },
  ],
};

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
            <span>Dietary Preference *</span>
            <select class="select" name="diet" [(ngModel)]="diet">
              <option value="veg">veg</option>
              <option value="jain">jain</option>
              <option value="eggetarian">eggetarian</option>
              <option value="nonveg">nonveg</option>
            </select>
          </label>
          <label>
            <span>Default City *</span>
            <select class="select" name="city" [(ngModel)]="city" (ngModelChange)="onCityChange($event)">
              @for (c of cities; track c) {
                <option [value]="c">{{ c }}</option>
              }
            </select>
          </label>
        </div>

        <div class="two-col">
          <label>
            <span>Delivery Area / Locality (Required for checkout)</span>
            <select class="select" name="locality" [(ngModel)]="selectedLocality" (ngModelChange)="selectLocality($event)">
              <option value="">Select delivery area...</option>
              @for (loc of localitiesForCity(); track loc.label) {
                <option [value]="loc.label">{{ loc.label }}</option>
              }
            </select>
          </label>
          <div class="geo-box">
            <span style="display:block;font-size:0.85rem;font-weight:600;margin-bottom:0.25rem;">
              Browser Location (Optional)
            </span>
            <button
              type="button"
              class="btn btn-secondary btn-sm"
              (click)="useBrowserLocation()"
              [disabled]="locating()"
            >
              {{ locating() ? 'Requesting permission...' : 'Use My Current Location' }}
            </button>
          </div>
        </div>

        <div class="two-col">
          <label>
            <span>Default Budget (₹ Rupees, Optional)</span>
            <input
              class="input"
              type="number"
              min="1"
              placeholder="e.g. 600"
              name="budgetRupees"
              [(ngModel)]="budgetRupees"
            />
          </label>
          <label>
            <span>Delivery Street Address (Required before checkout)</span>
            <input
              class="input"
              type="text"
              name="address"
              placeholder="House/Flat No, Street, Landmark"
              [(ngModel)]="address"
            />
          </label>
        </div>

        <div class="location-summary" [class.location-ready]="lat !== null && lng !== null">
          <strong>Delivery Location Review:</strong>
          <span>
            {{ city }}
            @if (selectedLocality) {
              · {{ selectedLocality }}
            }
            @if (lat !== null && lng !== null) {
              · Coordinates confirmed (ready for checkout &amp; ETA)
            } @else {
              · Location not yet selected (choose a Delivery Area or click Use My Current Location before checkout)
            }
          </span>
        </div>

        <div>
          <span style="display:block;font-size:0.85rem;font-weight:600;margin-bottom:0.4rem;">
            Allergens Strictly Excluded (Optional)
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

        <div style="display:flex;justify-content:space-between;align-items:center;gap:0.75rem;flex-wrap:wrap;">
          @if (state.cart()?.items?.length) {
            <button type="button" class="btn btn-secondary" (click)="goToCart.emit()">
              ← Return to Cart &amp; Checkout
            </button>
          } @else {
            <span></span>
          }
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
      .location-summary {
        padding: 0.55rem 0.75rem;
        border-radius: 10px;
        background: var(--surface-muted);
        border: 1px solid var(--border);
        font-size: 0.85rem;
        display: flex;
        gap: 0.5rem;
        flex-wrap: wrap;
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

  @Output() goToCart = new EventEmitter<void>();

  readonly allergens = signal<string[]>([]);
  readonly saving = signal(false);
  readonly locating = signal(false);
  readonly savedBanner = signal<string | null>(null);
  readonly errorMsg = signal<string | null>(null);

  diet: DietType = 'veg';
  city = 'Bengaluru';
  selectedLocality = '';
  budgetRupees: number | null = 500;
  address = '';
  lat: number | null = null;
  lng: number | null = null;

  localitiesForCity(): CityLocalityOption[] {
    return CITY_LOCALITIES[this.city] ?? [];
  }

  onCityChange(nextCity: string): void {
    this.city = nextCity;
    this.selectedLocality = '';
    this.lat = null;
    this.lng = null;
  }

  selectLocality(label: string): void {
    this.selectedLocality = label;
    const match = this.localitiesForCity().find((loc) => loc.label === label);
    if (match) {
      this.lat = match.lat;
      this.lng = match.lng;
    } else {
      this.lat = null;
      this.lng = null;
    }
  }

  useBrowserLocation(): void {
    this.errorMsg.set(null);
    this.savedBanner.set(null);
    if (typeof navigator === 'undefined' || !navigator.geolocation) {
      this.errorMsg.set('Browser geolocation is unavailable. Please select a delivery area above.');
      return;
    }
    this.locating.set(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        this.lat = Number(pos.coords.latitude.toFixed(6));
        this.lng = Number(pos.coords.longitude.toFixed(6));
        this.selectedLocality = 'Current GPS Location';
        this.locating.set(false);
        this.savedBanner.set('Current location captured. Review your street address and click Save Preferences.');
      },
      (err) => {
        this.locating.set(false);
        if (err.code === 1) {
          this.errorMsg.set('Location permission denied. Please choose a delivery area from the list instead.');
        } else {
          this.errorMsg.set('Unable to read browser location. Please choose a delivery area from the list.');
        }
      },
      { timeout: 8000 },
    );
  }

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
      const match = this.localitiesForCity().find(
        (loc) =>
          this.lat !== null &&
          this.lng !== null &&
          Math.abs(loc.lat - this.lat) < 0.001 &&
          Math.abs(loc.lng - this.lng) < 0.001,
      );
      if (match) {
        this.selectedLocality = match.label;
      } else if (this.lat !== null && this.lng !== null) {
        this.selectedLocality = 'Current GPS Location';
      }
    }
  }

  toggle(alg: string): void {
    const cur = this.allergens();
    this.allergens.set(cur.includes(alg) ? cur.filter((a) => a !== alg) : [...cur, alg]);
  }

  async save(): Promise<void> {
    if (this.budgetRupees !== null && (Number.isNaN(this.budgetRupees) || this.budgetRupees <= 0)) {
      this.errorMsg.set('Budget must be greater than ₹0 or left blank.');
      return;
    }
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
      const readyNote =
        updated.default_address && updated.default_lat !== null && updated.default_lng !== null
          ? ' Delivery location verified for checkout.'
          : ' Add a locality and street address before checkout.';
      this.savedBanner.set(`Saved profile preferences (version ${updated.version}).${readyNote}`);
    } catch (err) {
      this.errorMsg.set(this.state.extractError(err));
    } finally {
      this.saving.set(false);
    }
  }
}
