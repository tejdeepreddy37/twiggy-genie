export type PetId = 'buddy' | 'mia' | 'pandu' | 'foxy' | 'bunny' | 'genie' | 'draco';

export type PetState =
  | 'idle'
  | 'listening'
  | 'typing'
  | 'thinking'
  | 'searching'
  | 'success'
  | 'order-placed'
  | 'sleeping';

export const ALL_PET_STATES: readonly PetState[] = [
  'idle',
  'listening',
  'typing',
  'thinking',
  'searching',
  'success',
  'order-placed',
  'sleeping',
];

export const PET_STATE_LABELS: Record<PetState, string> = {
  idle: 'Idle',
  listening: 'Listening',
  typing: 'Typing / Waiting',
  thinking: 'Thinking',
  searching: 'Searching',
  success: 'Success',
  'order-placed': 'Order Placed',
  sleeping: 'Sleeping',
};

export interface PetDefinition {
  id: PetId;
  name: string;
  title: string;
  personality: string;
  accentHex: string;
  softBgHex: string;
  monogram: string;
  /** Exact per-state high-res images available on disk. */
  stateImages: Partial<Record<PetState, string>>;
  /** Approved fallback portrait when a specific state image is not yet generated. */
  fallbackImage?: string;
}

export const PET_CATALOG: readonly PetDefinition[] = [
  {
    id: 'buddy',
    name: 'Buddy',
    title: 'The Loyal Pup',
    personality: 'Friendly · Energetic · Loyal',
    accentHex: '#ea580c',
    softBgHex: '#fff7ed',
    monogram: '🐶',
    stateImages: {
      idle: '/assets/buddy/buddy_idle.jpg',
      listening: '/assets/buddy/buddy_listening.jpg',
      typing: '/assets/buddy/buddy_typing.jpg',
      thinking: '/assets/buddy/buddy_thinking.jpg',
      searching: '/assets/buddy/buddy_searching.jpg',
      success: '/assets/buddy/buddy_success.jpg',
      'order-placed': '/assets/buddy/buddy_order_placed.jpg',
      sleeping: '/assets/buddy/buddy_sleeping.jpg',
    },
    fallbackImage: '/assets/buddy/buddy_idle.jpg',
  },
  {
    id: 'mia',
    name: 'Mia',
    title: 'The Caring Cat',
    personality: 'Curious · Smart · Playful',
    accentHex: '#db2777',
    softBgHex: '#fdf2f8',
    monogram: '🐱',
    stateImages: {
      idle: '/assets/pets/mia/mia_idle.jpg',
      typing: '/assets/pets/mia/mia_typing.jpg',
    },
    fallbackImage: '/assets/pets/mia/mia_idle.jpg',
  },
  {
    id: 'pandu',
    name: 'Pandu',
    title: 'The Chill Panda',
    personality: 'Calm · Foodie · Caring',
    accentHex: '#16a34a',
    softBgHex: '#f0fdf4',
    monogram: '🐼',
    stateImages: {},
  },
  {
    id: 'foxy',
    name: 'Foxy',
    title: 'The Smart Fox',
    personality: 'Quick · Witty · Adventurous',
    accentHex: '#d97706',
    softBgHex: '#fffbeb',
    monogram: '🦊',
    stateImages: {},
  },
  {
    id: 'bunny',
    name: 'Bunny',
    title: 'The Energetic Bunny',
    personality: 'Cheerful · Kind · Supportive',
    accentHex: '#e11d48',
    softBgHex: '#fff1f2',
    monogram: '🐰',
    stateImages: {},
  },
  {
    id: 'genie',
    name: 'Genie',
    title: 'The Helpful Genie',
    personality: 'Magical · Efficient · Helpful',
    accentHex: '#2563eb',
    softBgHex: '#eff6ff',
    monogram: '🧞',
    stateImages: {},
  },
  {
    id: 'draco',
    name: 'Draco',
    title: 'The Brave Dragon',
    personality: 'Playful · Bold · Food Maven',
    accentHex: '#7c3aed',
    softBgHex: '#f5f3ff',
    monogram: '🐲',
    stateImages: {},
  },
];

export const PET_BY_ID: Record<PetId, PetDefinition> = Object.fromEntries(
  PET_CATALOG.map((pet) => [pet.id, pet]),
) as Record<PetId, PetDefinition>;

export function isValidPetId(value: string | null | undefined): value is PetId {
  return Boolean(value && value in PET_BY_ID);
}

export function resolvePetStateImage(pet: PetDefinition, state: PetState): string | null {
  return pet.stateImages[state] ?? pet.fallbackImage ?? null;
}
