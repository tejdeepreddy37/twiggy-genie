export type DietType = 'veg' | 'jain' | 'eggetarian' | 'nonveg';
export type VegType = 'veg' | 'egg' | 'nonveg';
export type OrderStatus =
  | 'PLACED'
  | 'ACCEPTED'
  | 'PREPARING'
  | 'OUT_FOR_DELIVERY'
  | 'DELIVERED'
  | 'CANCELLED';

export const ALLOWED_ALLERGENS = [
  'dairy',
  'egg',
  'gluten',
  'peanut',
  'shellfish',
  'soy',
  'tree_nut',
] as const;

export const ALLOWED_CITIES = [
  'Bengaluru',
  'Mumbai',
  'Delhi',
  'Hyderabad',
  'Chennai',
  'Pune',
] as const;

export interface ProfileOut {
  diet: DietType;
  allergens: string[];
  default_budget_paise: number | null;
  default_city: string | null;
  default_lat: number | null;
  default_lng: number | null;
  default_address: string | null;
  version: number;
}

export interface ProfileCreateOrUpdate {
  diet?: DietType;
  allergens?: string[];
  default_budget_paise?: number | null;
  default_city?: string | null;
  default_lat?: number | null;
  default_lng?: number | null;
  default_address?: string | null;
}

export interface UserOut {
  id: string;
  email: string;
  created_at: string;
  profile: ProfileOut;
}

export interface AuthTokenResponse {
  access_token: string;
  token_type: 'bearer';
  expires_at: string;
  user: UserOut;
}

export interface SignupRequest {
  email: string;
  password: string;
  profile: ProfileCreateOrUpdate;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface RestaurantSummary {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  lat: number;
  lng: number;
  rating: number;
  open_hours: string;
  is_open: boolean;
  price_band: number;
  estimated_travel_minutes?: number | null;
  min_eta_minutes?: number | null;
}

export interface RestaurantListResponse {
  items: RestaurantSummary[];
  total: number;
}

export interface DishOut {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price_paise: number;
  prep_minutes: number;
  rating: number;
}

export interface MenuResponse {
  restaurant: RestaurantSummary;
  dishes: DishOut[];
}

export interface CartRestaurantBrief {
  id: string;
  name: string;
  city: string;
  is_open: boolean;
}

export interface CartItemOut {
  dish_id: string;
  name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  unit_price_paise: number;
  quantity: number;
  line_total_paise: number;
}

export interface CartOut {
  cart_id: string;
  version: number;
  restaurant_id: string | null;
  restaurant: CartRestaurantBrief | null;
  items: CartItemOut[];
  total_paise: number;
}

export interface ClearCartResponse {
  cart_id: string;
  version: number;
  cleared: boolean;
}

export interface EffectiveRestrictions {
  diet: DietType;
  allergens: string[];
  max_budget_paise: number | null;
  city?: string;
}

export interface EtaBreakdown {
  distance_km: number;
  prep_minutes: number;
  travel_minutes: number;
  eta_minutes: number;
}

export interface OrderPreviewItemOut {
  dish_id: string;
  name: string;
  quantity: number;
  unit_price_paise: number;
  line_total_paise: number;
  prep_minutes: number;
}

export interface OrderPreviewResponse {
  confirmation_token: string;
  snapshot_hash: string;
  cart_version: number;
  profile_version: number;
  session_id: string | null;
  session_version: number | null;
  effective_restrictions: EffectiveRestrictions;
  restaurant: CartRestaurantBrief;
  items: OrderPreviewItemOut[];
  total_paise: number;
  delivery_address: string;
  delivery_lat: number;
  delivery_lng: number;
  eta: EtaBreakdown;
  requires_high_value_ack: boolean;
  expires_at: string;
}

export interface HighValueAckResponse {
  confirmation_token: string;
  snapshot_hash: string;
  acknowledged: boolean;
  high_value_ack_granted_at: string;
}

export interface OrderItemOut {
  dish_id: string;
  dish_name_snapshot: string;
  unit_price_paise: number;
  quantity: number;
  line_total_paise: number;
}

export interface OrderOut {
  id: string;
  restaurant_id: string;
  restaurant_name: string;
  status: OrderStatus;
  total_paise: number;
  delivery_address: string;
  delivery_lat: number;
  delivery_lng: number;
  prep_minutes: number;
  eta_minutes: number;
  items: OrderItemOut[];
  created_at: string;
  updated_at: string;
}

export interface OrderListResponse {
  items: OrderOut[];
  total: number;
}

export interface CancelOrderResponse {
  order_id: string;
  cancelled: boolean;
  status: OrderStatus;
  refunded_paise: number;
  simulated_order_total_paise: number;
  reason?: string | null;
}

export interface ConversationSessionOut {
  id: string;
  user_id: string;
  effective_diet: DietType | null;
  extra_allergens: string[];
  max_budget_paise: number | null;
  version: number;
  expires_at: string;
  updated_at: string;
}

export interface ConversationSummaryOut {
  id: string;
  version: number;
  effective_diet: DietType | null;
  extra_allergens: string[];
  max_budget_paise: number | null;
  expires_at: string;
  updated_at: string;
  message_count: number;
  last_message_preview: string | null;
}

export interface ConversationListResponse {
  items: ConversationSummaryOut[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface ConversationMessageOut {
  id: string;
  session_id: string;
  sequence_no: number;
  role: 'user' | 'assistant';
  content: string;
  client_message_id: string | null;
  created_at: string;
}

export interface ConversationDetailResponse {
  session: ConversationSessionOut;
  effective_restrictions: EffectiveRestrictions;
  messages: ConversationMessageOut[];
  total_messages: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface ChatToolActionOut {
  tool_name: string;
  status: 'ok' | 'error';
  summary: string | null;
}

export interface ChatUsageOut {
  input_tokens: number;
  output_tokens: number;
}

export interface ChatResponse {
  api_version: 'v1';
  session_id: string;
  session_version: number;
  user_message_id: string;
  assistant_message_id: string;
  sequence_no: number;
  reply: string;
  tool_actions: ChatToolActionOut[];
  preview: OrderPreviewResponse | null;
  cart: CartOut | null;
  usage: ChatUsageOut;
  effective_restrictions: EffectiveRestrictions;
  turn_status?: 'completed' | 'partial' | 'timed_out' | 'failed';
  deduplicated: boolean;
}
