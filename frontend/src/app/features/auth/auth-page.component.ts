import { CommonModule } from '@angular/common';
import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { firstValueFrom } from 'rxjs';
import { AuthService } from '../../core/auth/auth.service';
import { ALLOWED_ALLERGENS, ALLOWED_CITIES, DietType } from '../../core/models/api.models';
import { AppStateService } from '../../shared/state/app-state.service';

@Component({
  selector: 'app-auth-page',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <main class="auth-shell">
      <section class="card auth-card">
        <div class="brand-row">
          <span class="brand-pill">Twiggy Genie</span>
          <span class="muted" style="font-size:0.85rem;">Safe AI Food Ordering</span>
        </div>

        <h1 style="margin:0.5rem 0 0.25rem;font-size:1.55rem;">
          {{ mode() === 'login' ? 'Welcome back' : 'Create your Twiggy Genie account' }}
        </h1>
        <p class="muted" style="margin:0 0 1rem;font-size:0.9rem;">
          Dietary rules, allergens, and budgets are strictly enforced server-side.
        </p>

        <div class="tabs">
          <button
            type="button"
            class="btn"
            [class.btn-primary]="mode() === 'login'"
            [class.btn-secondary]="mode() !== 'login'"
            (click)="mode.set('login'); error.set(null)"
          >
            Sign In
          </button>
          <button
            type="button"
            class="btn"
            [class.btn-primary]="mode() === 'register'"
            [class.btn-secondary]="mode() !== 'register'"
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
            <input class="input" type="email" name="email" placeholder="you@example.com" [(ngModel)]="email" required />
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
                (click)="showPassword.set(!showPassword())"
              >
                {{ showPassword() ? 'Hide' : 'Show' }}
              </button>
            </div>
          </label>

          @if (mode() === 'register') {
            <div class="two-col">
              <label>
                <span>Diet</span>
                <select class="select" name="diet" [(ngModel)]="diet">
                  <option value="veg">veg</option>
                  <option value="jain">jain</option>
                  <option value="eggetarian">eggetarian</option>
                  <option value="nonveg">nonveg</option>
                </select>
              </label>
              <label>
                <span>City</span>
                <select
                  class="select"
                  name="city"
                  [(ngModel)]="city"
                >
                  @for (c of cities; track c) {
                    <option [value]="c">{{ c }}</option>
                  }
                </select>
              </label>
            </div>

            <div class="two-col">
              <label>
                <span>Default Budget (₹, optional)</span>
                <input
                  class="input"
                  type="number"
                  min="1"
                  name="budgetRupees"
                  [(ngModel)]="budgetRupees"
                />
              </label>
              <label>
                <span>Delivery Address (optional here; required before checkout)</span>
                <input
                  class="input"
                  type="text"
                  name="address"
                  placeholder="Enter your street address"
                  [(ngModel)]="address"
                />
              </label>
            </div>

            <div>
              <span style="display:block;font-size:0.85rem;font-weight:600;margin-bottom:0.35rem;">
                Allergens to Avoid
              </span>
              <div class="chips">
                @for (alg of allergensList; track alg) {
                  <label class="chip-toggle">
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

          <button type="submit" class="btn btn-primary" [disabled]="loading()">
            {{
              loading()
                ? 'Please wait...'
                : mode() === 'login'
                  ? 'Sign In'
                  : 'Create Account & Start Ordering'
            }}
          </button>
        </form>
      </section>
    </main>
  `,
  styles: [
    `
      .auth-shell {
        min-height: 100vh;
        display: grid;
        place-items: center;
        padding: 1.5rem;
      }
      .auth-card {
        width: min(520px, 100%);
      }
      .brand-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
      }
      .brand-pill {
        background: var(--accent-soft);
        color: var(--accent-dark);
        padding: 0.25rem 0.65rem;
        border-radius: 999px;
        font-weight: 700;
        font-size: 0.85rem;
      }
      .tabs {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 0.5rem;
        margin-bottom: 1rem;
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
      .password-row {
        display: flex;
        gap: 0.45rem;
        align-items: center;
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
      .chip-toggle {
        display: inline-flex;
        align-items: center;
        gap: 0.3rem;
        padding: 0.3rem 0.55rem;
        border: 1px solid var(--border);
        border-radius: 999px;
        font-size: 0.82rem;
        cursor: pointer;
      }
      @media (max-width: 540px) {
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
      await this.router.navigate(['/app']);
    } catch (err) {
      this.error.set(this.state.extractError(err));
    } finally {
      this.loading.set(false);
    }
  }
}
