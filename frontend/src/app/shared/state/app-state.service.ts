import { Injectable, computed, inject, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { ApiClientService } from '../../core/api/api-client.service';
import {
  CartOut,
  ConversationSummaryOut,
  OrderOut,
  OrderPreviewResponse,
  ProfileCreateOrUpdate,
  ProfileOut,
} from '../../core/models/api.models';
import { PET_BY_ID, PetId, PetState, isValidPetId } from '../models/pet-catalog';

export type BuddyState = PetState;
export type FoodGoal = 'Eat Healthy' | 'High Protein' | 'More Energy' | 'Stay in Budget';

export interface MealLogEntry {
  id: string;
  name: string;
  calories: number;
  proteinG: number;
  carbsG: number;
  fatG: number;
  loggedAt: string;
}

const SELECTED_PET_STORAGE_KEY = 'twiggy_genie_selected_pet_v1';
const FAV_RESTAURANTS_KEY = 'twiggy_genie_fav_restaurants_v1';
const MEAL_LOGS_KEY = 'twiggy_genie_meal_logs_v1';
const FOOD_GOAL_KEY = 'twiggy_genie_food_goal_v1';

function loadJsonStorage<T>(key: string, fallback: T): T {
  try {
    if (typeof localStorage !== 'undefined') {
      const raw = localStorage.getItem(key);
      if (raw) return JSON.parse(raw) as T;
    }
  } catch {
    // Ignore storage errors
  }
  return fallback;
}

function saveJsonStorage(key: string, value: unknown): void {
  try {
    if (typeof localStorage !== 'undefined') {
      localStorage.setItem(key, JSON.stringify(value));
    }
  } catch {
    // Ignore storage errors
  }
}

function loadPersistedPetId(): PetId {
  try {
    if (typeof localStorage !== 'undefined') {
      const raw = localStorage.getItem(SELECTED_PET_STORAGE_KEY);
      if (isValidPetId(raw)) return raw;
    }
  } catch {
    // Ignore storage access errors in restricted environments
  }
  return 'buddy';
}

const BUDDY_DEFAULT_CAPTIONS: Record<BuddyState, string> = {
  idle: 'Ready to help you order safely!',
  listening: 'Listening to your cravings...',
  typing: 'Drafting your reply...',
  thinking: 'Checking guardrails & totals...',
  searching: 'Searching menus for safe picks...',
  success: 'Done! Everything looks good.',
  'order-placed': 'Woohoo! Order placed!',
  sleeping: 'Taking a quick nap until you return...',
};

@Injectable({ providedIn: 'root' })
export class AppStateService {
  private readonly api = inject(ApiClientService);

  readonly profile = signal<ProfileOut | null>(null);
  readonly cart = signal<CartOut | null>(null);
  readonly orders = signal<OrderOut[]>([]);
  readonly conversations = signal<ConversationSummaryOut[]>([]);
  readonly activeSessionId = signal<string | null>(null);
  readonly pendingPreview = signal<OrderPreviewResponse | null>(null);
  readonly latestPlacedOrder = signal<OrderOut | null>(null);
  readonly globalError = signal<string | null>(null);
  readonly selectedPetId = signal<PetId>(loadPersistedPetId());
  readonly selectedPet = computed(() => PET_BY_ID[this.selectedPetId()]);
  readonly buddyState = signal<BuddyState>('idle');
  readonly buddyCaption = signal<string>(BUDDY_DEFAULT_CAPTIONS.idle);
  readonly favouriteRestaurantIds = signal<string[]>(
    loadJsonStorage<string[]>(FAV_RESTAURANTS_KEY, []),
  );
  readonly foodGoal = signal<FoodGoal>(
    loadJsonStorage<FoodGoal>(FOOD_GOAL_KEY, 'Eat Healthy'),
  );
  readonly dailyCalorieTarget = signal<number>(2200);
  readonly mealLogs = signal<MealLogEntry[]>(
    loadJsonStorage<MealLogEntry[]>(MEAL_LOGS_KEY, []),
  );
  readonly globalSearchQuery = signal<string>('');
  readonly dailyNutritionTotals = computed(() => {
    const today = new Date().toISOString().slice(0, 10);
    const todaysMeals = this.mealLogs().filter((m) => m.loggedAt.slice(0, 10) === today);
    return todaysMeals.reduce(
      (acc, m) => ({
        calories: acc.calories + m.calories,
        proteinG: acc.proteinG + m.proteinG,
        carbsG: acc.carbsG + m.carbsG,
        fatG: acc.fatG + m.fatG,
      }),
      { calories: 0, proteinG: 0, carbsG: 0, fatG: 0 },
    );
  });
  private buddyResetTimer: ReturnType<typeof setTimeout> | null = null;
  private buddySleepTimer: ReturnType<typeof setTimeout> | null = null;

  setFoodGoal(goal: FoodGoal): void {
    this.foodGoal.set(goal);
    saveJsonStorage(FOOD_GOAL_KEY, goal);
  }

  toggleFavouriteRestaurant(restaurantId: string): void {
    const current = this.favouriteRestaurantIds();
    const next = current.includes(restaurantId)
      ? current.filter((id) => id !== restaurantId)
      : [...current, restaurantId];
    this.favouriteRestaurantIds.set(next);
    saveJsonStorage(FAV_RESTAURANTS_KEY, next);
  }

  logMeal(entry: Omit<MealLogEntry, 'id' | 'loggedAt'>): void {
    const next: MealLogEntry = {
      ...entry,
      id: `meal-${Date.now()}-${Math.random().toString(16).slice(2, 6)}`,
      loggedAt: new Date().toISOString(),
    };
    const updated = [next, ...this.mealLogs()].slice(0, 50);
    this.mealLogs.set(updated);
    saveJsonStorage(MEAL_LOGS_KEY, updated);
  }

  removeMealLog(id: string): void {
    const updated = this.mealLogs().filter((m) => m.id !== id);
    this.mealLogs.set(updated);
    saveJsonStorage(MEAL_LOGS_KEY, updated);
  }

  selectPet(petId: PetId): void {
    if (!isValidPetId(petId)) return;
    this.selectedPetId.set(petId);
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(SELECTED_PET_STORAGE_KEY, petId);
      }
    } catch {
      // Ignore storage access errors
    }
  }

  setPetState(state: PetState, caption?: string, autoResetMs = 0): void {
    this.setBuddyState(state, caption, autoResetMs);
  }

  setBuddyState(state: BuddyState, caption?: string, autoResetMs = 0): void {
    if (this.buddyResetTimer) {
      clearTimeout(this.buddyResetTimer);
      this.buddyResetTimer = null;
    }
    if (this.buddySleepTimer) {
      clearTimeout(this.buddySleepTimer);
      this.buddySleepTimer = null;
    }
    this.buddyState.set(state);
    this.buddyCaption.set(caption ?? BUDDY_DEFAULT_CAPTIONS[state]);

    if (autoResetMs > 0) {
      this.buddyResetTimer = setTimeout(() => {
        this.buddyState.set('idle');
        this.buddyCaption.set(BUDDY_DEFAULT_CAPTIONS.idle);
        // L-1: Re-arm sleep timer after auto-reset returns to idle
        this.buddySleepTimer = setTimeout(() => {
          if (this.buddyState() === 'idle') {
            this.buddyState.set('sleeping');
            this.buddyCaption.set(BUDDY_DEFAULT_CAPTIONS.sleeping);
          }
        }, 90_000);
      }, autoResetMs);
    } else if (state === 'idle') {
      this.buddySleepTimer = setTimeout(() => {
        if (this.buddyState() === 'idle') {
          this.buddyState.set('sleeping');
          this.buddyCaption.set(BUDDY_DEFAULT_CAPTIONS.sleeping);
        }
      }, 90_000);
    }
  }

  resetAll(): void {
    if (this.buddyResetTimer) clearTimeout(this.buddyResetTimer);
    if (this.buddySleepTimer) clearTimeout(this.buddySleepTimer);
    this.buddyResetTimer = null;
    this.buddySleepTimer = null;
    this.profile.set(null);
    this.cart.set(null);
    this.orders.set([]);
    this.conversations.set([]);
    this.activeSessionId.set(null);
    this.pendingPreview.set(null);
    this.latestPlacedOrder.set(null);
    this.globalError.set(null);
    this.buddyState.set('idle');
    this.buddyCaption.set(BUDDY_DEFAULT_CAPTIONS.idle);
  }

  async refreshBootstrap(): Promise<void> {
    await Promise.all([
      this.refreshProfile(),
      this.refreshCart(),
      this.refreshOrders(),
      this.refreshConversations(),
    ]);
  }

  async refreshProfile(): Promise<ProfileOut | null> {
    try {
      const p = await firstValueFrom(this.api.getProfile());
      this.profile.set(p);
      return p;
    } catch (err) {
      this.globalError.set(this.extractError(err));
      return null;
    }
  }

  async updateProfile(payload: ProfileCreateOrUpdate): Promise<ProfileOut> {
    const updated = await firstValueFrom(this.api.updateProfile(payload));
    this.profile.set(updated);
    return updated;
  }

  applyCartUpdate(nextCart: CartOut | null, options: { preservePreview?: boolean } = {}): void {
    const prevCart = this.cart();
    const pending = this.pendingPreview();
    this.cart.set(nextCart);

    if (options.preservePreview || !pending) {
      return;
    }
    if (
      nextCart === null ||
      nextCart.items.length === 0 ||
      nextCart.version !== pending.cart_version ||
      (prevCart !== null && prevCart.version !== nextCart.version)
    ) {
      this.pendingPreview.set(null);
    }
  }

  async refreshCart(options: { preservePreview?: boolean } = {}): Promise<CartOut | null> {
    try {
      const c = await firstValueFrom(this.api.getCart());
      this.applyCartUpdate(c, options);
      return c;
    } catch {
      return null;
    }
  }

  async refreshOrders(): Promise<OrderOut[]> {
    try {
      const res = await firstValueFrom(this.api.listOrders());
      this.orders.set(res.items);
      return res.items;
    } catch {
      return [];
    }
  }

  async refreshConversations(): Promise<ConversationSummaryOut[]> {
    try {
      const res = await firstValueFrom(this.api.listConversations(25, 0));
      this.conversations.set(res.items);
      return res.items;
    } catch {
      return [];
    }
  }

  extractError(err: unknown): string {
    if (err && typeof err === 'object') {
      const anyErr = err as { error?: { detail?: unknown }; message?: string };
      const detail = anyErr.error?.detail;
      if (typeof detail === 'string') return detail;
      if (Array.isArray(detail) && detail.length > 0) {
        const first = detail[0] as { msg?: string };
        if (first?.msg) return first.msg;
      }
      if (anyErr.message) return anyErr.message;
    }
    return 'Request failed. Please try again.';
  }
}
