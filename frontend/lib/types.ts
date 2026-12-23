export type DietType = "veg" | "jain" | "eggetarian" | "nonveg";

export interface UserProfile {
  id: number;
  email: string;
  name: string;
  diet: DietType | string | null;
  allergens: string[];
  city: string | null;
  budget: number | null;
  lat?: number | null;
  lng?: number | null;
  default_address: string | null;
}

export interface CartItem {
  id: number;
  dish_id: string;
  dish_name: string;
  veg_type?: string | null;
  jain_friendly?: boolean;
  allergens?: string[];
  quantity: number;
  unit_price: number;
  line_total: number;
}

export interface CartState {
  cart_id: number | null;
  restaurant_id: string | null;
  restaurant_name: string | null;
  eta_minutes: number | null;
  items: CartItem[];
  total_amount: number;
}

export interface OrderItem {
  id: number;
  dish_id: string;
  dish_name: string;
  quantity: number;
  unit_price: number;
}

export interface OrderState {
  id: number;
  user_id: number;
  restaurant_id: string;
  status: "PLACED" | "ACCEPTED" | "PREPARING" | "OUT_FOR_DELIVERY" | "DELIVERED" | "CANCELLED" | string;
  total_amount: number;
  delivery_address: string;
  eta_minutes: number | null;
  created_at: string;
  items: OrderItem[];
}

export interface ToolTrace {
  id: string;
  name: string;
  args: Record<string, unknown>;
  result?: unknown;
  error?: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  timestamp?: string;
  traces?: ToolTrace[];
}

export interface PendingPreview {
  confirmation_id: string;
  total_amount: number;
  eta_minutes: number;
  requires_high_value_confirm: boolean;
}
