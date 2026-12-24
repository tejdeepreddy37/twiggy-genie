import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import {
  AuthTokenResponse,
  CancelOrderResponse,
  CartOut,
  ChatResponse,
  ClearCartResponse,
  ConversationDetailResponse,
  ConversationListResponse,
  ConversationSessionOut,
  HighValueAckResponse,
  LoginRequest,
  MenuResponse,
  OrderListResponse,
  OrderOut,
  OrderPreviewResponse,
  ProfileCreateOrUpdate,
  ProfileOut,
  RestaurantListResponse,
  SignupRequest,
  VegType,
} from '../models/api.models';

export interface RestaurantSearchFilters {
  city?: string;
  cuisine?: string;
  query?: string;
  is_open?: boolean;
  price_band?: number;
  max_eta?: number;
  delivery_lat?: number;
  delivery_lng?: number;
  limit?: number;
}

export interface MenuFilters {
  veg_type?: VegType;
  jain_friendly?: boolean;
  max_spice?: number;
  exclude_allergens?: string[];
}

@Injectable({ providedIn: 'root' })
export class ApiClientService {
  private readonly http = inject(HttpClient);

  register(payload: SignupRequest): Observable<AuthTokenResponse> {
    return this.http.post<AuthTokenResponse>('/auth/register', payload);
  }

  login(payload: LoginRequest): Observable<AuthTokenResponse> {
    return this.http.post<AuthTokenResponse>('/auth/login', payload);
  }

  logout(): Observable<{ logged_out: boolean }> {
    return this.http.post<{ logged_out: boolean }>('/auth/logout', {});
  }

  getProfile(): Observable<ProfileOut> {
    return this.http.get<ProfileOut>('/profile');
  }

  updateProfile(payload: ProfileCreateOrUpdate): Observable<ProfileOut> {
    return this.http.patch<ProfileOut>('/profile', payload);
  }

  searchRestaurants(filters: RestaurantSearchFilters = {}): Observable<RestaurantListResponse> {
    let params = new HttpParams();
    for (const [key, value] of Object.entries(filters)) {
      if (value !== undefined && value !== null && value !== '') {
        params = params.set(key, String(value));
      }
    }
    return this.http.get<RestaurantListResponse>('/api/v1/restaurants', { params });
  }

  getMenu(restaurantId: string, filters: MenuFilters = {}): Observable<MenuResponse> {
    let params = new HttpParams().set('apply_profile_filters', 'true');
    if (filters.veg_type) params = params.set('veg_type', filters.veg_type);
    if (filters.jain_friendly !== undefined) {
      params = params.set('jain_friendly', String(filters.jain_friendly));
    }
    if (filters.max_spice !== undefined) {
      params = params.set('max_spice', String(filters.max_spice));
    }
    for (const alg of filters.exclude_allergens ?? []) {
      params = params.append('exclude_allergens', alg);
    }
    return this.http.get<MenuResponse>(`/api/v1/restaurants/${restaurantId}/menu`, { params });
  }

  getCart(): Observable<CartOut> {
    return this.http.get<CartOut>('/api/v1/cart');
  }

  addToCart(dishId: string, quantity: number): Observable<CartOut> {
    return this.http.post<CartOut>('/api/v1/cart/items', { dish_id: dishId, quantity });
  }

  updateCartItem(dishId: string, quantity: number): Observable<CartOut> {
    return this.http.patch<CartOut>(`/api/v1/cart/items/${dishId}`, { quantity });
  }

  removeCartItem(dishId: string): Observable<CartOut> {
    return this.http.delete<CartOut>(`/api/v1/cart/items/${dishId}`);
  }

  clearCart(): Observable<ClearCartResponse> {
    return this.http.delete<ClearCartResponse>('/api/v1/cart');
  }

  previewOrder(payload?: {
    delivery_address?: string;
    delivery_lat?: number;
    delivery_lng?: number;
  }): Observable<OrderPreviewResponse> {
    return this.http.post<OrderPreviewResponse>('/api/v1/orders/preview', payload ?? {});
  }

  acknowledgeHighValue(confirmationToken: string): Observable<HighValueAckResponse> {
    return this.http.post<HighValueAckResponse>(
      `/api/v1/order-confirmations/${encodeURIComponent(confirmationToken)}/acknowledge-high-value`,
      {},
    );
  }

  placeOrder(confirmationToken: string, idempotencyKey: string): Observable<OrderOut> {
    return this.http.post<OrderOut>('/api/v1/orders', {
      confirmation_token: confirmationToken,
      idempotency_key: idempotencyKey,
    });
  }

  listOrders(): Observable<OrderListResponse> {
    return this.http.get<OrderListResponse>('/api/v1/orders');
  }

  trackOrder(orderId: string): Observable<OrderOut> {
    return this.http.get<OrderOut>(`/api/v1/orders/${encodeURIComponent(orderId)}`);
  }

  cancelOrder(orderId: string): Observable<CancelOrderResponse> {
    return this.http.post<CancelOrderResponse>(
      `/api/v1/orders/${encodeURIComponent(orderId)}/cancel`,
      {},
    );
  }

  createConversation(): Observable<ConversationSessionOut> {
    return this.http.post<ConversationSessionOut>('/api/v1/conversations', {});
  }

  listConversations(limit = 20, offset = 0): Observable<ConversationListResponse> {
    const params = new HttpParams().set('limit', String(limit)).set('offset', String(offset));
    return this.http.get<ConversationListResponse>('/api/v1/conversations', { params });
  }

  getConversation(sessionId: string, limit = 50, offset = 0): Observable<ConversationDetailResponse> {
    const params = new HttpParams().set('limit', String(limit)).set('offset', String(offset));
    return this.http.get<ConversationDetailResponse>(
      `/api/v1/conversations/${encodeURIComponent(sessionId)}`,
      { params },
    );
  }

  sendChatMessage(payload: {
    session_id?: string | null;
    message: string;
    client_message_id?: string | null;
  }): Observable<ChatResponse> {
    const body: Record<string, string> = { message: payload.message };
    if (payload.session_id) body['session_id'] = payload.session_id;
    if (payload.client_message_id) body['client_message_id'] = payload.client_message_id;
    return this.http.post<ChatResponse>('/api/v1/chat', body);
  }
}
