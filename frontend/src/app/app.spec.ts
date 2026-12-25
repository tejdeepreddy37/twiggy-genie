import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { ComponentRef } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { OrderPreviewResponse } from './core/models/api.models';
import { GenieChatComponent } from './features/genie-chat/genie-chat.component';
import { CartPanelComponent } from './features/cart/cart-panel.component';
import { CatalogPageComponent } from './features/catalog/catalog.component';
import { ConfirmationModalComponent } from './shared/components/confirmation-modal.component';
import { AuthPageComponent } from './features/auth/auth-page.component';
import { PaiseToRupeesPipe } from './shared/pipes/paise-to-rupees.pipe';
import { AppStateService } from './shared/state/app-state.service';

function makePreview(overrides: Partial<OrderPreviewResponse> = {}): OrderPreviewResponse {
  return {
    confirmation_token: 'tok_test_123',
    snapshot_hash: 'a'.repeat(64),
    cart_version: 2,
    profile_version: 1,
    session_id: '11111111-1111-1111-1111-111111111111',
    session_version: 1,
    effective_restrictions: { diet: 'veg', allergens: [], max_budget_paise: 500000 },
    restaurant: { id: 'R001', name: 'Green Leaf', city: 'Bengaluru', is_open: true },
    items: [
      {
        dish_id: 'D0001',
        name: 'Masala Dosa',
        quantity: 1,
        unit_price_paise: 250000,
        line_total_paise: 250000,
        prep_minutes: 15,
      },
    ],
    total_paise: 250000,
    delivery_address: '12 MG Road',
    delivery_lat: 12.9716,
    delivery_lng: 77.5946,
    eta: { distance_km: 1.5, prep_minutes: 15, travel_minutes: 5, eta_minutes: 20 },
    requires_high_value_ack: true,
    expires_at: '2026-12-23T19:00:00Z',
    ...overrides,
  };
}

describe('Twiggy Genie Frontend', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [
        ConfirmationModalComponent,
        GenieChatComponent,
        CartPanelComponent,
        CatalogPageComponent,
        AuthPageComponent,
      ],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
  });

  it('formats integer paise into ₹ cleanly', () => {
    const pipe = new PaiseToRupeesPipe();
    expect(pipe.transform(25000)).toBe('₹250.00');
    expect(pipe.transform(0)).toBe('₹0.00');
    expect(pipe.transform(null)).toBe('—');
  });

  it('requires server high-value acknowledgement before enabling place order above ₹2,000', async () => {
    const httpMock = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(ConfirmationModalComponent);
    const ref: ComponentRef<ConfirmationModalComponent> = fixture.componentRef;
    ref.setInput('preview', makePreview({ requires_high_value_ack: true, total_paise: 250000 }));
    fixture.detectChanges();

    const el = fixture.nativeElement as HTMLElement;
    const buttons = () => Array.from(el.querySelectorAll('button'));
    const placeBtn = () => buttons().find((b) => b.textContent?.includes('Step 2: Confirm & Place Order'))!;
    const ackBtn = () => buttons().find((b) => b.textContent?.includes('Step 1: Explicitly Acknowledge'))!;

    expect(placeBtn().disabled).toBe(true);
    expect(ackBtn().disabled).toBe(false);

    ackBtn().click();
    fixture.detectChanges();

    const ackReq = httpMock.expectOne('/api/v1/order-confirmations/tok_test_123/acknowledge-high-value');
    expect(ackReq.request.method).toBe('POST');
    ackReq.flush({
      confirmation_token: 'tok_test_123',
      snapshot_hash: 'a'.repeat(64),
      acknowledged: true,
      high_value_ack_granted_at: '2026-12-23T18:30:00Z',
    });

    await fixture.whenStable();
    fixture.detectChanges();

    expect(placeBtn().disabled).toBe(false);
    httpMock.verify();
  });

  it('sends chat turns with client_message_id and reuses same ID on retry after failure', async () => {
    const httpMock = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(GenieChatComponent);
    fixture.detectChanges();

    const comp = fixture.componentInstance;
    comp.draft = 'Search veg dosas';
    const sendPromise = comp.send();

    const req1 = httpMock.expectOne('/api/v1/chat');
    const firstClientId = req1.request.body.client_message_id;
    expect(typeof firstClientId).toBe('string');
    req1.flush({ detail: 'Temporary network glitch' }, { status: 503, statusText: 'Service Unavailable' });
    await sendPromise;
    fixture.detectChanges();

    expect(comp.failedDraft()?.clientMessageId).toBe(firstClientId);

    const retryPromise = comp.retryLastFailed();
    const req2 = httpMock.expectOne('/api/v1/chat');
    expect(req2.request.body.client_message_id).toBe(firstClientId);
    req2.flush({
      api_version: 'v1',
      session_id: '22222222-2222-2222-2222-222222222222',
      session_version: 1,
      user_message_id: '33333333-3333-3333-3333-333333333333',
      assistant_message_id: '44444444-4444-4444-4444-444444444444',
      sequence_no: 2,
      reply: 'Found Green Leaf restaurant.',
      tool_actions: [{ tool_name: 'search_restaurants', status: 'ok', summary: 'Found 1 restaurant(s)' }],
      preview: null,
      cart: null,
      usage: { input_tokens: 15, output_tokens: 8 },
      effective_restrictions: { diet: 'veg', allergens: [], max_budget_paise: 50000 },
      deduplicated: false,
    });

    // Allow async continuation after sendChatMessage resolves to enqueue refreshCart + Promise.all
    await Promise.resolve();
    await Promise.resolve();

    httpMock.expectOne('/api/v1/cart').flush({
      cart_id: '55555555-5555-5555-5555-555555555555',
      version: 1,
      restaurant_id: null,
      restaurant: null,
      items: [],
      total_paise: 0,
    });
    await Promise.resolve();
    await Promise.resolve();

    httpMock.expectOne('/api/v1/conversations?limit=25&offset=0').flush({
      items: [],
      total: 0,
      limit: 25,
      offset: 0,
      has_more: false,
    });
    await Promise.resolve();
    await Promise.resolve();

    httpMock
      .expectOne('/api/v1/conversations/22222222-2222-2222-2222-222222222222?limit=50&offset=0')
      .flush({
        session: {
          id: '22222222-2222-2222-2222-222222222222',
          user_id: '66666666-6666-6666-6666-666666666666',
          effective_diet: null,
          extra_allergens: [],
          max_budget_paise: null,
          version: 1,
          expires_at: '2026-12-23T20:30:00Z',
          updated_at: '2026-12-23T18:30:00Z',
        },
        effective_restrictions: { diet: 'veg', allergens: [], max_budget_paise: 50000 },
        messages: [
          {
            id: '33333333-3333-3333-3333-333333333333',
            session_id: '22222222-2222-2222-2222-222222222222',
            sequence_no: 1,
            role: 'user',
            content: 'Search veg dosas',
            client_message_id: firstClientId,
            created_at: '2026-12-23T18:30:00Z',
          },
          {
            id: '44444444-4444-4444-4444-444444444444',
            session_id: '22222222-2222-2222-2222-222222222222',
            sequence_no: 2,
            role: 'assistant',
            content: 'Found Green Leaf restaurant.',
            client_message_id: null,
            created_at: '2026-12-23T18:30:01Z',
          },
        ],
        total_messages: 2,
        limit: 50,
        offset: 0,
        has_more: false,
      });
    httpMock.expectOne('/api/v1/orders').flush({ items: [], total: 0 });

    await retryPromise;
    fixture.detectChanges();

    expect(comp.latestTrace()?.toolActions[0].tool_name).toBe('search_restaurants');
    expect(comp.messages().length).toBe(2);
    httpMock.verify();
  });

  it('clears pendingPreview when place_order succeeds via Genie Chat', async () => {
    const httpMock = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(GenieChatComponent);
    const comp = fixture.componentInstance;
    comp.state.pendingPreview.set(makePreview({ requires_high_value_ack: false, total_paise: 30000 }));
    comp.draft = 'Yes, confirm my order';
    fixture.detectChanges();

    const p = comp.send();
    httpMock.expectOne('/api/v1/chat').flush({
      api_version: 'v1',
      session_id: '22222222-2222-2222-2222-222222222222',
      session_version: 1,
      user_message_id: '33333333-3333-3333-3333-333333333333',
      assistant_message_id: '44444444-4444-4444-4444-444444444444',
      sequence_no: 2,
      reply: 'Order placed!',
      tool_actions: [{ tool_name: 'place_order', status: 'ok', summary: 'Order ORD-1 PLACED' }],
      preview: null,
      cart: null,
      usage: { input_tokens: 10, output_tokens: 5 },
      effective_restrictions: { diet: 'veg', allergens: [], max_budget_paise: 50000 },
      deduplicated: false,
    });
    await Promise.resolve();
    await Promise.resolve();
    httpMock.expectOne('/api/v1/cart').flush({
      cart_id: '55555555-5555-5555-5555-555555555555',
      version: 2,
      restaurant_id: null,
      restaurant: null,
      items: [],
      total_paise: 0,
    });
    await Promise.resolve();
    await Promise.resolve();
    httpMock.expectOne('/api/v1/conversations?limit=25&offset=0').flush({
      items: [],
      total: 0,
      limit: 25,
      offset: 0,
      has_more: false,
    });
    await Promise.resolve();
    await Promise.resolve();
    httpMock
      .expectOne('/api/v1/conversations/22222222-2222-2222-2222-222222222222?limit=50&offset=0')
      .flush({
        session: {
          id: '22222222-2222-2222-2222-222222222222',
          user_id: '66666666-6666-6666-6666-666666666666',
          effective_diet: null,
          extra_allergens: [],
          max_budget_paise: null,
          version: 1,
          expires_at: '2026-12-23T20:30:00Z',
          updated_at: '2026-12-23T18:30:00Z',
        },
        effective_restrictions: { diet: 'veg', allergens: [], max_budget_paise: 50000 },
        messages: [],
        total_messages: 0,
        limit: 50,
        offset: 0,
        has_more: false,
      });
    httpMock.expectOne('/api/v1/orders').flush({ items: [], total: 0 });
    await p;

    expect(comp.state.pendingPreview()).toBeNull();
    httpMock.verify();
  });

  it('invalidates pendingPreview on cart edits, clearCart, addToCart, and session switching', async () => {
    const httpMock = TestBed.inject(HttpTestingController);
    const cartFixture = TestBed.createComponent(CartPanelComponent);
    const cartComp = cartFixture.componentInstance;
    cartComp.state.pendingPreview.set(makePreview({ cart_version: 2 }));

    const qtyPromise = cartComp.setQuantity('D0001', 2);
    httpMock.expectOne('/api/v1/cart/items/D0001').flush({
      cart_id: '55555555-5555-5555-5555-555555555555',
      version: 3,
      restaurant_id: 'R001',
      restaurant: { id: 'R001', name: 'Green Leaf', city: 'Bengaluru', is_open: true },
      items: [],
      total_paise: 50000,
    });
    await qtyPromise;
    expect(cartComp.state.pendingPreview()).toBeNull();

    // CartPanelComponent.clearCart() invalidates preview and refreshes cart
    cartComp.state.pendingPreview.set(makePreview({ cart_version: 3 }));
    const clearPromise = cartComp.clearCart();
    httpMock.expectOne('/api/v1/cart').flush({
      cart_id: '55555555-5555-5555-5555-555555555555',
      version: 4,
      cleared: true,
    });
    await Promise.resolve();
    await Promise.resolve();
    httpMock.expectOne('/api/v1/cart').flush({
      cart_id: '55555555-5555-5555-5555-555555555555',
      version: 4,
      restaurant_id: null,
      restaurant: null,
      items: [],
      total_paise: 0,
    });
    await clearPromise;
    expect(cartComp.state.pendingPreview()).toBeNull();

    // Catalog addToCart invalidates preview
    const appState = TestBed.inject(AppStateService);
    const catFixture = TestBed.createComponent(CatalogPageComponent);
    const catComp = catFixture.componentInstance;
    appState.pendingPreview.set(makePreview({ cart_version: 4 }));
    const addPromise = catComp.addToCart('D0001');
    httpMock.expectOne('/api/v1/cart/items').flush({
      cart_id: '55555555-5555-5555-5555-555555555555',
      version: 5,
      restaurant_id: 'R001',
      restaurant: { id: 'R001', name: 'Green Leaf', city: 'Bengaluru', is_open: true },
      items: [],
      total_paise: 75000,
    });
    await addPromise;
    expect(appState.pendingPreview()).toBeNull();

    // Session switching via selectSession and New Chat clear preview
    const chatFixture = TestBed.createComponent(GenieChatComponent);
    const chatComp = chatFixture.componentInstance;
    chatComp.state.pendingPreview.set(makePreview({ cart_version: 5 }));
    const switchPromise = chatComp.selectSession('88888888-8888-8888-8888-888888888888');
    expect(chatComp.state.pendingPreview()).toBeNull();
    httpMock
      .expectOne('/api/v1/conversations/88888888-8888-8888-8888-888888888888?limit=50&offset=0')
      .flush({
        session: {
          id: '88888888-8888-8888-8888-888888888888',
          user_id: '66666666-6666-6666-6666-666666666666',
          effective_diet: null,
          extra_allergens: [],
          max_budget_paise: null,
          version: 1,
          expires_at: '2026-12-23T22:00:00Z',
          updated_at: '2026-12-23T21:45:00Z',
        },
        effective_restrictions: { diet: 'veg', allergens: [], max_budget_paise: 50000 },
        messages: [],
        total_messages: 0,
        limit: 50,
        offset: 0,
        has_more: false,
      });
    await switchPromise;
    expect(chatComp.state.activeSessionId()).toBe('88888888-8888-8888-8888-888888888888');

    chatComp.state.pendingPreview.set(makePreview({ cart_version: 5 }));
    const newSessionPromise = chatComp.startNewSession();
    httpMock.expectOne('/api/v1/conversations').flush({
      id: '77777777-7777-7777-7777-777777777777',
      user_id: '66666666-6666-6666-6666-666666666666',
      effective_diet: null,
      extra_allergens: [],
      max_budget_paise: null,
      version: 1,
      expires_at: '2026-12-23T22:00:00Z',
      updated_at: '2026-12-23T21:45:00Z',
    });
    await Promise.resolve();
    await Promise.resolve();
    httpMock.expectOne('/api/v1/conversations?limit=25&offset=0').flush({
      items: [
        {
          id: '77777777-7777-7777-7777-777777777777',
          version: 1,
          effective_diet: null,
          extra_allergens: [],
          max_budget_paise: null,
          expires_at: '2026-12-23T22:00:00Z',
          updated_at: '2026-12-23T21:45:00Z',
          message_count: 0,
          last_message_preview: null,
        },
      ],
      total: 1,
      limit: 25,
      offset: 0,
      has_more: false,
    });
    await newSessionPromise;
    expect(chatComp.state.pendingPreview()).toBeNull();
    expect(chatComp.state.activeSessionId()).toBe('77777777-7777-7777-7777-777777777777');
    httpMock.verify();
  });

  it('starts registration with blank delivery address and preserves user-entered address across city changes', async () => {
    const httpMock = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(AuthPageComponent);
    const comp = fixture.componentInstance;
    comp.mode.set('register');
    fixture.detectChanges();
    await fixture.whenStable();

    expect(comp.address).toBe('');
    expect(comp.lat).toBeNull();
    expect(comp.lng).toBeNull();

    comp.city = 'Mumbai';
    fixture.detectChanges();
    await fixture.whenStable();
    expect(comp.address).toBe('');
    expect(comp.lat).toBeNull();
    expect(comp.lng).toBeNull();

    comp.email = 'fresh_user@example.com';
    comp.password = 'StrongPassword123!';
    comp.address = '42 Custom Marine Street';
    const submitPromise = comp.submit();

    const regReq = httpMock.expectOne('/auth/register');
    expect(regReq.request.body.profile.default_city).toBe('Mumbai');
    expect(regReq.request.body.profile.default_address).toBe('42 Custom Marine Street');
    expect(regReq.request.body.profile.default_lat).toBeNull();
    expect(regReq.request.body.profile.default_lng).toBeNull();
    regReq.flush({
      access_token: 'tok_new',
      token_type: 'bearer',
      expires_at: '2026-12-25T12:00:00Z',
      user: { id: 'u1', email: 'fresh_user@example.com', created_at: '2026-12-25T11:00:00Z' },
      profile: {
        user_id: 'u1',
        diet: 'veg',
        allergens: [],
        default_budget_paise: 60000,
        default_city: 'Mumbai',
        default_address: '42 Custom Marine Street',
        default_lat: null,
        default_lng: null,
        version: 1,
      },
    });
    await Promise.resolve();
    await Promise.resolve();
    httpMock.expectOne('/profile').flush({
      user_id: 'u1',
      diet: 'veg',
      allergens: [],
      default_budget_paise: 60000,
      default_city: 'Mumbai',
      default_address: '42 Custom Marine Street',
      default_lat: null,
      default_lng: null,
      version: 1,
    });
    httpMock.expectOne('/api/v1/cart').flush({
      cart_id: 'c1',
      version: 1,
      restaurant_id: null,
      restaurant: null,
      items: [],
      total_paise: 0,
    });
    httpMock.expectOne('/api/v1/orders').flush({ items: [], total: 0 });
    httpMock.expectOne('/api/v1/conversations?limit=25&offset=0').flush({
      items: [],
      total: 0,
      limit: 25,
      offset: 0,
      has_more: false,
    });
    await submitPromise;
    httpMock.verify();
  });
});
