import { CommonModule } from '@angular/common';
import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { AuthService } from '../../core/auth/auth.service';
import { ALLOWED_ALLERGENS, ALLOWED_CITIES, DietType } from '../../core/models/api.models';
import { FOOD_IMAGE_PATHS } from '../../shared/models/food-images';
import { AppStateService } from '../../shared/state/app-state.service';

@Component({
  selector: 'app-auth-page',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <main class="auth-page">
      <div class="auth-split">
        <!-- Left Visual Hero Panel -->
        <section class="auth-hero" aria-label="Twiggy Genie introduction">
          <img
            class="hero-img"
            [src]="heroImage"
            alt="Vibrant spread of fresh Indian dishes, dosa, paneer bowl, biryani, and healthy salads"
          />
          <div class="hero-overlay">
            <div class="hero-brand">
              <span class="hero-logo" aria-hidden="true">🍽️</span>
              <div>
                <strong>Twiggy Genie</strong>
                <small>AI Food &amp; Nutrition Companion</small>
              </div>
            </div>

            <div class="hero-copy">
              <h1>Good food that respects your rules.</h1>
              <p>
                Discover live restaurants, plan balanced meals, and order safely with server-enforced dietary, allergen, and budget guardrails.
              </p>
              <div class="hero-badges">
                <span>🥗 Diet &amp; Allergen Safe</span>
                <span>✨ AI Food Assistant</span>
                <span>🧾 Verified Checkout</span>
              </div>
            </div>
          </div>
        </section>

        <!-- Right Form Panel -->
        <section class="auth-form-panel">
          <div class="auth-form-wrap">
            <div class="mobile-brand">
              <span class="hero-logo" aria-hidden="true">🍽️</span>
              <strong>Twiggy Genie</strong>
            </div>

            <h2 class="form-title">
              {{ mode() === 'login' ? 'Welcome back' : 'Create your account' }}
            </h2>
            <p class="muted form-subtitle">
              {{
                mode() === 'login'
                  ? 'Sign in to continue ordering with your saved dietary profile.'
                  : 'Set up your dietary preferences once — enforced everywhere automatically.'
              }}
            </p>

            <div class="tabs" role="tablist" aria-label="Authentication mode">
              <button
                type="button"
                role="tab"
                [attr.aria-selected]="mode() === 'login'"
                class="tab-btn"
                [class.active]="mode() === 'login'"
                (click)="mode.set('login'); error.set(null)"
              >
                Sign In
              </button>
              <button
                type="button"
                role="tab"
                [attr.aria-selected]="mode() === 'register'"
                class="tab-btn"
                [class.active]="mode() === 'register'"
                (click)="mode.set('register'); error.set(null)"
              >
                Create Account
              </button>
            </div>

            @if (error()) {
              <div class="banner-error" style="margin-bottom:0.85rem;">{{ error() }}</div>
            }

            <form (ngSubmit)="submit()" class="form-grid">
              <label>
                <span>Email *</span>
                <input
                  class="input"
                  type="email"
                  name="email"
                  placeholder="you@example.com"
                  [(ngModel)]="email"
                  required
                />
              </label>

              <label>
                <span>Password * (min 8 chars)</span>
                <div class="password-row">
                  <input
                    class="input"
                    [type]="showPassword() ? 'text' : 'password'"
                    name="password"
                    placeholder="At least 8 characters"
                    [(ngModel)]="password"
                    required
                  />
                  <button
                    type="button"
                    class="btn btn-secondary btn-sm"
                    style="height:40px;min-width:64px;"
                    (click)="showPassword.set(!showPassword())"
                  >
                    {{ showPassword() ? 'Hide' : 'Show' }}
                  </button>
                </div>
              </label>

              @if (mode() === 'register') {
                <div class="two-col">
                  <label>
                    <span>Diet *</span>
                    <select class="select" name="diet" [(ngModel)]="diet">
                      <option value="veg">veg</option>
                      <option value="jain">jain</option>
                      <option value="eggetarian">eggetarian</option>
                      <option value="nonveg">nonveg</option>
                    </select>
                  </label>
                  <label>
                    <span>City *</span>
                    <select
                      class="select"
                      name="city"
                      [(ngModel)]="city"
                      (ngModelChange)="onCityChange($event)"
                    >
                      @for (c of cities; track c) {
                        <option [value]="c">{{ c }}</option>
                      }
                    </select>
                  </label>
                </div>

                <div class="two-col">
                  <label>
                    <span>Budget (₹, Optional)</span>
                    <input
                      class="input"
                      type="number"
                      min="1"
                      name="budgetRupees"
                      placeholder="e.g. 600"
                      [(ngModel)]="budgetRupees"
                    />
                  </label>
                  <label>
                    <span>Address (Optional)</span>
                    <input
                      class="input"
                      type="text"
                      name="address"
                      placeholder="Can also add in Profile"
                      [(ngModel)]="address"
                    />
                  </label>
                </div>

                <div>
                  <span class="field-lbl">Allergens to Exclude (Optional)</span>
                  <div class="chips">
                    @for (alg of allergensList; track alg) {
                      <label class="chip-toggle" [class.checked]="selectedAllergens().includes(alg)">
                        <input
                          type="checkbox"
                          [checked]="selectedAllergens().includes(alg)"
                          (change)="toggleAllergen(alg)"
                        />
                        <span>{{ alg }}</span>
                      </label>
                    }
                  </div>
                </div>
              }

              <button
                type="submit"
                class="btn btn-primary submit-btn"
                [disabled]="loading()"
              >
                {{
                  loading()
                    ? 'Please wait...'
                    : mode() === 'login'
                      ? 'Sign In to Twiggy Genie'
                      : 'Create Free Account'
                }}
              </button>
            </form>

            <p class="auth-footnote muted">
              Your preferences, allergens, and order previews are verified server-side.
            </p>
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
        background: radial-gradient(circle at 12% 15%, #ede9fe 0%, transparent 45%),
          radial-gradient(circle at 88% 85%, #dcfce7 0%, transparent 42%),
          var(--bg);
      }
      .auth-split {
        width: 100%;
        max-width: 1040px;
        min-height: 620px;
        background: #ffffff;
        border-radius: 26px;
        border: 1px solid var(--border);
        box-shadow: 0 24px 60px rgba(91, 33, 182, 0.12);
        overflow: hidden;
        display: grid;
        grid-template-columns: 1.05fr 1fr;
      }
      .auth-hero {
        position: relative;
        min-height: 100%;
        background: #3b0764;
        overflow: hidden;
      }
      .hero-img {
        position: absolute;
        inset: 0;
        width: 100%;
        height: 100%;
        object-fit: cover;
      }
      .hero-overlay {
        position: relative;
        z-index: 1;
        height: 100%;
        padding: 2rem;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        background: linear-gradient(
          180deg,
          rgba(46, 16, 101, 0.62) 0%,
          rgba(46, 16, 101, 0.25) 45%,
          rgba(30, 11, 70, 0.88) 100%
        );
        color: #ffffff;
      }
      .hero-brand {
        display: flex;
        align-items: center;
        gap: 0.7rem;
      }
      .hero-brand strong {
        display: block;
        font-size: 1.15rem;
      }
      .hero-brand small {
        display: block;
        font-size: 0.78rem;
        opacity: 0.9;
      }
      .hero-logo {
        width: 40px;
        height: 40px;
        border-radius: 12px;
        background: rgba(255, 255, 255, 0.94);
        display: inline-flex;
        align-items: center;
        justify-content: center;
        font-size: 1.2rem;
        flex-shrink: 0;
      }
      .hero-copy h1 {
        margin: 0 0 0.5rem;
        font-size: 1.95rem;
        line-height: 1.18;
        letter-spacing: -0.02em;
      }
      .hero-copy p {
        margin: 0 0 1rem;
        font-size: 0.92rem;
        line-height: 1.5;
        opacity: 0.92;
      }
      .hero-badges {
        display: flex;
        flex-wrap: wrap;
        gap: 0.45rem;
      }
      .hero-badges span {
        background: rgba(255, 255, 255, 0.18);
        backdrop-filter: blur(8px);
        border: 1px solid rgba(255, 255, 255, 0.28);
        border-radius: 999px;
        padding: 0.28rem 0.72rem;
        font-size: 0.76rem;
        font-weight: 600;
      }

      .auth-form-panel {
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 2.25rem 2.4rem;
      }
      .auth-form-wrap {
        width: 100%;
        max-width: 400px;
      }
      .mobile-brand {
        display: none;
        align-items: center;
        gap: 0.55rem;
        margin-bottom: 1rem;
        font-size: 1.05rem;
      }
      .form-title {
        margin: 0;
        font-size: 1.55rem;
        letter-spacing: -0.02em;
      }
      .form-subtitle {
        margin: 0.25rem 0 1.2rem;
        font-size: 0.88rem;
      }
      .tabs {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 0.35rem;
        padding: 0.28rem;
        border-radius: 12px;
        background: var(--surface-soft);
        border: 1px solid var(--border);
        margin-bottom: 1.1rem;
      }
      .tab-btn {
        border: none;
        background: transparent;
        color: var(--ink-muted);
        font-weight: 700;
        font-size: 0.86rem;
        height: 36px;
        border-radius: 9px;
        cursor: pointer;
      }
      .tab-btn.active {
        background: #ffffff;
        color: var(--accent-dark);
        box-shadow: 0 2px 8px rgba(91, 33, 182, 0.1);
      }
      .form-grid {
        display: flex;
        flex-direction: column;
        gap: 0.85rem;
      }
      .form-grid label span,
      .field-lbl {
        display: block;
        font-size: 0.82rem;
        font-weight: 600;
        margin-bottom: 0.28rem;
      }
      .password-row {
        display: flex;
        gap: 0.45rem;
        align-items: center;
      }
      .two-col {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 0.7rem;
      }
      .chips {
        display: flex;
        flex-wrap: wrap;
        gap: 0.4rem;
      }
      .chip-toggle {
        display: inline-flex;
        align-items: center;
        gap: 0.3rem;
        padding: 0.26rem 0.58rem;
        border: 1px solid var(--border);
        border-radius: 999px;
        font-size: 0.78rem;
        cursor: pointer;
        background: #ffffff;
      }
      .chip-toggle.checked {
        background: var(--accent-soft);
        border-color: var(--accent);
        color: var(--accent-dark);
        font-weight: 600;
      }
      .submit-btn {
        width: 100%;
        height: 44px;
        margin-top: 0.3rem;
      }
      .auth-footnote {
        margin: 1rem 0 0;
        font-size: 0.76rem;
        text-align: center;
      }

      @media (max-width: 860px) {
        .auth-page {
          padding: 0.9rem;
        }
        .auth-split {
          grid-template-columns: 1fr;
          min-height: auto;
          max-width: 480px;
        }
        .auth-hero {
          min-height: 220px;
        }
        .hero-overlay {
          padding: 1.25rem;
        }
        .hero-copy h1 {
          font-size: 1.35rem;
        }
        .hero-copy p {
          display: none;
        }
        .auth-form-panel {
          padding: 1.5rem 1.35rem;
        }
      }
      @media (max-width: 520px) {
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
  readonly mode = signal<'login' | 'register'>('login');
  readonly showPassword = signal(false);
  readonly loading = signal(false);
  readonly error = signal<string | null>(null);
  readonly selectedAllergens = signal<string[]>([]);

  readonly allergensList = ALLOWED_ALLERGENS;
  readonly cities = ALLOWED_CITIES;

  email = '';
  password = '';
  diet: DietType = 'veg';
  city = 'Bengaluru';
  budgetRupees: number | null = 600;
  address = '';
  lat: number | null = null;
  lng: number | null = null;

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
