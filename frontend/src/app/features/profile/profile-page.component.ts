import { CommonModule } from '@angular/common';
import { Component, EventEmitter, OnInit, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ALLOWED_ALLERGENS, ALLOWED_CITIES, DietType } from '../../core/models/api.models';
import {
  INDIA_CITIES,
  INDIA_LOCALITIES_BY_CITY,
  IndiaCityEntry,
  LocalityOption,
  findCityEntry,
} from '../../shared/models/india-locations';
import { AppStateService } from '../../shared/state/app-state.service';

export type CityLocalityOption = LocalityOption;

export const CITY_LOCALITIES: Record<string, CityLocalityOption[]> = INDIA_LOCALITIES_BY_CITY;

@Component({
  selector: 'app-profile-page',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <div class="profile-stack">
      <!-- Dynamic Profile KPI Summary Cards -->
      <section class="kpi-grid" aria-label="Profile Summary">
        <div class="card kpi-card">
          <div class="kpi-top">
            <span class="kpi-lbl">Active Diet</span>
            <span aria-hidden="true">🥗</span>
          </div>
          <strong class="kpi-val">{{ diet | uppercase }}</strong>
          <span class="muted kpi-sub">Enforced on menus &amp; Genie AI</span>
        </div>

        <div class="card kpi-card">
          <div class="kpi-top">
            <span class="kpi-lbl">Allergens Excluded</span>
            <span aria-hidden="true">🛡️</span>
          </div>
          <strong class="kpi-val">{{ allergens().length }}</strong>
          <span class="muted kpi-sub">
            {{ allergens().length ? allergens().join(', ') : 'No allergens blocked yet' }}
          </span>
        </div>

        <div class="card kpi-card">
          <div class="kpi-top">
            <span class="kpi-lbl">Budget Cap</span>
            <span aria-hidden="true">💰</span>
          </div>
          <strong class="kpi-val">{{ budgetRupees ? ('₹' + budgetRupees) : 'Flexible' }}</strong>
          <span class="muted kpi-sub">Per-order safety limit</span>
        </div>

        <div class="card kpi-card">
          <div class="kpi-top">
            <span class="kpi-lbl">Delivery Status</span>
            <span aria-hidden="true">📍</span>
          </div>
          <strong class="kpi-val" [class.text-ready]="isCheckoutReady()">
            {{ isCheckoutReady() ? 'Ready' : 'Setup Needed' }}
          </strong>
          <span class="muted kpi-sub">
            {{ city }}{{ selectedLocality ? ' · ' + selectedLocality : '' }}
          </span>
        </div>
      </section>

      <!-- Main Profile Form -->
      <section class="card">
        <div class="header-row">
          <div>
            <h2 style="margin:0;font-size:1.2rem;">Profile &amp; Safety Preferences</h2>
            <p class="muted" style="margin:0.2rem 0 0;font-size:0.85rem;">
              Every save increments your server profile version and updates Discover, Meal Planner, Genie AI, and Checkout.
            </p>
          </div>
          @if (state.profile(); as prof) {
            <span class="badge badge-lavender">v{{ prof.version }}</span>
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
          </div>

          <!-- Pan-India Searchable City & Locality Picker -->
          <div class="location-panel">
            <div class="location-panel-head">
              <div>
                <strong>Location &amp; Delivery Area (Pan-India)</strong>
                <div class="muted" style="font-size:0.78rem;">
                  Search across {{ allCities.length }} Metro, Tier-2 &amp; Tier-3 Indian cities, or use live GPS.
                </div>
              </div>
              <button
                type="button"
                class="btn btn-secondary btn-sm"
                (click)="useBrowserLocation()"
                [disabled]="locating()"
              >
                {{ locating() ? 'Requesting GPS...' : '📍 Detect Live Location' }}
              </button>
            </div>

            <div class="two-col" style="margin-top:0.75rem;">
              <label>
                <span>Search City</span>
                <input
                  class="input"
                  type="search"
                  name="citySearch"
                  placeholder="Type city or state (e.g. Vijayawada, Jaipur, Kochi)..."
                  [(ngModel)]="citySearch"
                />
              </label>
              <label>
                <span>Selected City *</span>
                <select class="select" name="city" [(ngModel)]="city" (ngModelChange)="onCityChange($event)">
                  @for (c of filteredCities(); track c.name) {
                    <option [value]="c.name">
                      {{ c.name }} ({{ c.state }} · {{ c.tier }}){{ c.catalogSupported ? ' ✓' : '' }}
                    </option>
                  }
                </select>
              </label>
            </div>

            <div class="two-col" style="margin-top:0.65rem;">
              <label>
                <span>Search Area / Locality</span>
                <input
                  class="input"
                  type="search"
                  name="localitySearch"
                  placeholder="Filter localities in {{ city }}..."
                  [(ngModel)]="localitySearch"
                />
              </label>
              <label>
                <span>Delivery Area / Locality (Required for checkout)</span>
                <select
                  class="select"
                  name="locality"
                  [(ngModel)]="selectedLocality"
                  (ngModelChange)="selectLocality($event)"
                >
                  <option value="">Select delivery area...</option>
                  @for (loc of filteredLocalities(); track loc.label) {
                    <option [value]="loc.label">{{ loc.label }}</option>
                  }
                </select>
              </label>
            </div>

            <div class="coverage-note">
              @if (currentCityCatalogSupported()) {
                <span class="badge badge-veg">Active Catalog Coverage</span>
                <span class="muted" style="font-size:0.8rem;">
                  Live restaurant discovery &amp; checkout are enabled in {{ city }}.
                </span>
              } @else {
                <span class="badge badge-neutral">Location Saved (Catalog Expansion Pending)</span>
                <span class="muted" style="font-size:0.8rem;">
                  {{ city }} is saved as a Pan-India preference. Restaurant ordering currently serves:
                  {{ catalogCityNames.join(', ') }}.
                </span>
              }
            </div>
          </div>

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

          <div class="location-summary" [class.location-ready]="isCheckoutReady()">
            <strong>Delivery Location Review:</strong>
            <span>
              {{ city }}
              @if (selectedLocality) { · {{ selectedLocality }} }
              @if (address.trim()) { · {{ address.trim() }} }
              @if (lat !== null && lng !== null) {
                · Coordinates confirmed ({{ lat | number: '1.4-4' }}, {{ lng | number: '1.4-4' }})
              } @else {
                · Location not yet selected (choose a Delivery Area or click Detect Live Location)
              }
            </span>
          </div>

          <div>
            <span style="display:block;font-size:0.85rem;font-weight:600;margin-bottom:0.4rem;">
              Allergens Strictly Excluded (Optional)
            </span>
            <div class="chips">
              @for (alg of allergensList; track alg) {
                <label class="chip" [class.chip-active]="allergens().includes(alg)">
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

          <div class="form-actions">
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
    </div>
  `,
  styles: [
    `
      .profile-stack { display: flex; flex-direction: column; gap: 1rem; }
      .kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0.85rem; }
      .kpi-card { display: flex; flex-direction: column; gap: 0.3rem; padding: 0.9rem 1rem; }
      .kpi-top { display: flex; justify-content: space-between; align-items: center; }
      .kpi-lbl { font-size: 0.78rem; font-weight: 600; color: var(--ink-muted); }
      .kpi-val { font-size: 1.2rem; font-weight: 800; color: var(--ink); }
      .kpi-val.text-ready { color: #166534; }
      .kpi-sub { font-size: 0.74rem; margin-top: auto; }
      .header-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 0.75rem; flex-wrap: wrap; }
      .form-grid { display: flex; flex-direction: column; gap: 0.9rem; }
      .form-grid label span { display: block; font-size: 0.83rem; font-weight: 600; margin-bottom: 0.25rem; }
      .two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 0.75rem; }
      .location-panel { padding: 0.9rem; border-radius: 14px; background: var(--surface-soft); border: 1px solid var(--border); }
      .location-panel-head { display: flex; justify-content: space-between; align-items: center; gap: 0.75rem; flex-wrap: wrap; }
      .coverage-note { display: flex; align-items: center; gap: 0.5rem; flex-wrap: wrap; margin-top: 0.65rem; }
      .location-summary { padding: 0.65rem 0.8rem; border-radius: 10px; background: #fef3c7; border: 1px solid #fde68a; font-size: 0.83rem; display: flex; gap: 0.45rem; flex-wrap: wrap; }
      .location-summary.location-ready { background: #ecfdf5; border-color: #a7f3d0; }
      .chips { display: flex; flex-wrap: wrap; gap: 0.45rem; }
      .chip { display: inline-flex; align-items: center; gap: 0.35rem; padding: 0.3rem 0.68rem; border: 1px solid var(--border); border-radius: 999px; font-size: 0.82rem; cursor: pointer; background: #fff; }
      .chip-active { background: var(--accent-soft); border-color: var(--accent); color: var(--accent-dark); font-weight: 600; }
      .form-actions { display: flex; justify-content: space-between; align-items: center; gap: 0.75rem; flex-wrap: wrap; }
      @media (max-width: 960px) { .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
      @media (max-width: 600px) { .two-col, .kpi-grid { grid-template-columns: 1fr; } }
    `,
  ],
})
export class ProfilePageComponent implements OnInit {
  readonly state = inject(AppStateService);
  readonly allergensList = ALLOWED_ALLERGENS;
  readonly catalogCityNames = ALLOWED_CITIES;
  readonly allCities: readonly IndiaCityEntry[] = INDIA_CITIES;

  @Output() goToCart = new EventEmitter<void>();

  readonly allergens = signal<string[]>([]);
  readonly saving = signal(false);
  readonly locating = signal(false);
  readonly savedBanner = signal<string | null>(null);
  readonly errorMsg = signal<string | null>(null);

  diet: DietType = 'veg';
  city = 'Bengaluru';
  citySearch = '';
  localitySearch = '';
  selectedLocality = '';
  budgetRupees: number | null = 500;
  address = '';
  lat: number | null = null;
  lng: number | null = null;

  filteredCities(): readonly IndiaCityEntry[] {
    const q = this.citySearch.trim().toLowerCase();
    if (!q) return this.allCities;
    const matches = this.allCities.filter(
      (c) =>
        c.name.toLowerCase().includes(q) ||
        c.state.toLowerCase().includes(q) ||
        c.tier.toLowerCase().includes(q),
    );
    const current = findCityEntry(this.city);
    if (current && !matches.some((m) => m.name === current.name)) {
      return [current, ...matches];
    }
    return matches;
  }

  localitiesForCity(): CityLocalityOption[] {
    return CITY_LOCALITIES[this.city] ?? [];
  }

  filteredLocalities(): CityLocalityOption[] {
    const q = this.localitySearch.trim().toLowerCase();
    const list = this.localitiesForCity();
    if (!q) return list;
    return list.filter((l) => l.label.toLowerCase().includes(q));
  }

  currentCityCatalogSupported(): boolean {
    return Boolean(findCityEntry(this.city)?.catalogSupported);
  }

  isCheckoutReady(): boolean {
    return Boolean(this.address.trim() && this.lat !== null && this.lng !== null);
  }

  onCityChange(nextCity: string): void {
    this.city = nextCity;
    this.selectedLocality = '';
    this.localitySearch = '';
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
        this.savedBanner.set(
          'Current location captured. Review your street address and click Save Preferences.',
        );
      },
      (err) => {
        this.locating.set(false);
        if (err.code === 1) {
          this.errorMsg.set(
            'Location permission denied. Please choose a delivery area from the list instead.',
          );
        } else {
          this.errorMsg.set(
            'Unable to read browser location. Please choose a delivery area from the list.',
          );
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
