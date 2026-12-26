import { CommonModule } from '@angular/common';
import { Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { AuthService } from '../../core/auth/auth.service';
import { ALLOWED_ALLERGENS, DietType } from '../../core/models/api.models';
import { FOOD_IMAGE_PATHS } from '../../shared/models/food-images';
import { INDIA_CITIES, IndiaCityEntry } from '../../shared/models/india-locations';
import { AppStateService } from '../../shared/state/app-state.service';

@Component({
  selector: 'app-auth-page',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <main class="auth-page">
      <div class="auth-card" [class.register-mode]="mode() === 'register'">
        <!-- Left Split Visual Panel (45%) -->
        <section class="auth-visual" aria-label="Twiggy Genie brand overview">
          <img
            class="visual-img"
            [src]="heroImage"
            alt="Appetizing spread of Indian dishes including dosa, paneer bowl, biryani, and healthy salads"
          />
          <div class="visual-overlay">
            <header class="brand-lockup">
              <div class="brand-badge" aria-hidden="true">🍽️</div>
              <div>
                <div class="brand-name">Twiggy Genie</div>
                <div class="brand-tagline">AI Food &amp; Nutrition Companion</div>
              </div>
            </header>

            <div class="visual-copy">
              @if (mode() === 'login') {
                <h1>Good food. Smarter choices. Better living.</h1>
                <p>
                  Discover amazing restaurants, explore delicious meals and let your AI food companion help you make smarter food decisions.
                </p>
                <div class="highlight-list">
                  <span class="highlight-pill">✨ AI-Powered Food Assistant</span>
                  <span class="highlight-pill">🔍 Personalized Food Discovery</span>
                  <span class="highlight-pill">🥗 Smart Nutrition &amp; Dietary Preferences</span>
                </div>
              } @else {
                <h1>Your food journey starts here.</h1>
                <p>
                  Create your account and experience personalized food discovery, intelligent meal planning and smarter food choices.
                </p>
                <div class="highlight-list">
                  <span class="highlight-pill">🎯 Personalized Food Preferences</span>
                  <span class="highlight-pill">✨ AI Food Recommendations</span>
                  <span class="highlight-pill">🛡️ Dietary &amp; Allergen Awareness</span>
                </div>
              }
            </div>
          </div>
        </section>

        <!-- Right Authentication Panel (55%) -->
        <section class="auth-panel">
          <div class="panel-inner">
            <div class="mobile-brand">
              <div class="brand-badge brand-badge-sm" aria-hidden="true">🍽️</div>
              <div>
                <strong>Twiggy Genie</strong>
                <small>AI Food &amp; Nutrition Companion</small>
              </div>
            </div>

            <div class="mode-tabs" role="tablist" aria-label="Authentication mode">
              <button
                type="button"
                role="tab"
                [attr.aria-selected]="mode() === 'login'"
                class="mode-tab"
                [class.active]="mode() === 'login'"
                (click)="switchMode('login')"
              >
                Sign In
              </button>
              <button
                type="button"
                role="tab"
                [attr.aria-selected]="mode() === 'register'"
                class="mode-tab"
                [class.active]="mode() === 'register'"
                (click)="switchMode('register')"
              >
                Create Account
              </button>
            </div>

            <div class="panel-head">
              <h2>{{ mode() === 'login' ? 'Welcome back!' : 'Create your account' }}</h2>
              <p>
                {{
                  mode() === 'login'
                    ? 'Sign in to continue your personalized food journey with Twiggy Genie.'
                    : 'Set up your preferences once and enjoy a more personalized food experience.'
                }}
              </p>
            </div>

            @if (error()) {
              <div class="banner-error" role="alert" style="margin-bottom:0.9rem;">{{ error() }}</div>
            }
            @if (locationMessage()) {
              <div class="banner-success" style="margin-bottom:0.9rem;">{{ locationMessage() }}</div>
            }

            <form (ngSubmit)="submit()" class="auth-form" novalidate>
              @if (mode() === 'login') {
                <!-- Sign In Form -->
                <div class="field-group">
                  <label class="field">
                    <span>Email address *</span>
                    <input
                      class="auth-input"
                      type="email"
                      name="email"
                      autocomplete="email"
                      placeholder="you@example.com"
                      [(ngModel)]="email"
                      required
                    />
                  </label>

                  <label class="field">
                    <span>Password *</span>
                    <div class="pwd-wrap">
                      <input
                        class="auth-input"
                        [type]="showPassword() ? 'text' : 'password'"
                        name="password"
                        autocomplete="current-password"
                        placeholder="Enter your password"
                        [(ngModel)]="password"
                        required
                      />
                      <button
                        type="button"
                        class="pwd-toggle"
                        (click)="showPassword.set(!showPassword())"
                        [attr.aria-label]="showPassword() ? 'Hide password' : 'Show password'"
                      >
                        {{ showPassword() ? 'Hide' : 'Show' }}
                      </button>
                    </div>
                  </label>
                </div>

                <button type="submit" class="primary-cta" [disabled]="loading()">
                  @if (loading()) {
                    <span class="spinner" aria-hidden="true"></span> Signing in...
                  } @else {
                    Sign In to Twiggy Genie
                  }
                </button>

                <div class="divider"><span>Secure authentication</span></div>

                <p class="switch-copy">
                  New to Twiggy Genie?
                  <button type="button" class="inline-link" (click)="switchMode('register')">
                    Create Account
                  </button>
                </p>

                <p class="security-note">
                  Protected with Argon2 password hashing, signed JWT sessions, and server-side dietary guardrails.
                </p>
              } @else {
                <!-- Create Account Form — 4 Logical Sections -->
                <div class="form-section">
                  <div class="section-title">1. Account Details</div>
                  <label class="field">
                    <span>Email address *</span>
                    <input
                      class="auth-input"
                      type="email"
                      name="regEmail"
                      autocomplete="email"
                      placeholder="you@example.com"
                      [(ngModel)]="email"
                      required
                    />
                  </label>

                  <label class="field">
                    <span>Password * (minimum 8 characters)</span>
                    <div class="pwd-wrap">
                      <input
                        class="auth-input"
                        [type]="showPassword() ? 'text' : 'password'"
                        name="regPassword"
                        autocomplete="new-password"
                        placeholder="Create a strong password"
                        [(ngModel)]="password"
                        (ngModelChange)="passwordSignal.set($event)"
                        required
                      />
                      <button
                        type="button"
                        class="pwd-toggle"
                        (click)="showPassword.set(!showPassword())"
                        [attr.aria-label]="showPassword() ? 'Hide password' : 'Show password'"
                      >
                        {{ showPassword() ? 'Hide' : 'Show' }}
                      </button>
                    </div>
                    <div class="strength-bar" aria-live="polite">
                      <div class="strength-track">
                        <div
                          class="strength-fill"
                          [class]="'strength-' + passwordStrength().level"
                          [style.width.%]="passwordStrength().pct"
                        ></div>
                      </div>
                      <span class="strength-lbl">{{ passwordStrength().label }}</span>
                    </div>
                  </label>
                </div>

                <div class="form-section">
                  <div class="section-title">2. Food Preferences</div>
                  <div class="two-col">
                    <label class="field">
                      <span>Diet Preference *</span>
                      <select class="auth-select" name="diet" [(ngModel)]="diet">
                        <option value="veg">Vegetarian (veg)</option>
                        <option value="jain">Jain (jain)</option>
                        <option value="eggetarian">Eggetarian</option>
                        <option value="nonveg">Non-Vegetarian</option>
                      </select>
                    </label>
                    <label class="field">
                      <span>City *</span>
                      <select
                        class="auth-select"
                        name="city"
                        [(ngModel)]="city"
                        (ngModelChange)="onCityChange($event)"
                      >
                        @for (c of allCities; track c.name) {
                          <option [value]="c.name">
                            {{ c.name }} ({{ c.state }}){{ c.catalogSupported ? ' ✓' : '' }}
                          </option>
                        }
                      </select>
                    </label>
                  </div>
                </div>

                <div class="form-section">
                  <div class="section-title">3. Location Details (Optional)</div>
                  <div class="two-col">
                    <label class="field">
                      <span>Budget Cap (₹, Optional)</span>
                      <input
                        class="auth-input"
                        type="number"
                        min="1"
                        name="budgetRupees"
                        placeholder="e.g. 600"
                        [(ngModel)]="budgetRupees"
                      />
                    </label>
                    <label class="field">
                      <span>Street Address (Optional)</span>
                      <input
                        class="auth-input"
                        type="text"
                        name="address"
                        placeholder="House/Flat No, Street"
                        [(ngModel)]="address"
                      />
                    </label>
                  </div>
                  <button
                    type="button"
                    class="geo-btn"
                    [disabled]="locating()"
                    (click)="useCurrentLocation()"
                  >
                    {{ locating() ? 'Requesting location permission...' : '📍 Use My Current Location (Optional)' }}
                  </button>
                </div>

                <div class="form-section">
                  <div class="section-title">4. Dietary Restrictions &amp; Allergens</div>
                  <div class="allergen-grid" role="group" aria-label="Allergens to exclude">
                    @for (alg of allergensList; track alg) {
                      <label class="allergen-chip" [class.selected]="selectedAllergens().includes(alg)">
                        <input
                          type="checkbox"
                          [checked]="selectedAllergens().includes(alg)"
                          (change)="toggleAllergen(alg)"
                        />
                        <span>{{ formatAllergen(alg) }}</span>
                      </label>
                    }
                  </div>
                </div>

                <button type="submit" class="primary-cta" [disabled]="loading()">
                  @if (loading()) {
                    <span class="spinner" aria-hidden="true"></span> Creating account...
                  } @else {
                    Create My Free Account
                  }
                </button>

                <p class="switch-copy">
                  Already have an account?
                  <button type="button" class="inline-link" (click)="switchMode('login')">
                    Sign In
                  </button>
                </p>
              }
            </form>
          </div>
        </section>
      </div>
    </main>
  `,
  styles: [
    `
      .auth-page {
        min-height: 100vh;
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 1.5rem;
        background:
          radial-gradient(circle at 10% 10%, rgba(167, 139, 250, 0.22) 0%, transparent 42%),
          radial-gradient(circle at 90% 90%, rgba(110, 231, 183, 0.22) 0%, transparent 40%),
          #f6f4fc;
      }

      .auth-card {
        width: 100%;
        max-width: 1120px;
        min-height: 620px;
        background: #ffffff;
        border-radius: 26px;
        border: 1px solid #e6defa;
        box-shadow: 0 28px 70px rgba(76, 29, 149, 0.13);
        display: grid;
        grid-template-columns: 45% 55%;
        overflow: hidden;
        transition: box-shadow 0.2s ease;
      }

      /* Left Visual Panel */
      .auth-visual {
        position: relative;
        min-height: 100%;
        background: #2e1065;
        overflow: hidden;
      }
      .visual-img {
        position: absolute;
        inset: 0;
        width: 100%;
        height: 100%;
        object-fit: cover;
        object-position: center;
      }
      .visual-overlay {
        position: relative;
        z-index: 1;
        height: 100%;
        padding: 2.25rem;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        background: linear-gradient(
          180deg,
          rgba(46, 16, 101, 0.68) 0%,
          rgba(46, 16, 101, 0.22) 45%,
          rgba(28, 11, 66, 0.9) 100%
        );
        color: #ffffff;
      }
      .brand-lockup {
        display: flex;
        align-items: center;
        gap: 0.75rem;
      }
      .brand-badge {
        width: 44px;
        height: 44px;
        border-radius: 14px;
        background: rgba(255, 255, 255, 0.95);
        display: inline-flex;
        align-items: center;
        justify-content: center;
        font-size: 1.3rem;
        flex-shrink: 0;
        box-shadow: 0 6px 18px rgba(0, 0, 0, 0.16);
      }
      .brand-badge-sm {
        width: 36px;
        height: 36px;
        font-size: 1.05rem;
        border: 1px solid #e6defa;
      }
      .brand-name {
        font-size: 1.18rem;
        font-weight: 800;
        letter-spacing: -0.02em;
      }
      .brand-tagline {
        font-size: 0.78rem;
        opacity: 0.9;
      }
      .visual-copy h1 {
        margin: 0 0 0.65rem;
        font-size: 2rem;
        line-height: 1.16;
        letter-spacing: -0.025em;
      }
      .visual-copy p {
        margin: 0 0 1.2rem;
        font-size: 0.94rem;
        line-height: 1.55;
        opacity: 0.92;
        max-width: 38ch;
      }
      .highlight-list {
        display: flex;
        flex-direction: column;
        align-items: flex-start;
        gap: 0.5rem;
      }
      .highlight-pill {
        display: inline-flex;
        align-items: center;
        gap: 0.4rem;
        padding: 0.36rem 0.85rem;
        border-radius: 999px;
        background: rgba(255, 255, 255, 0.16);
        backdrop-filter: blur(8px);
        border: 1px solid rgba(255, 255, 255, 0.28);
        font-size: 0.8rem;
        font-weight: 600;
      }

      /* Right Auth Panel */
      .auth-panel {
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 2.25rem 2.75rem;
        background: #ffffff;
      }
      .panel-inner {
        width: 100%;
        max-width: 470px;
      }
      .mobile-brand {
        display: none;
        align-items: center;
        gap: 0.6rem;
        margin-bottom: 1rem;
      }
      .mobile-brand strong {
        display: block;
        font-size: 1rem;
      }
      .mobile-brand small {
        display: block;
        font-size: 0.72rem;
        color: var(--ink-muted);
      }

      .mode-tabs {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 0.3rem;
        padding: 0.3rem;
        border-radius: 12px;
        background: #f5f3ff;
        border: 1px solid #e6defa;
        margin-bottom: 1.35rem;
      }
      .mode-tab {
        height: 38px;
        border: none;
        border-radius: 9px;
        background: transparent;
        color: #645e78;
        font-weight: 700;
        font-size: 0.88rem;
        cursor: pointer;
        transition: all 0.18s ease;
      }
      .mode-tab.active {
        background: #ffffff;
        color: #5b21b6;
        box-shadow: 0 3px 10px rgba(91, 33, 182, 0.12);
      }

      .panel-head {
        margin-bottom: 1.15rem;
      }
      .panel-head h2 {
        margin: 0;
        font-size: 1.6rem;
        letter-spacing: -0.02em;
        color: #1e1b2e;
      }
      .panel-head p {
        margin: 0.3rem 0 0;
        font-size: 0.9rem;
        color: #645e78;
        line-height: 1.45;
      }

      .auth-form {
        display: flex;
        flex-direction: column;
        gap: 1rem;
      }
      .field-group {
        display: flex;
        flex-direction: column;
        gap: 0.9rem;
      }
      .form-section {
        display: flex;
        flex-direction: column;
        gap: 0.65rem;
        padding-bottom: 0.85rem;
        border-bottom: 1px solid #efeafd;
      }
      .section-title {
        font-size: 0.74rem;
        font-weight: 800;
        text-transform: uppercase;
        letter-spacing: 0.05em;
        color: #6d28d9;
      }
      .field {
        display: flex;
        flex-direction: column;
        gap: 0.3rem;
      }
      .field span {
        font-size: 0.82rem;
        font-weight: 600;
        color: #2d2640;
      }
      .auth-input,
      .auth-select {
        width: 100%;
        height: 44px;
        border-radius: 11px;
        border: 1px solid #ddd6fe;
        background: #faf9ff;
        padding: 0 0.85rem;
        font-size: 0.9rem;
        color: #1e1b2e;
        outline: none;
        transition: border-color 0.16s ease, box-shadow 0.16s ease, background 0.16s ease;
      }
      .auth-input:focus,
      .auth-select:focus {
        border-color: #7c3aed;
        background: #ffffff;
        box-shadow: 0 0 0 3px rgba(124, 58, 237, 0.15);
      }

      .pwd-wrap {
        position: relative;
        display: flex;
        align-items: center;
      }
      .pwd-wrap .auth-input {
        padding-right: 4.25rem;
      }
      .pwd-toggle {
        position: absolute;
        right: 0.45rem;
        border: none;
        background: #ede9fe;
        color: #5b21b6;
        font-size: 0.76rem;
        font-weight: 700;
        padding: 0.32rem 0.65rem;
        border-radius: 8px;
        cursor: pointer;
      }
      .pwd-toggle:hover {
        background: #ddd6fe;
      }

      .strength-bar {
        display: flex;
        align-items: center;
        gap: 0.6rem;
        margin-top: 0.15rem;
      }
      .strength-track {
        flex: 1;
        height: 5px;
        border-radius: 999px;
        background: #ede9fe;
        overflow: hidden;
      }
      .strength-fill {
        height: 100%;
        border-radius: 999px;
        transition: width 0.2s ease, background 0.2s ease;
      }
      .strength-empty { background: transparent; }
      .strength-weak { background: #ef4444; }
      .strength-fair { background: #f59e0b; }
      .strength-good { background: #7c3aed; }
      .strength-strong { background: #10b981; }
      .strength-lbl {
        font-size: 0.74rem;
        font-weight: 600;
        color: #645e78;
        min-width: 72px;
        text-align: right;
      }

      .two-col {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 0.75rem;
      }
      .geo-btn {
        align-self: flex-start;
        border: 1px dashed #c4b5fd;
        background: #f5f3ff;
        color: #5b21b6;
        border-radius: 10px;
        padding: 0.42rem 0.8rem;
        font-size: 0.8rem;
        font-weight: 600;
        cursor: pointer;
      }
      .geo-btn:hover {
        background: #ede9fe;
      }
      .allergen-grid {
        display: flex;
        flex-wrap: wrap;
        gap: 0.42rem;
      }
      .allergen-chip {
        display: inline-flex;
        align-items: center;
        gap: 0.35rem;
        padding: 0.32rem 0.72rem;
        border-radius: 999px;
        border: 1px solid #ddd6fe;
        background: #faf9ff;
        font-size: 0.8rem;
        font-weight: 500;
        color: #2d2640;
        cursor: pointer;
        transition: all 0.15s ease;
      }
      .allergen-chip input {
        accent-color: #7c3aed;
      }
      .allergen-chip.selected {
        background: #ede9fe;
        border-color: #7c3aed;
        color: #4c1d95;
        font-weight: 600;
      }

      .primary-cta {
        width: 100%;
        height: 46px;
        border: none;
        border-radius: 12px;
        background: linear-gradient(135deg, #7c3aed 0%, #5b21b6 100%);
        color: #ffffff;
        font-size: 0.94rem;
        font-weight: 700;
        cursor: pointer;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 0.5rem;
        box-shadow: 0 8px 20px rgba(109, 40, 217, 0.28);
        transition: transform 0.15s ease, box-shadow 0.15s ease, opacity 0.15s ease;
      }
      .primary-cta:hover:not(:disabled) {
        transform: translateY(-1px);
        box-shadow: 0 12px 26px rgba(109, 40, 217, 0.35);
      }
      .primary-cta:disabled {
        opacity: 0.65;
        cursor: not-allowed;
      }
      .spinner {
        width: 16px;
        height: 16px;
        border: 2px solid rgba(255, 255, 255, 0.4);
        border-top-color: #ffffff;
        border-radius: 50%;
        animation: authSpin 0.7s linear infinite;
      }
      @keyframes authSpin {
        to { transform: rotate(360deg); }
      }

      .divider {
        display: flex;
        align-items: center;
        gap: 0.65rem;
        color: #9ca3af;
        font-size: 0.74rem;
        margin: 0.1rem 0;
      }
      .divider::before,
      .divider::after {
        content: '';
        flex: 1;
        height: 1px;
        background: #ede9fe;
      }
      .switch-copy {
        margin: 0;
        text-align: center;
        font-size: 0.86rem;
        color: #645e78;
      }
      .inline-link {
        border: none;
        background: transparent;
        color: #6d28d9;
        font-weight: 700;
        font-size: 0.86rem;
        cursor: pointer;
        padding: 0 0.15rem;
      }
      .inline-link:hover {
        text-decoration: underline;
      }
      .security-note {
        margin: 0;
        text-align: center;
        font-size: 0.75rem;
        color: #7c7591;
        line-height: 1.45;
      }

      @media (max-width: 960px) {
        .auth-card {
          grid-template-columns: 42% 58%;
        }
        .auth-panel {
          padding: 1.75rem 1.85rem;
        }
        .visual-overlay {
          padding: 1.6rem;
        }
        .visual-copy h1 {
          font-size: 1.55rem;
        }
      }

      @media (max-width: 760px) {
        .auth-page {
          padding: 0.75rem;
          align-items: flex-start;
        }
        .auth-card {
          grid-template-columns: 1fr;
          min-height: auto;
          max-width: 520px;
          border-radius: 20px;
        }
        .auth-visual {
          min-height: 170px;
        }
        .visual-overlay {
          padding: 1.15rem 1.25rem;
        }
        .visual-copy h1 {
          font-size: 1.25rem;
          margin-bottom: 0.25rem;
        }
        .visual-copy p,
        .highlight-list {
          display: none;
        }
        .auth-panel {
          padding: 1.4rem 1.2rem 1.8rem;
        }
        .panel-head h2 {
          font-size: 1.38rem;
        }
      }

      @media (max-width: 500px) {
        .two-col {
          grid-template-columns: 1fr;
        }
      }
    `,
  ],
})
export class AuthPageComponent {
  private readonly auth = inject(AuthService);
  private readonly state = inject(AppStateService);
  private readonly router = inject(Router);

  readonly heroImage = FOOD_IMAGE_PATHS.authHero;
  readonly allCities: readonly IndiaCityEntry[] = INDIA_CITIES;
  readonly allergensList = ALLOWED_ALLERGENS;

  readonly mode = signal<'login' | 'register'>('login');
  readonly showPassword = signal(false);
  readonly loading = signal(false);
  readonly locating = signal(false);
  readonly error = signal<string | null>(null);
  readonly locationMessage = signal<string | null>(null);
  readonly selectedAllergens = signal<string[]>([]);
  readonly passwordSignal = signal('');

  email = '';
  password = '';
  diet: DietType = 'veg';
  city = 'Bengaluru';
  budgetRupees: number | null = 600;
  address = '';
  lat: number | null = null;
  lng: number | null = null;

  readonly passwordStrength = computed(() => {
    const val = this.passwordSignal();
    if (!val) return { level: 'empty', pct: 0, label: 'Min 8 chars' };
    let score = 0;
    if (val.length >= 8) score += 1;
    if (/[A-Z]/.test(val) && /[a-z]/.test(val)) score += 1;
    if (/\d/.test(val)) score += 1;
    if (/[^A-Za-z0-9]/.test(val)) score += 1;
    if (score <= 1) return { level: 'weak', pct: 25, label: 'Weak' };
    if (score === 2) return { level: 'fair', pct: 50, label: 'Fair' };
    if (score === 3) return { level: 'good', pct: 75, label: 'Good' };
    return { level: 'strong', pct: 100, label: 'Strong' };
  });

  switchMode(next: 'login' | 'register'): void {
    this.mode.set(next);
    this.error.set(null);
    this.locationMessage.set(null);
  }

  formatAllergen(alg: string): string {
    return alg
      .split('_')
      .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
      .join(' ');
  }

  onCityChange(nextCity: string): void {
    this.city = nextCity;
    this.lat = null;
    this.lng = null;
  }

  toggleAllergen(allergen: string): void {
    const cur = this.selectedAllergens();
    this.selectedAllergens.set(
      cur.includes(allergen) ? cur.filter((a) => a !== allergen) : [...cur, allergen],
    );
  }

  useCurrentLocation(): void {
    this.error.set(null);
    this.locationMessage.set(null);
    if (typeof navigator === 'undefined' || !navigator.geolocation) {
      this.error.set('Browser geolocation is unavailable. You can add your address later in Profile.');
      return;
    }
    this.locating.set(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        this.lat = Number(pos.coords.latitude.toFixed(6));
        this.lng = Number(pos.coords.longitude.toFixed(6));
        this.locating.set(false);
        this.locationMessage.set('Current location captured for your profile.');
      },
      () => {
        this.locating.set(false);
        this.error.set('Location permission denied. You can select your city manually.');
      },
      { timeout: 8000 },
    );
  }

  async submit(): Promise<void> {
    if (this.loading()) return;
    const cleanEmail = this.email.trim();
    if (!cleanEmail || !cleanEmail.includes('@')) {
      this.error.set('Please enter a valid email address.');
      return;
    }
    if (!this.password || this.password.length < 8) {
      this.error.set('Password must be at least 8 characters.');
      return;
    }
    this.loading.set(true);
    this.error.set(null);
    try {
      if (this.mode() === 'login') {
        await firstValueFrom(
          this.auth.login({ email: cleanEmail, password: this.password }),
        );
      } else {
        await firstValueFrom(
          this.auth.register({
            email: cleanEmail,
            password: this.password,
            profile: {
              diet: this.diet,
              allergens: this.selectedAllergens(),
              default_budget_paise:
                this.budgetRupees && this.budgetRupees > 0
                  ? Math.round(this.budgetRupees * 100)
                  : null,
              default_city: this.city,
              default_address: this.address.trim() || null,
              default_lat: this.lat,
              default_lng: this.lng,
            },
          }),
        );
      }
      await this.state.refreshBootstrap();
      void this.router.navigate(['/app']);
    } catch (err) {
      this.error.set(this.state.extractError(err));
    } finally {
      this.loading.set(false);
    }
  }
}
