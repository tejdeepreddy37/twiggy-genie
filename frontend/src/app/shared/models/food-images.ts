/**
 * Maps real backend cuisine names and dish names to locally bundled,
 * cohesive Nano Banana food photography stored in public/assets/food/.
 * Never hotlinks external URLs.
 */

export const FOOD_IMAGE_PATHS = {
  southIndian: '/assets/food/south-indian.jpg',
  northIndian: '/assets/food/north-indian.jpg',
  chinese: '/assets/food/chinese.jpg',
  healthy: '/assets/food/healthy.jpg',
  biryani: '/assets/food/biryani.jpg',
  streetFood: '/assets/food/street-food.jpg',
  desserts: '/assets/food/desserts.jpg',
  ambience: '/assets/food/restaurant-ambience.jpg',
  authHero: '/assets/food/auth-hero.jpg',
} as const;

export function resolveCuisineImage(cuisine?: string | null, restaurantName?: string | null): string {
  const hay = `${cuisine || ''} ${restaurantName || ''}`.toLowerCase();
  if (hay.includes('south') || hay.includes('dosa') || hay.includes('idli') || hay.includes('udupi') || hay.includes('tiffins')) {
    return FOOD_IMAGE_PATHS.southIndian;
  }
  if (hay.includes('biryani') || hay.includes('hyderabadi') || hay.includes('pulao') || hay.includes('mughlai')) {
    return FOOD_IMAGE_PATHS.biryani;
  }
  if (hay.includes('chinese') || hay.includes('asian') || hay.includes('noodle') || hay.includes('wok') || hay.includes('pan-asian') || hay.includes('dimsum')) {
    return FOOD_IMAGE_PATHS.chinese;
  }
  if (hay.includes('healthy') || hay.includes('salad') || hay.includes('bowl') || hay.includes('millet') || hay.includes('fit') || hay.includes('green')) {
    return FOOD_IMAGE_PATHS.healthy;
  }
  if (hay.includes('chaat') || hay.includes('street') || hay.includes('snack') || hay.includes('cafe') || hay.includes('juice') || hay.includes('sandwich')) {
    return FOOD_IMAGE_PATHS.streetFood;
  }
  if (hay.includes('dessert') || hay.includes('sweet') || hay.includes('bakery') || hay.includes('mithai') || hay.includes('ice cream')) {
    return FOOD_IMAGE_PATHS.desserts;
  }
  if (hay.includes('north') || hay.includes('punjabi') || hay.includes('paneer') || hay.includes('tandoor') || hay.includes('curry') || hay.includes('thali') || hay.includes('tadka')) {
    return FOOD_IMAGE_PATHS.northIndian;
  }
  return FOOD_IMAGE_PATHS.ambience;
}

export function resolveDishImage(dishName?: string | null, cuisine?: string | null): string {
  const name = (dishName || '').toLowerCase();
  if (
    name.includes('dosa') ||
    name.includes('idli') ||
    name.includes('vada') ||
    name.includes('uttapam') ||
    name.includes('pongal') ||
    name.includes('upma') ||
    name.includes('poha') ||
    name.includes('sambar')
  ) {
    return FOOD_IMAGE_PATHS.southIndian;
  }
  if (name.includes('biryani') || name.includes('pulao') || name.includes('fried rice')) {
    return FOOD_IMAGE_PATHS.biryani;
  }
  if (
    name.includes('noodle') ||
    name.includes('manchurian') ||
    name.includes('momos') ||
    name.includes('dumpling') ||
    name.includes('hakka') ||
    name.includes('spring roll')
  ) {
    return FOOD_IMAGE_PATHS.chinese;
  }
  if (
    name.includes('salad') ||
    name.includes('bowl') ||
    name.includes('quinoa') ||
    name.includes('millet') ||
    name.includes('khichdi') ||
    name.includes('sprout') ||
    name.includes('fruit') ||
    name.includes('juice') ||
    name.includes('smoothie')
  ) {
    return FOOD_IMAGE_PATHS.healthy;
  }
  if (
    name.includes('chaat') ||
    name.includes('puri') ||
    name.includes('samosa') ||
    name.includes('sandwich') ||
    name.includes('wrap') ||
    name.includes('roll') ||
    name.includes('pakora') ||
    name.includes('burger') ||
    name.includes('vada pav')
  ) {
    return FOOD_IMAGE_PATHS.streetFood;
  }
  if (
    name.includes('jamun') ||
    name.includes('rasmalai') ||
    name.includes('kheer') ||
    name.includes('halwa') ||
    name.includes('brownie') ||
    name.includes('cake') ||
    name.includes('dessert') ||
    name.includes('payasam') ||
    name.includes('lassi')
  ) {
    return FOOD_IMAGE_PATHS.desserts;
  }
  if (
    name.includes('paneer') ||
    name.includes('dal') ||
    name.includes('naan') ||
    name.includes('roti') ||
    name.includes('paratha') ||
    name.includes('butter') ||
    name.includes('curry') ||
    name.includes('tikka') ||
    name.includes('masala') ||
    name.includes('chole') ||
    name.includes('rajma')
  ) {
    return FOOD_IMAGE_PATHS.northIndian;
  }
  return resolveCuisineImage(cuisine, dishName);
}
