import { CommonModule } from '@angular/common';
import { Component, EventEmitter, OnInit, Output, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstValueFrom } from 'rxjs';
import { ApiClientService } from '../../core/api/api-client.service';
import {
  ALLOWED_CITIES,
  MenuResponse,
  RestaurantSummary,
  VegType,
} from '../../core/models/api.models';
import { resolveCuisineImage, resolveDishImage } from '../../shared/models/food-images';
import { INDIA_CITIES } from '../../shared/models/india-locations';
import { PaiseToRupeesPipe } from '../../shared/pipes/paise-to-rupees.pipe';
import { AppStateService } from '../../shared/state/app-state.service';

export type MealPeriodTab = 'all' | 'breakfast' | 'lunch' | 'dinner';

const BREAKFAST_TIFFIN_KEYWORDS = [
  'idli', 'dosa', 'masala dosa', 'plain dosa', 'ghee dosa', 'uttapam', 'pongal',
  'khichdi', 'vada', 'poori', 'upma', 'pesarattu', 'poha', 'breakfast', 'tiffin',
  'south indian', 'appam', 'paratha',
];
const LUNCH_KEYWORDS = [
  'thali', 'rice', 'meals', 'fried rice', 'biryani', 'pulao', 'prawn', 'chicken',
  'gobi', 'curry', 'dal', 'paneer', 'rajma', 'chole', 'north indian', 'chinese',
];
const DINNER_KEYWORDS = [
  'dosa', 'chapati', 'parotta', 'roti', 'naan', 'paneer', 'meal', 'fried rice',
  'noodle', 'biryani', 'curry', 'tikka', 'dinner', 'north indian', 'south indian', 'chinese',
];

@Component({
  selector: 'app-catalog-page',
  standalone: true,
  imports: [CommonModule, FormsModule, PaiseToRupeesPipe],
  template: `
    <div class="catalog-layout">
      <section class="card">
        <div class="discover-head">
          <div>
            <div style="display:flex;align-items:center;gap:0.5rem;flex-wrap:wrap;">
              <h2 style="margin:0;font-size:1.25rem;">Discover Restaurants &amp; Meals</h2>
              <span class="badge badge-neutral" title="Backed by verified catalog database; live aggregator provider integration ready">
                Catalog Data
              </span>
            </div>
            <p class="muted" style="margin:0.2rem 0 0;font-size:0.83rem;">
              Filtered for your <strong>{{ state.profile()?.diet || 'veg' }}</strong> diet
              @if (state.profile()?.allergens?.length) {
                · Excludes <strong>{{ state.profile()?.allergens?.join(', ') }}</strong>
              }
              @if (state.profile()?.default_budget_paise) {
                · Budget {{ state.profile()!.default_budget_paise! | paiseToRupees }}
              }
            </p>
          </div>
          <div style="display:flex;align-items:center;gap:0.5rem;flex-wrap:wrap;">
            <button
              type="button"
              class="btn btn-secondary btn-sm"
              (click)="detectLiveLocation()"
              [disabled]="locating()"
            >
              {{ locating() ? 'Locating...' : '📍 Use Live Location' }}
            </button>
            <span class="badge badge-lavender">{{ visibleRestaurants().length }} shown</span>
          </div>
        </div>

        @if (locationNotice()) {
          <div class="banner-success" style="margin-bottom:0.75rem;">{{ locationNotice() }}</div>
        }

        <!-- Smart Meal Period Tabs: Morning / Afternoon / Night -->
        <div class="meal-tabs" role="tablist" aria-label="Meal period filter">
          <button
            type="button"
            role="tab"
            class="meal-tab"
            [class.active]="mealTab() === 'all'"
            (click)="selectMealTab('all')"
          >
            🍽️ All Day
          </button>
          <button
            type="button"
            role="tab"
            class="meal-tab"
            [class.active]="mealTab() === 'breakfast'"
            (click)="selectMealTab('breakfast')"
          >
            🌅 Morning · Breakfast / Tiffin
          </button>
          <button
            type="button"
            role="tab"
            class="meal-tab"
            [class.active]="mealTab() === 'lunch'"
            (click)="selectMealTab('lunch')"
          >
            ☀️ Afternoon · Lunch
          </button>
          <button
            type="button"
            role="tab"
            class="meal-tab"
            [class.active]="mealTab() === 'dinner'"
            (click)="selectMealTab('dinner')"
          >
            🌙 Night · Dinner
          </button>
        </div>

        <!-- Meal-specific sub-chips -->
        @if (mealTab() !== 'all') {
          <div class="sub-chips" aria-label="Meal item quick filters">
            @for (item of activeMealSuggestions(); track item) {
              <button
                type="button"
                class="cuisine-chip"
                [class.active]="query.toLowerCase() === item.toLowerCase()"
                (click)="applyCuisineChip(item)"
              >
                {{ item }}
              </button>
            }
          </div>
        }

        <!-- Cuisine Categories -->
        <div class="cuisine-chips" role="group" aria-label="Cuisine quick filters">
          @for (c of cuisineChips; track c) {
            <button
              type="button"
              class="cuisine-chip"
              [class.active]="selectedCuisineChip() === c"
              (click)="applyCuisineChip(c)"
            >
              {{ c }}
            </button>
          }
        </div>

        <!-- Unified Filter & Sort Controls -->
        <div class="filter-bar">
          <select class="select" [(ngModel)]="city" (ngModelChange)="search()" aria-label="City">
            <option value="">All catalog cities</option>
            @for (c of cities; track c) {
              <option [value]="c">{{ c }}</option>
            }
          </select>
          <input
            class="input"
            type="text"
            placeholder="Search restaurant, tiffin, dosa, biryani..."
            [(ngModel)]="query"
            (keyup.enter)="search()"
          />
          <select class="select" [(ngModel)]="priceBand" (ngModelChange)="search()" aria-label="Budget range">
            <option [ngValue]="null">Any Budget</option>
            <option [ngValue]="1">Under ₹200 · Budget</option>
            <option [ngValue]="2">₹200–₹400 · Mid-range</option>
            <option [ngValue]="3">₹400–₹700 · Premium</option>
            <option [ngValue]="4">₹700+ · Fine Dining</option>
          </select>
          <select class="select" [(ngModel)]="sortBy" aria-label="Sort restaurants">
            <option value="recommended">Sort: Recommended</option>
            <option value="popular">Sort: Popular</option>
            <option value="rating">Sort: Rating (High → Low)</option>
            <option value="price_asc">Sort: Price (Low → High)</option>
            <option value="price_desc">Sort: Price (High → Low)</option>
            <option value="eta">Sort: Delivery Time</option>
          </select>
          <div class="toggle-group">
            <label class="toggle-pill" [class.active]="openOnly">
              <input type="checkbox" [(ngModel)]="openOnly" (ngModelChange)="search()" />
              <span>Open only</span>
            </label>
            <label class="toggle-pill" [class.active]="favouritesOnly">
              <input type="checkbox" [(ngModel)]="favouritesOnly" />
              <span>Favourites</span>
            </label>
          </div>
          <button type="button" class="btn btn-primary" (click)="search()">Search</button>
        </div>

        @if (errorMsg()) {
          <div class="banner-error" style="margin-top:0.75rem;">{{ errorMsg() }}</div>
        }

        @if (loadingRestaurants()) {
          <p class="muted" style="margin-top:0.85rem;">Loading restaurants...</p>
        } @else if (!visibleRestaurants().length) {
          <div class="empty-discover">
            <strong>
              {{
                favouritesOnly
                  ? 'No favourite restaurants saved yet.'
                  : 'No restaurants matched your current filters.'
              }}
            </strong>
            <p class="muted" style="margin:0.25rem 0 0.65rem;font-size:0.84rem;">
              {{
                favouritesOnly
                  ? 'Tap the heart icon on any restaurant card to save it here.'
                  : 'Try switching meal tabs, clearing keywords, or adjusting budget/city.'
              }}
            </p>
            <button type="button" class="btn btn-secondary btn-sm" (click)="resetFilters()">
              Reset All Filters
            </button>
          </div>
        } @else {
          <div class="rest-grid">
            @for (r of visibleRestaurants(); track r.id) {
              <div class="rest-card" [class.selected]="selectedMenu()?.restaurant?.id === r.id">
                <div class="rest-photo-wrap">
                  <img
                    class="rest-photo"
                    [src]="cuisineImg(r)"
                    [alt]="r.cuisine + ' at ' + r.name"
                    loading="lazy"
                    (click)="openMenu(r.id)"
                  />
                  <span class="rest-status-chip" [class.closed]="!r.is_open">
                    {{ r.is_open ? 'Available' : 'Closed' }}
                  </span>
                  <button
                    type="button"
                    class="fav-btn fav-overlay"
                    [class.active]="state.favouriteRestaurantIds().includes(r.id)"
                    [attr.aria-label]="'Toggle favourite ' + r.name"
                    [attr.aria-pressed]="state.favouriteRestaurantIds().includes(r.id)"
                    (click)="state.toggleFavouriteRestaurant(r.id)"
                  >
                    {{ state.favouriteRestaurantIds().includes(r.id) ? '♥' : '♡' }}
                  </button>
                </div>
                <div class="rest-body">
                  <div class="rest-top">
                    <button type="button" class="rest-open-btn" (click)="openMenu(r.id)">
                      <strong>{{ r.name }}</strong>
                    </button>
                    <span class="badge badge-veg">★ {{ r.rating }}</span>
                  </div>
                  <button type="button" class="rest-meta-btn" (click)="openMenu(r.id)">
                    <div class="muted" style="font-size:0.82rem;">
                      {{ r.cuisine }} · {{ r.city }} · {{ budgetLabel(r.price_band) }}
                    </div>
                    <div class="rest-card-foot">
                      <span class="muted" style="font-size:0.78rem;">
                        Hours {{ r.open_hours }}
                        @if (r.min_eta_minutes) {
                          · ~{{ r.min_eta_minutes }} min
                        }
                      </span>
                      <span class="view-menu-link">View Menu →</span>
                    </div>
                  </button>
                </div>
              </div>
            }
          </div>
        }
      </section>

      @if (loadingMenu()) {
        <section class="card"><p class="muted">Loading profile-filtered menu...</p></section>
      } @else if (selectedMenu(); as menu) {
        <section class="card">
          <div class="menu-header">
            <div>
              <h3 style="margin:0;font-size:1.15rem;">{{ menu.restaurant.name }} Menu</h3>
              <p class="muted" style="margin:0.2rem 0 0;font-size:0.84rem;">
                Automatically filtered by your profile diet and allergens.
                @if (mealTab() !== 'all') {
                  · Showing items prioritized for <strong>{{ mealTab() | titlecase }}</strong>.
                }
              </p>
            </div>
            <div class="menu-filters">
              <select class="select" [(ngModel)]="vegFilter" (ngModelChange)="openMenu(menu.restaurant.id)">
                <option value="">All eligible types</option>
                <option value="veg">veg</option>
                <option value="egg">egg</option>
                <option value="nonveg">nonveg</option>
              </select>
              <label class="toggle-pill" [class.active]="jainOnly">
                <input
                  type="checkbox"
                  [(ngModel)]="jainOnly"
                  (ngModelChange)="openMenu(menu.restaurant.id)"
                />
                <span>Jain only</span>
              </label>
            </div>
          </div>

          @if (cartNotice()) {
            <div class="banner-success" style="margin:0.65rem 0;display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;">
              <span>{{ cartNotice() }}</span>
              <button type="button" class="btn btn-primary btn-sm" (click)="openCart.emit()">
                Open My Cart →
              </button>
            </div>
          }
          @if (menuError()) {
            <div class="banner-error" style="margin:0.65rem 0;">{{ menuError() }}</div>
          }

          @if (!filteredMenuDishes(menu).length) {
            <p class="muted" style="margin-top:0.75rem;">
              No dishes on this menu satisfy your current dietary/allergen or meal-period filters.
            </p>
          } @else {
            <div class="dish-list">
              @for (dish of filteredMenuDishes(menu); track dish.id) {
                <div class="dish-row">
                  <img
                    class="dish-thumb"
                    [src]="dishImg(dish.name, menu.restaurant.cuisine)"
                    [alt]="dish.name"
                    width="82"
                    height="68"
                    loading="lazy"
                  />
                  <div style="flex:1;min-width:0;">
                    <div style="display:flex;align-items:center;gap:0.45rem;flex-wrap:wrap;">
                      <strong>{{ dish.name }}</strong>
                      <span
                        class="badge"
                        [class.badge-veg]="dish.veg_type === 'veg'"
                        [class.badge-egg]="dish.veg_type === 'egg'"
                        [class.badge-nonveg]="dish.veg_type === 'nonveg'"
                      >
                        {{ dish.veg_type }}
                      </span>
                      @if (dish.jain_friendly) {
                        <span class="badge badge-veg">Jain</span>
                      }
                      <span
                        class="badge"
                        [class.badge-veg]="menu.restaurant.is_open"
                        [class.badge-nonveg]="!menu.restaurant.is_open"
                      >
                        {{ menu.restaurant.is_open ? 'In Stock' : 'Currently Unavailable' }}
                      </span>
                    </div>
                    <div class="muted" style="font-size:0.8rem;margin-top:0.2rem;">
                      Spice {{ dish.spice_level }}/5 · Prep {{ dish.prep_minutes }}m · ★ {{ dish.rating }}
                      @if (dish.allergens.length) {
                        · Allergens: {{ dish.allergens.join(', ') }}
                      }
                    </div>
                    @if (expandedDishId() === dish.id) {
                      <div class="dish-detail-drawer" [id]="'dish-drawer-' + dish.id">
                        <span><strong>Dietary:</strong> {{ dish.veg_type }}{{ dish.jain_friendly ? ' · Jain-friendly' : '' }}</span>
                        <span><strong>Spice:</strong> {{ dish.spice_level }}/5</span>
                        <span><strong>Prep time:</strong> {{ dish.prep_minutes }} min</span>
                        <span><strong>Allergens:</strong> {{ dish.allergens.length ? dish.allergens.join(', ') : 'No tracked allergens' }}</span>
                        <span><strong>Nutrition note:</strong> Nutritional breakdown not provided by restaurant</span>
                      </div>
                    }
                  </div>
                  <div class="dish-actions">
                    <strong>{{ dish.price_paise | paiseToRupees }}</strong>
                    <button
                      type="button"
                      class="btn btn-secondary btn-sm"
                      [attr.aria-expanded]="expandedDishId() === dish.id"
                      [attr.aria-controls]="'dish-drawer-' + dish.id"
                      (click)="toggleDishDetails(dish.id)"
                    >
                      {{ expandedDishId() === dish.id ? 'Hide' : 'Details' }}
                    </button>
                    <button
                      type="button"
                      class="btn btn-primary btn-sm"
                      [disabled]="addingDishId() === dish.id || !menu.restaurant.is_open"
                      (click)="addToCart(dish.id)"
                    >
                      {{ addingDishId() === dish.id ? 'Adding...' : 'Add' }}
                    </button>
                  </div>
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
      .catalog-layout { display: flex; flex-direction: column; gap: 1rem; }
      .discover-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 0.75rem; flex-wrap: wrap; margin-bottom: 0.75rem; }
      .meal-tabs { display: flex; flex-wrap: wrap; gap: 0.45rem; padding: 0.35rem; border-radius: 14px; background: var(--surface-soft); border: 1px solid var(--border); margin-bottom: 0.65rem; }
      .meal-tab { border: none; background: transparent; color: var(--ink-muted); font-weight: 700; font-size: 0.82rem; padding: 0.45rem 0.85rem; border-radius: 10px; cursor: pointer; }
      .meal-tab.active { background: #fff; color: var(--accent-dark); box-shadow: 0 2px 8px rgba(91, 33, 182, 0.12); }
      .sub-chips, .cuisine-chips { display: flex; flex-wrap: wrap; gap: 0.4rem; margin-bottom: 0.65rem; }
      .cuisine-chip { border: 1px solid var(--border); background: var(--surface-soft); color: var(--ink); padding: 0.3rem 0.72rem; border-radius: 999px; font-size: 0.8rem; font-weight: 600; cursor: pointer; }
      .cuisine-chip.active { background: var(--accent-soft); border-color: var(--accent); color: var(--accent-dark); }
      .filter-bar { display: flex; flex-wrap: wrap; gap: 0.5rem; align-items: center; }
      .filter-bar .select { flex: 1 1 155px; min-width: 140px; }
      .filter-bar .input { flex: 2 1 200px; min-width: 170px; }
      .toggle-group { display: inline-flex; gap: 0.4rem; flex-wrap: wrap; }
      .toggle-pill { display: inline-flex; align-items: center; gap: 0.35rem; padding: 0.38rem 0.72rem; border-radius: 999px; border: 1px solid var(--border); background: #fff; font-size: 0.82rem; font-weight: 600; cursor: pointer; }
      .toggle-pill.active { background: var(--accent-soft); border-color: var(--accent); color: var(--accent-dark); }
      .empty-discover { margin-top: 0.9rem; padding: 1rem; border-radius: 14px; border: 1px dashed var(--border); background: var(--surface-soft); }
      .rest-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(248px, 1fr)); gap: 0.9rem; margin-top: 0.95rem; }
      .rest-card { display: flex; flex-direction: column; text-align: left; border: 1px solid var(--border); border-radius: 16px; background: var(--surface); overflow: hidden; transition: transform 0.15s ease, box-shadow 0.15s ease; }
      .rest-card:hover { transform: translateY(-2px); border-color: #c4b5fd; box-shadow: 0 12px 24px rgba(109, 40, 217, 0.1); }
      .rest-card.selected { border-color: var(--accent); background: var(--accent-soft); }
      .rest-photo-wrap { position: relative; height: 146px; overflow: hidden; }
      .rest-photo { width: 100%; height: 100%; object-fit: cover; display: block; cursor: pointer; }
      .rest-status-chip { position: absolute; top: 0.55rem; left: 0.55rem; background: rgba(220, 252, 231, 0.95); color: #166534; font-size: 0.72rem; font-weight: 700; padding: 0.18rem 0.55rem; border-radius: 999px; }
      .rest-status-chip.closed { background: rgba(254, 226, 226, 0.95); color: #991b1b; }
      .fav-btn { border: 1px solid var(--border); background: rgba(255, 255, 255, 0.94); color: var(--ink-muted); border-radius: 999px; width: 30px; height: 30px; display: inline-flex; align-items: center; justify-content: center; cursor: pointer; font-size: 0.92rem; }
      .fav-btn.active { color: #be123c; background: #ffe4e6; border-color: #fecdd3; }
      .fav-overlay { position: absolute; top: 0.5rem; right: 0.5rem; }
      .rest-body { padding: 0.75rem 0.85rem; display: flex; flex-direction: column; gap: 0.3rem; }
      .rest-top { display: flex; justify-content: space-between; align-items: center; gap: 0.4rem; }
      .rest-open-btn { background: none; border: 0; padding: 0; font: inherit; font-weight: 700; color: var(--ink); text-align: left; cursor: pointer; flex: 1; min-width: 0; }
      .rest-meta-btn { background: none; border: 0; padding: 0; font-family: inherit; text-align: left; cursor: pointer; }
      .rest-card-foot { display: flex; justify-content: space-between; align-items: center; gap: 0.4rem; margin-top: 0.35rem; }
      .view-menu-link { font-size: 0.78rem; font-weight: 700; color: var(--accent-dark); }
      .menu-header { display: flex; justify-content: space-between; align-items: flex-start; flex-wrap: wrap; gap: 0.75rem; }
      .menu-filters { display: flex; align-items: center; gap: 0.6rem; flex-wrap: wrap; }
      .dish-list { display: flex; flex-direction: column; gap: 0.65rem; margin-top: 0.85rem; }
      .dish-row { display: flex; justify-content: space-between; align-items: center; gap: 0.8rem; padding: 0.7rem; border: 1px solid var(--border); border-radius: 12px; }
      .dish-thumb { width: 82px; height: 68px; object-fit: cover; border-radius: 12px; border: 1px solid var(--border); flex-shrink: 0; }
      .dish-actions { display: flex; align-items: center; gap: 0.55rem; flex-shrink: 0; }
      .dish-detail-drawer { margin-top: 0.45rem; padding: 0.5rem 0.65rem; border-radius: 8px; background: var(--surface-soft); font-size: 0.8rem; display: flex; flex-wrap: wrap; gap: 0.65rem; }
      @media (max-width: 640px) {
        .dish-row { flex-wrap: wrap; }
        .dish-actions { width: 100%; justify-content: flex-end; }
      }
    `,
  ],
})
export class CatalogPageComponent implements OnInit {
  private readonly api = inject(ApiClientService);
  readonly state = inject(AppStateService);

  @Output() openCart = new EventEmitter<void>();

  readonly cities = ALLOWED_CITIES;
  readonly restaurants = signal<RestaurantSummary[]>([]);
  readonly selectedMenu = signal<MenuResponse | null>(null);
  readonly loadingRestaurants = signal(false);
  readonly loadingMenu = signal(false);
  readonly addingDishId = signal<string | null>(null);
  readonly expandedDishId = signal<string | null>(null);
  readonly errorMsg = signal<string | null>(null);
  readonly menuError = signal<string | null>(null);
  readonly cartNotice = signal<string | null>(null);
  readonly locating = signal(false);
  readonly locationNotice = signal<string | null>(null);
  readonly mealTab = signal<MealPeriodTab>('all');

  readonly cuisineChips = [
    'All',
    'South Indian',
    'North Indian',
    'Chinese',
    'Healthy',
    'Biryani',
    'Street Food',
  ];
  readonly selectedCuisineChip = signal<string>('All');

  city = '';
  query = '';
  priceBand: number | null = null;
  sortBy: 'recommended' | 'popular' | 'rating' | 'price_asc' | 'price_desc' | 'eta' = 'recommended';
  openOnly = true;
  favouritesOnly = false;
  vegFilter: VegType | '' = '';
  jainOnly = false;

  activeMealSuggestions(): string[] {
    if (this.mealTab() === 'breakfast') {
      return ['Idli', 'Dosa', 'Masala Dosa', 'Uttapam', 'Pongal', 'Upma', 'Vada', 'Poori', 'Pesarattu', 'Khichdi'];
    }
    if (this.mealTab() === 'lunch') {
      return ['Thali', 'Rice', 'Biryani', 'Fried Rice', 'Paneer', 'Dal', 'Chicken'];
    }
    if (this.mealTab() === 'dinner') {
      return ['Dosa', 'Roti', 'Parotta', 'Chapati', 'Paneer', 'Noodles', 'Biryani', 'Fried Rice'];
    }
    return [];
  }

  selectMealTab(tab: MealPeriodTab): void {
    this.mealTab.set(tab);
    this.query = '';
    this.selectedCuisineChip.set('All');
  }

  budgetLabel(band: number): string {
    if (band === 1) return 'Under ₹200';
    if (band === 2) return '₹200–₹400';
    if (band === 3) return '₹400–₹700';
    if (band === 4) return '₹700+';
    return 'Standard';
  }

  cuisineImg(r: RestaurantSummary): string {
    return resolveCuisineImage(r.cuisine, r.name);
  }

  dishImg(name: string, cuisine?: string): string {
    return resolveDishImage(name, cuisine);
  }

  applyCuisineChip(chip: string): void {
    this.selectedCuisineChip.set(chip);
    this.query = chip === 'All' ? '' : chip;
    void this.search();
  }

  resetFilters(): void {
    this.query = '';
    this.priceBand = null;
    this.openOnly = true;
    this.favouritesOnly = false;
    this.mealTab.set('all');
    this.selectedCuisineChip.set('All');
    this.sortBy = 'recommended';
    void this.search();
  }

  visibleRestaurants(): RestaurantSummary[] {
    let list = [...this.restaurants()];
    if (this.favouritesOnly) {
      const favs = this.state.favouriteRestaurantIds();
      list = list.filter((r) => favs.includes(r.id));
    }
    if (this.sortBy === 'rating' || this.sortBy === 'popular') {
      list.sort((a, b) => b.rating - a.rating);
    } else if (this.sortBy === 'price_asc') {
      list.sort((a, b) => a.price_band - b.price_band || b.rating - a.rating);
    } else if (this.sortBy === 'price_desc') {
      list.sort((a, b) => b.price_band - a.price_band || b.rating - a.rating);
    } else if (this.sortBy === 'eta') {
      list.sort((a, b) => (a.min_eta_minutes ?? 999) - (b.min_eta_minutes ?? 999));
    }
    return list;
  }

  filteredMenuDishes(menu: MenuResponse) {
    const tab = this.mealTab();
    if (tab === 'all') return menu.dishes;
    const kw =
      tab === 'breakfast'
        ? BREAKFAST_TIFFIN_KEYWORDS
        : tab === 'lunch'
          ? LUNCH_KEYWORDS
          : DINNER_KEYWORDS;
    const matched = menu.dishes.filter((d) =>
      kw.some((k) => d.name.toLowerCase().includes(k)),
    );
    return matched.length ? matched : menu.dishes;
  }

  async ngOnInit(): Promise<void> {
    const prof = this.state.profile();
    if (prof?.default_city && ALLOWED_CITIES.includes(prof.default_city as (typeof ALLOWED_CITIES)[number])) {
      this.city = prof.default_city;
    }
    const globalQ = this.state.globalSearchQuery();
    if (globalQ) {
      this.query = globalQ;
    }
    await this.search();
  }

  detectLiveLocation(): void {
    this.errorMsg.set(null);
    this.locationNotice.set(null);
    if (typeof navigator === 'undefined' || !navigator.geolocation) {
      this.errorMsg.set('Browser geolocation is unavailable. Please select a city manually.');
      return;
    }
    this.locating.set(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const lat = pos.coords.latitude;
        const lng = pos.coords.longitude;
        let nearest = INDIA_CITIES[0];
        let bestDist = Infinity;
        for (const c of INDIA_CITIES) {
          if (!c.catalogSupported) continue;
          const loc = c.localities[0];
          const d = Math.hypot(loc.lat - lat, loc.lng - lng);
          if (d < bestDist) {
            bestDist = d;
            nearest = c;
          }
        }
        this.city = nearest.name;
        this.locating.set(false);
        this.locationNotice.set(`Live location matched nearest catalog city: ${nearest.name}.`);
        void this.search();
      },
      () => {
        this.locating.set(false);
        this.errorMsg.set('Location permission denied. Please choose your city manually.');
      },
      { timeout: 8000 },
    );
  }

  toggleDishDetails(dishId: string): void {
    this.expandedDishId.set(this.expandedDishId() === dishId ? null : dishId);
  }

  async search(): Promise<void> {
    this.loadingRestaurants.set(true);
    this.errorMsg.set(null);
    this.state.setBuddyState('searching', 'Finding open restaurants for you...');
    try {
      const prof = this.state.profile();
      const res = await firstValueFrom(
        this.api.searchRestaurants({
          city: this.city || undefined,
          query: this.query.trim() || undefined,
          is_open: this.openOnly,
          price_band: this.priceBand ?? undefined,
          delivery_lat: prof?.default_lat ?? undefined,
          delivery_lng: prof?.default_lng ?? undefined,
          limit: 24,
        }),
      );
      this.restaurants.set(res.items);
      this.state.setBuddyState('idle');
    } catch (err) {
      this.errorMsg.set(this.state.extractError(err));
      this.state.setBuddyState('idle');
    } finally {
      this.loadingRestaurants.set(false);
    }
  }

  async openMenu(restaurantId: string): Promise<void> {
    this.loadingMenu.set(true);
    this.menuError.set(null);
    this.cartNotice.set(null);
    this.expandedDishId.set(null);
    try {
      const menu = await firstValueFrom(
        this.api.getMenu(restaurantId, {
          veg_type: this.vegFilter || undefined,
          jain_friendly: this.jainOnly ? true : undefined,
        }),
      );
      this.selectedMenu.set(menu);
    } catch (err) {
      this.menuError.set(this.state.extractError(err));
    } finally {
      this.loadingMenu.set(false);
    }
  }

  async addToCart(dishId: string): Promise<void> {
    this.addingDishId.set(dishId);
    this.menuError.set(null);
    this.cartNotice.set(null);
    try {
      const cart = await firstValueFrom(this.api.addToCart(dishId, 1));
      this.state.applyCartUpdate(cart);
      this.cartNotice.set('Added to cart. Profile safety checks passed.');
      this.state.setBuddyState('success', 'Added to your cart!', 3000);
    } catch (err) {
      this.menuError.set(this.state.extractError(err));
      this.state.setBuddyState('idle');
    } finally {
      this.addingDishId.set(null);
    }
  }
}
