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
import { BuddyCompanionComponent } from './shared/components/buddy-companion.component';
import { RoamingPetStageComponent } from './shared/components/roaming-pet-stage.component';
import { BuddyRigComponent } from './shared/components/buddy-rig.component';
import { AuthPageComponent } from './features/auth/auth-page.component';
import { HealthPageComponent } from './features/health/health-page.component';
import { HomeDashboardComponent } from './features/home/home-dashboard.component';
import { OrdersPageComponent } from './features/orders/orders-page.component';
import { ProfilePageComponent } from './features/profile/profile-page.component';
import { WorkspaceComponent } from './features/workspace/workspace.component';
import { PaiseToRupeesPipe } from './shared/pipes/paise-to-rupees.pipe';
import { AppStateService, BuddyState } from './shared/state/app-state.service';
import { ALLOWED_CITIES } from './core/models/api.models';

function makeSseStream(events: Array<{ event: string; data: unknown }>): Response {
  const payload = events
    .map((e) => `event: ${e.event}\ndata: ${JSON.stringify(e.data)}\n\n`)
    .join('');
  const encoder = new TextEncoder();
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(encoder.encode(payload));
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { 'Content-Type': 'text/event-stream' },
  });
}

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
        ProfilePageComponent,
        BuddyCompanionComponent,
      ],
      providers: [
        provideRouter([
          { path: 'app', children: [] },
          { path: 'auth', children: [] },
        ]),
        provideHttpClient(),
        provideHttpClientTesting(),
      ],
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

  it('sends chat turns with client_message_id via SSE stream and reuses same ID on retry after failure', async () => {
    const httpMock = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(GenieChatComponent);
    fixture.detectChanges();

    const comp = fixture.componentInstance;
    comp.draft = 'Search veg dosas';

    const seenClientIds: string[] = [];
    const origFetch = globalThis.fetch;
    let callCount = 0;
    globalThis.fetch = (async (_url: RequestInfo | URL, init?: RequestInit) => {
      callCount += 1;
      const body = JSON.parse(String(init?.body || '{}'));
      seenClientIds.push(body.client_message_id);
      if (callCount === 1) {
        return new Response(JSON.stringify({ detail: 'Temporary network glitch' }), { status: 503 });
      }
      return makeSseStream([
        { event: 'tool_start', data: { tool_name: 'search_restaurants', call_id: 'c1' } },
        { event: 'tool_result', data: { tool_name: 'search_restaurants', status: 'ok', summary: 'Found 1 restaurant(s)' } },
        { event: 'delta', data: { text: 'Found Green ' } },
        { event: 'delta', data: { text: 'Leaf restaurant.' } },
        {
          event: 'done',
          data: {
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
          },
        },
      ]);
    }) as typeof fetch;

    try {
      await comp.send();
      fixture.detectChanges();

      expect(typeof seenClientIds[0]).toBe('string');
      expect(comp.failedDraft()?.clientMessageId).toBe(seenClientIds[0]);

      const retryPromise = comp.retryLastFailed();
      await new Promise((r) => setTimeout(r, 0));

      httpMock.expectOne('/api/v1/cart').flush({
        cart_id: '55555555-5555-5555-5555-555555555555',
        version: 1,
        restaurant_id: null,
        restaurant: null,
        items: [],
        total_paise: 0,
      });
      await new Promise((r) => setTimeout(r, 0));

      httpMock.expectOne('/api/v1/conversations?limit=25&offset=0').flush({
        items: [],
        total: 0,
        limit: 25,
        offset: 0,
        has_more: false,
      });
      await new Promise((r) => setTimeout(r, 0));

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
              client_message_id: seenClientIds[0],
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

      expect(seenClientIds[1]).toBe(seenClientIds[0]);
      expect(comp.latestTrace()?.toolActions[0].tool_name).toBe('search_restaurants');
      expect(comp.messages().length).toBe(2);
      httpMock.verify();
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it('clears pendingPreview when place_order succeeds via Genie Chat SSE', async () => {
    const httpMock = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(GenieChatComponent);
    const comp = fixture.componentInstance;
    comp.state.pendingPreview.set(makePreview({ requires_high_value_ack: false, total_paise: 30000 }));
    comp.draft = 'Yes, confirm my order';
    fixture.detectChanges();

    const origFetch = globalThis.fetch;
    globalThis.fetch = (async () =>
      makeSseStream([
        { event: 'delta', data: { text: 'Order placed!' } },
        {
          event: 'done',
          data: {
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
          },
        },
      ])) as typeof fetch;

    try {
      const p = comp.send();
      await new Promise((r) => setTimeout(r, 0));
      httpMock.expectOne('/api/v1/cart').flush({
        cart_id: '55555555-5555-5555-5555-555555555555',
        version: 2,
        restaurant_id: null,
        restaurant: null,
        items: [],
        total_paise: 0,
      });
      await new Promise((r) => setTimeout(r, 0));
      httpMock.expectOne('/api/v1/conversations?limit=25&offset=0').flush({
        items: [],
        total: 0,
        limit: 25,
        offset: 0,
        has_more: false,
      });
      await new Promise((r) => setTimeout(r, 0));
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
    } finally {
      globalThis.fetch = origFetch;
    }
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

  it('D4: supports all 6 cities in location picker, blocks blank-address checkout, and handles geolocation denial', async () => {
    const profFixture = TestBed.createComponent(ProfilePageComponent);
    const profComp = profFixture.componentInstance;

    for (const c of ALLOWED_CITIES) {
      profComp.onCityChange(c);
      const locs = profComp.localitiesForCity();
      expect(locs.length).toBeGreaterThan(0);
      profComp.selectLocality(locs[0].label);
      expect(profComp.lat).toBe(locs[0].lat);
      expect(profComp.lng).toBe(locs[0].lng);
      expect(profComp.address).toBe(''); // Never silently populates street address
    }

    // Geolocation permission denied
    const origGeo = navigator.geolocation;
    Object.defineProperty(navigator, 'geolocation', {
      configurable: true,
      value: {
        getCurrentPosition: (_ok: PositionCallback, err: PositionErrorCallback) =>
          err({ code: 1, message: 'User denied', PERMISSION_DENIED: 1, POSITION_UNAVAILABLE: 2, TIMEOUT: 3 } as GeolocationPositionError),
      },
    });
    profComp.useBrowserLocation();
    expect(profComp.errorMsg()).toContain('permission denied');
    Object.defineProperty(navigator, 'geolocation', { configurable: true, value: origGeo });

    // CartPanelComponent blocks checkout preview when address or location is missing
    const cartFixture = TestBed.createComponent(CartPanelComponent);
    const cartComp = cartFixture.componentInstance;
    cartComp.state.profile.set({
      diet: 'veg',
      allergens: [],
      default_budget_paise: 50000,
      default_city: 'Bengaluru',
      default_address: null,
      default_lat: null,
      default_lng: null,
      version: 1,
    });
    await cartComp.previewCheckout();
    expect(cartComp.errorMsg()).toContain('Delivery address and location are required');
  });

  it('renders all 8 Buddy states with verified image assets and resets safely on chat failure', async () => {
    const appState = TestBed.inject(AppStateService);
    const fixture = TestBed.createComponent(BuddyCompanionComponent);
    const allStates: BuddyState[] = [
      'idle',
      'listening',
      'typing',
      'thinking',
      'searching',
      'success',
      'order-placed',
      'sleeping',
    ];
    for (const s of allStates) {
      appState.setBuddyState(s);
      fixture.detectChanges();
      const img = (fixture.nativeElement as HTMLElement).querySelector('img')!;
      expect(img.getAttribute('src')).toContain('/assets/buddy/buddy_');
    }

    // Verify failed chat turn never shows success or order-placed
    const chatFixture = TestBed.createComponent(GenieChatComponent);
    const chatComp = chatFixture.componentInstance;
    chatComp.draft = 'Trigger timeout';
    const origFetch = globalThis.fetch;
    globalThis.fetch = (async () =>
      makeSseStream([
        { event: 'error', data: { code: 'AI_TIMEOUT', detail: 'The AI assistant timed out' } },
      ])) as typeof fetch;
    try {
      await chatComp.send();
      expect(appState.buddyState()).toBe('idle');
      expect(chatComp.errorMsg()).toContain('Check your cart and orders before retrying');
    } finally {
      globalThis.fetch = origFetch;
      appState.resetAll();
    }
  });

  it('supports selecting all 7 pets, persists selection, and preserves cart/session state', () => {
    const appState = TestBed.inject(AppStateService);
    const fixture = TestBed.createComponent(BuddyCompanionComponent);
    const comp = fixture.componentInstance;

    appState.activeSessionId.set('sess-keep-1');
    appState.cart.set({
      cart_id: 'c-keep-1',
      version: 2,
      restaurant_id: 'R1',
      restaurant: { id: 'R1', name: 'R1', city: 'Bengaluru', is_open: true },
      items: [],
      total_paise: 15000,
    });

    comp.selectorOpen.set(true);
    fixture.detectChanges();
    const radios = (fixture.nativeElement as HTMLElement).querySelectorAll('[role="radio"]');
    expect(radios.length).toBe(7);

    // Switch to Mia (uses verified Mia image for idle/typing)
    comp.choosePet('mia');
    appState.setPetState('typing');
    fixture.detectChanges();
    const miaImg = (fixture.nativeElement as HTMLElement).querySelector('img')!;
    expect(miaImg.getAttribute('src')).toContain('/assets/pets/mia/mia_typing.jpg');

    // Switch to Draco (uses monogram emblem fallback while individual portrait is pending)
    comp.choosePet('draco');
    fixture.detectChanges();
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('Draco');
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('The Brave Dragon');
    expect(localStorage.getItem('twiggy_genie_selected_pet_v1')).toBe('draco');

    // Switching pets must NOT reset session or cart
    expect(appState.activeSessionId()).toBe('sess-keep-1');
    expect(appState.cart()?.total_paise).toBe(15000);
    comp.choosePet('buddy');
    appState.resetAll();
  });

  it('requires two-step confirmation before cancelling an order in OrdersPageComponent', () => {
    const appState = TestBed.inject(AppStateService);
    appState.orders.set([
      {
        id: 'ord-cancel-ui-1',
        restaurant_id: 'R1',
        restaurant_name: 'Spice Garden',
        status: 'PLACED',
        total_paise: 25000,
        delivery_address: '12 MG Road',
        delivery_lat: 12.97,
        delivery_lng: 77.59,
        prep_minutes: 15,
        eta_minutes: 25,
        items: [],
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      },
    ]);

    const fixture = TestBed.createComponent(OrdersPageComponent);
    fixture.detectChanges();

    const firstCancelBtn = Array.from(
      (fixture.nativeElement as HTMLElement).querySelectorAll('button'),
    ).find((b) => b.textContent?.trim() === 'Cancel Order');
    expect(firstCancelBtn).toBeTruthy();
    firstCancelBtn!.click();
    fixture.detectChanges();

    // No HTTP call should have fired yet; Confirm Cancel + Keep Order must appear
    const httpMock = TestBed.inject(HttpTestingController);
    httpMock.expectNone('/api/v1/orders/ord-cancel-ui-1/cancel');
    const confirmBtn = Array.from(
      (fixture.nativeElement as HTMLElement).querySelectorAll('button'),
    ).find((b) => b.textContent?.trim() === 'Confirm Cancel');
    expect(confirmBtn).toBeTruthy();
    appState.resetAll();
  });

  it('mounts RoamingPetStageComponent, activates roaming in idle, hides on modal, and wakes/greets on click', () => {
    const appState = TestBed.inject(AppStateService);
    appState.selectPet('buddy');
    appState.setBuddyState('idle');

    const fixture = TestBed.createComponent(RoamingPetStageComponent);
    const comp = fixture.componentInstance;
    let interacted = 0;
    comp.interact.subscribe(() => {
      interacted += 1;
    });
    fixture.detectChanges();

    expect(comp.roamingActive()).toBe(true);
    const actor = (fixture.nativeElement as HTMLElement).querySelector(
      '.roaming-pet-actor',
    ) as HTMLButtonElement | null;
    expect(actor).toBeTruthy();
    expect(actor!.getAttribute('data-facing')).toBe('right');

    // Clicking sleeping pet wakes it to idle and emits interact
    appState.setBuddyState('sleeping');
    fixture.detectChanges();
    expect(comp.roamingActive()).toBe(false);
    actor!.click();
    fixture.detectChanges();
    expect(appState.buddyState()).toBe('idle');
    expect(interacted).toBe(1);

    // Clicking awake pet greets with success and emits interact
    actor!.click();
    fixture.detectChanges();
    expect(appState.buddyState()).toBe('success');
    expect(interacted).toBe(2);

    // Modal open hides roaming lane so dialogs are never obstructed
    fixture.componentRef.setInput('modalOpen', true);
    fixture.detectChanges();
    expect((fixture.nativeElement as HTMLElement).querySelector('.roaming-lane')).toBeNull();

    appState.resetAll();
  });

  it('renders BuddyRigComponent with independent bone groups and transparent cardless stage', () => {
    const rigFixture = TestBed.createComponent(BuddyRigComponent);
    rigFixture.componentRef.setInput('clip', 'walk');
    rigFixture.componentRef.setInput('facing', 'right');
    rigFixture.detectChanges();

    const svg = (rigFixture.nativeElement as HTMLElement).querySelector('svg.buddy-rig-svg');
    expect(svg).toBeTruthy();
    const expectedBones = [
      '#tailGroup',
      '#backLegLeft',
      '#backLegRight',
      '#frontLegLeft',
      '#frontLegRight',
      '#torsoGroup',
      '#heartPendant',
      '#headGroup',
      '#earLeft',
      '#earRight',
      '#eyelidLeft',
      '#eyelidRight',
    ];
    for (const selector of expectedBones) {
      expect(svg!.querySelector(selector), `missing bone ${selector}`).toBeTruthy();
    }
  });

  it('renders HomeDashboardComponent with goal selection, daily progress, companion, and live recommendations', async () => {
    const appState = TestBed.inject(AppStateService);
    const httpMock = TestBed.inject(HttpTestingController);
    appState.profile.set({
      diet: 'veg',
      allergens: [],
      default_budget_paise: 50000,
      default_city: 'Bengaluru',
      default_address: 'BTM Layout',
      default_lat: 12.91,
      default_lng: 77.61,
      version: 1,
    });

    const fixture = TestBed.createComponent(HomeDashboardComponent);
    fixture.detectChanges();

    const req = httpMock.expectOne((r) => r.url.includes('/api/v1/restaurants'));
    req.flush({
      items: [
        {
          id: 'R101',
          name: 'Green Bowl Kitchen',
          city: 'Bengaluru',
          cuisine: 'Healthy',
          lat: 12.91,
          lng: 77.61,
          price_band: 2,
          rating: 4.7,
          open_hours: '09:00-23:00',
          is_open: true,
          min_eta_minutes: 25,
        },
      ],
      total: 1,
    });
    await fixture.whenStable();
    for (const mReq of httpMock.match((r) => r.url.includes('/menu'))) {
      mReq.flush({
        restaurant: {
          id: 'R101',
          name: 'Green Bowl Kitchen',
          city: 'Bengaluru',
          cuisine: 'Healthy',
          lat: 12.91,
          lng: 77.61,
          price_band: 2,
          rating: 4.7,
          open_hours: '09:00-23:00',
          is_open: true,
        },
        dishes: [],
      });
    }
    await fixture.whenStable();
    fixture.detectChanges();

    const el = fixture.nativeElement as HTMLElement;
    expect(el.textContent).toContain('Daily Calories');
    expect(el.textContent).toContain('Switch Pet');
    expect(el.textContent).toContain('Green Bowl Kitchen');
    expect(el.querySelector('app-buddy-companion')).toBeTruthy();

    const highProteinBtn = Array.from(el.querySelectorAll('.goal-chip')).find((b) =>
      b.textContent?.includes('High Protein'),
    ) as HTMLButtonElement | undefined;
    expect(highProteinBtn).toBeTruthy();
    highProteinBtn!.click();
    fixture.detectChanges();
    expect(appState.foodGoal()).toBe('High Protein');

    appState.resetAll();
    httpMock.verify();
  });

  it('logs and removes personal meals in HealthPageComponent', () => {
    const appState = TestBed.inject(AppStateService);
    appState.resetAll();

    const fixture = TestBed.createComponent(HealthPageComponent);
    const comp = fixture.componentInstance;
    fixture.detectChanges();

    const initialCount = appState.mealLogs().length;
    comp.mealName = 'Paneer Millet Bowl';
    comp.calories = 580;
    comp.proteinG = 32;
    comp.carbsG = 54;
    comp.fatG = 16;
    comp.addMeal();
    fixture.detectChanges();

    expect(appState.mealLogs().length).toBe(initialCount + 1);
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('Paneer Millet Bowl');

    const addedId = appState.mealLogs()[0].id;
    appState.removeMealLog(addedId);
    fixture.detectChanges();
    expect(appState.mealLogs().length).toBe(initialCount);

    appState.resetAll();
  });

  it('renders HealthPageComponent in planner mode with Breakfast/Lunch/Snacks/Dinner slots from real API dishes', async () => {
    const appState = TestBed.inject(AppStateService);
    const httpMock = TestBed.inject(HttpTestingController);
    appState.resetAll();

    const fixture = TestBed.createComponent(HealthPageComponent);
    fixture.componentRef.setInput('mode', 'planner');
    fixture.detectChanges();

    const restReq = httpMock.expectOne((r) => r.url.includes('/api/v1/restaurants'));
    restReq.flush({
      items: [
        {
          id: 'R301',
          name: 'Millet Bistro',
          city: 'Bengaluru',
          cuisine: 'Healthy',
          lat: 12.91,
          lng: 77.61,
          price_band: 2,
          rating: 4.8,
          open_hours: '08:00-22:00',
          is_open: true,
        },
      ],
      total: 1,
    });
    await Promise.resolve();
    const menuReq = httpMock.expectOne((r) => r.url.includes('/api/v1/restaurants/R301/menu'));
    menuReq.flush({
      restaurant: {
        id: 'R301',
        name: 'Millet Bistro',
        city: 'Bengaluru',
        cuisine: 'Healthy',
        lat: 12.91,
        lng: 77.61,
        price_band: 2,
        rating: 4.8,
        open_hours: '08:00-22:00',
        is_open: true,
      },
      dishes: [
        {
          id: 'D301',
          restaurant_id: 'R301',
          name: 'Ragi Idli',
          veg_type: 'veg',
          jain_friendly: true,
          spice_level: 1,
          allergens: [],
          price_paise: 12000,
          prep_minutes: 15,
          rating: 4.7,
        },
      ],
    });
    await fixture.whenStable();
    fixture.detectChanges();

    const text = (fixture.nativeElement as HTMLElement).textContent || '';
    expect(text).toContain('Daily Meal Planner');
    expect(text).toContain('Breakfast');
    expect(text).toContain('Lunch');
    expect(text).toContain('Snacks');
    expect(text).toContain('Dinner');
    expect(text).toContain('Ragi Idli');

    appState.resetAll();
    httpMock.verify();
  });

  it('toggles restaurant favourites in CatalogPageComponent', async () => {
    const appState = TestBed.inject(AppStateService);
    const httpMock = TestBed.inject(HttpTestingController);
    appState.resetAll();

    const fixture = TestBed.createComponent(CatalogPageComponent);
    fixture.detectChanges();

    const req = httpMock.expectOne((r) => r.url.includes('/api/v1/restaurants'));
    req.flush({
      items: [
        {
          id: 'R202',
          name: 'FitBite Kitchen',
          city: 'Bengaluru',
          cuisine: 'Healthy',
          lat: 12.91,
          lng: 77.61,
          price_band: 2,
          rating: 4.6,
          open_hours: '09:00-23:00',
          is_open: true,
          min_eta_minutes: 22,
        },
      ],
      total: 1,
    });
    await fixture.whenStable();
    fixture.detectChanges();

    const favBtn = (fixture.nativeElement as HTMLElement).querySelector(
      '.fav-btn',
    ) as HTMLButtonElement | null;
    expect(favBtn).toBeTruthy();
    expect(appState.favouriteRestaurantIds().includes('R202')).toBe(false);

    favBtn!.click();
    fixture.detectChanges();
    expect(appState.favouriteRestaurantIds().includes('R202')).toBe(true);

    appState.resetAll();
    httpMock.verify();
  });

  it('renders WorkspaceComponent desktop sidebar and routes global search to Discover', () => {
    const appState = TestBed.inject(AppStateService);
    const httpMock = TestBed.inject(HttpTestingController);
    appState.resetAll();

    const fixture = TestBed.createComponent(WorkspaceComponent);
    const comp = fixture.componentInstance;
    fixture.detectChanges();

    // Flush initial workspace bootstrap calls if any
    for (const req of httpMock.match(() => true)) {
      if (req.request.url.includes('/api/v1/restaurants')) {
        req.flush({ items: [], total: 0 });
      } else if (req.request.url.includes('/api/v1/cart')) {
        req.flush({ id: 'c1', restaurant_id: null, restaurant_name: null, items: [], total_paise: 0, version: 1 });
      } else if (req.request.url.includes('/api/v1/orders')) {
        req.flush({ orders: [] });
      } else if (req.request.url.includes('/api/v1/chat/sessions')) {
        req.flush({ sessions: [] });
      } else if (req.request.url.includes('/profile')) {
        req.flush({
          diet: 'veg',
          allergens: [],
          default_budget_paise: 60000,
          default_city: 'Bengaluru',
          default_address: null,
          default_lat: null,
          default_lng: null,
          version: 1,
        });
      }
    }
    fixture.detectChanges();

    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelector('.sidebar-nav')).toBeTruthy();
    expect(el.textContent).toContain('Home');
    expect(el.textContent).toContain('Genie AI');
    expect(el.textContent).toContain('Discover');
    expect(el.textContent).toContain('My Health');

    comp.searchDraft = 'Biryani';
    comp.submitGlobalSearch();
    fixture.detectChanges();
    expect(appState.globalSearchQuery()).toBe('Biryani');
    expect(comp.activeTab()).toBe('catalog');

    for (const req of httpMock.match(() => true)) {
      if (req.request.url.includes('/api/v1/restaurants')) {
        req.flush({ items: [], total: 0 });
      }
    }
    appState.resetAll();
  });
});
