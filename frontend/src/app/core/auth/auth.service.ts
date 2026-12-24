import { Injectable, computed, inject, signal } from '@angular/core';
import { tap } from 'rxjs';
import { ApiClientService } from '../api/api-client.service';
import { AuthTokenResponse, LoginRequest, SignupRequest, UserOut } from '../models/api.models';

const TOKEN_STORAGE_KEY = 'twiggy_genie_jwt';

@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly api = inject(ApiClientService);
  private readonly tokenSignal = signal<string | null>(this.readStoredToken());
  private readonly userSignal = signal<UserOut | null>(null);

  readonly token = this.tokenSignal.asReadonly();
  readonly user = this.userSignal.asReadonly();
  readonly isAuthenticated = computed(() => Boolean(this.tokenSignal()));

  private readStoredToken(): string | null {
    try {
      return typeof sessionStorage !== 'undefined'
        ? sessionStorage.getItem(TOKEN_STORAGE_KEY)
        : null;
    } catch {
      return null;
    }
  }

  private persistToken(token: string | null): void {
    this.tokenSignal.set(token);
    try {
      if (typeof sessionStorage !== 'undefined') {
        if (token) {
          sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
        } else {
          sessionStorage.removeItem(TOKEN_STORAGE_KEY);
        }
      }
    } catch {
      // Ignore storage errors in restricted environments
    }
  }

  private acceptAuthResponse(res: AuthTokenResponse): void {
    this.persistToken(res.access_token);
    this.userSignal.set(res.user);
  }

  register(payload: SignupRequest) {
    return this.api.register(payload).pipe(tap((res) => this.acceptAuthResponse(res)));
  }

  login(payload: LoginRequest) {
    return this.api.login(payload).pipe(tap((res) => this.acceptAuthResponse(res)));
  }

  logout(): void {
    if (this.tokenSignal()) {
      this.api.logout().subscribe({ error: () => undefined });
    }
    this.persistToken(null);
    this.userSignal.set(null);
  }

  clearSession(): void {
    this.persistToken(null);
    this.userSignal.set(null);
  }
}
