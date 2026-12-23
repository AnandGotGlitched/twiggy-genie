import type { CartState, OrderState, UserProfile } from "./types";

export const API_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

const TOKEN_KEY = "twiggy_genie_token";

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string): void {
  if (typeof window !== "undefined") {
    localStorage.setItem(TOKEN_KEY, token);
  }
}

export function clearStoredToken(): void {
  if (typeof window !== "undefined") {
    localStorage.removeItem(TOKEN_KEY);
  }
}

export class ApiError extends Error {
  status: number;
  code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(init.headers);
  if (!headers.has("Content-Type") && init.body) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const res = await fetch(`${API_URL}${path}`, { ...init, headers });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    let code: string | undefined;
    try {
      const data = await res.json();
      if (data?.detail?.message) {
        msg = data.detail.message;
        code = data.detail.code;
      } else if (typeof data?.detail === "string") {
        msg = data.detail;
      }
    } catch {
      // ignore json parse errors
    }
    throw new ApiError(msg, res.status, code);
  }
  return res.json() as Promise<T>;
}

export async function login(email: string, password: string): Promise<{ token: string; user: UserProfile }> {
  return apiFetch("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export async function register(payload: {
  email: string;
  password: string;
  name: string;
  city?: string;
  diet?: string;
  allergens?: string[];
  budget?: number | null;
  default_address?: string;
}): Promise<{ token: string; user: UserProfile }> {
  return apiFetch("/api/auth/register", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function fetchMe(): Promise<UserProfile> {
  return apiFetch("/api/auth/me");
}

export async function updateProfile(payload: {
  name?: string;
  city?: string | null;
  default_address?: string | null;
  diet?: string | null;
  allergens?: string[];
  budget?: number | null;
}): Promise<UserProfile> {
  return apiFetch("/api/auth/profile", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function fetchOrders(): Promise<{ orders: OrderState[]; count: number }> {
  return apiFetch("/api/orders");
}

export async function cancelOrder(orderId: number): Promise<OrderState> {
  return apiFetch(`/api/orders/${orderId}/cancel`, { method: "POST" });
}

export async function fetchCart(): Promise<CartState> {
  return apiFetch("/api/cart");
}

export async function updateCartItem(itemId: number, quantity: number): Promise<CartState> {
  return apiFetch(`/api/cart/items/${itemId}`, {
    method: "PATCH",
    body: JSON.stringify({ quantity }),
  });
}

export async function removeCartItem(itemId: number): Promise<CartState> {
  return apiFetch(`/api/cart/items/${itemId}`, { method: "DELETE" });
}

export async function clearCart(): Promise<CartState> {
  return apiFetch("/api/cart", { method: "DELETE" });
}

export async function fetchChatHistory(
  sessionId: string
): Promise<{ session_id: string; messages: Array<{ role: "user" | "assistant"; content: string; timestamp?: string; tool_events?: Array<{ name: string; args: Record<string, unknown>; outcome: { ok: boolean; data?: unknown; error?: string } }> }> }> {
  return apiFetch(`/api/chat/history?session_id=${encodeURIComponent(sessionId)}`);
}
