import { Injectable, inject, signal } from '@angular/core';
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

  resetAll(): void {
    this.profile.set(null);
    this.cart.set(null);
    this.orders.set([]);
    this.conversations.set([]);
    this.activeSessionId.set(null);
    this.pendingPreview.set(null);
    this.latestPlacedOrder.set(null);
    this.globalError.set(null);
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
