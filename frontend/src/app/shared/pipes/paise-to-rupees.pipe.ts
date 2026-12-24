import { Pipe, PipeTransform } from '@angular/core';

@Pipe({
  name: 'paiseToRupees',
  standalone: true,
})
export class PaiseToRupeesPipe implements PipeTransform {
  transform(paise: number | null | undefined): string {
    if (paise === null || paise === undefined || Number.isNaN(paise)) {
      return '—';
    }
    const rupees = paise / 100;
    return `₹${rupees.toLocaleString('en-IN', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}`;
  }
}
