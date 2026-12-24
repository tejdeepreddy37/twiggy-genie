import { Routes } from '@angular/router';
import { authGuard } from './core/auth/auth.guard';
import { AuthPageComponent } from './features/auth/auth-page.component';
import { WorkspaceComponent } from './features/workspace/workspace.component';

export const routes: Routes = [
  { path: 'auth', component: AuthPageComponent },
  { path: 'app', component: WorkspaceComponent, canActivate: [authGuard] },
  { path: '', redirectTo: 'app', pathMatch: 'full' },
  { path: '**', redirectTo: 'app' },
];
