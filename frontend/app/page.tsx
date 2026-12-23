"use client";

import { useCallback, useEffect, useState } from "react";
import { LogOut, Sparkles, User as UserIcon } from "lucide-react";
import AuthScreen from "@/components/AuthScreen";
import CartPane from "@/components/CartPane";
import ChatPane from "@/components/ChatPane";
import OrdersPane from "@/components/OrdersPane";
import ProfileDrawer from "@/components/ProfileDrawer";
import {
  clearStoredToken,
  fetchCart,
  fetchMe,
  fetchOrders,
  getStoredToken,
} from "@/lib/api";
import type { CartState, OrderState, PendingPreview, UserProfile } from "@/lib/types";

const EMPTY_CART: CartState = {
  cart_id: null,
  restaurant_id: null,
  restaurant_name: null,
  eta_minutes: null,
  items: [],
  total_amount: 0,
};

export default function HomePage() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [mobileTab, setMobileTab] = useState<"orders" | "chat" | "cart">("chat");
  const [sessionId, setSessionId] = useState("default-session");
  const [orders, setOrders] = useState<OrderState[]>([]);
  const [cart, setCart] = useState<CartState>(EMPTY_CART);
  const [pendingPreview, setPendingPreview] = useState<PendingPreview | null>(null);

  useEffect(() => {
    const storedSid = localStorage.getItem("twiggy_genie_session_id");
    if (storedSid) {
      setSessionId(storedSid);
    } else {
      const fresh = `sess-${Math.random().toString(36).slice(2, 10)}`;
      localStorage.setItem("twiggy_genie_session_id", fresh);
      setSessionId(fresh);
    }

    const token = getStoredToken();
    if (!token) {
      setAuthChecked(true);
      return;
    }
    fetchMe()
      .then((me) => setUser(me))
      .catch(() => clearStoredToken())
      .finally(() => setAuthChecked(true));
  }, []);

  const refreshOrders = useCallback(async () => {
    if (!user) return;
    try {
      const res = await fetchOrders();
      setOrders(res.orders);
    } catch {
      // ignore transient poll errors
    }
  }, [user]);

  const refreshCart = useCallback(async () => {
    if (!user) return;
    try {
      const res = await fetchCart();
      setCart(res);
    } catch {
      // ignore transient errors
    }
  }, [user]);

  useEffect(() => {
    if (!user) return;
    refreshOrders();
    refreshCart();
    const timer = setInterval(refreshOrders, 5000);
    return () => clearInterval(timer);
  }, [user, refreshOrders, refreshCart]);

  function handleLogout() {
    clearStoredToken();
    setUser(null);
    setOrders([]);
    setCart(EMPTY_CART);
    setPendingPreview(null);
  }

  if (!authChecked) {
    return (
      <div className="flex min-h-screen items-center justify-center text-sm text-slate-500">
        Loading Twiggy Genie...
      </div>
    );
  }

  if (!user) {
    return <AuthScreen onAuthenticated={(u) => setUser(u)} />;
  }

  return (
    <div className="flex h-screen flex-col bg-slate-50">
      <header className="flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 lg:px-6">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-brand-500 text-white">
            <Sparkles className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-base font-bold text-slate-900">Twiggy Genie</h1>
            <p className="text-[11px] text-slate-500">
              {user.city || "Bengaluru"} · {user.diet || "any"}
              {user.allergens?.length ? ` · no ${user.allergens.join(", ")}` : ""}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setProfileOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <UserIcon className="h-3.5 w-3.5" />
            Profile
          </button>
          <button
            type="button"
            onClick={handleLogout}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50"
          >
            <LogOut className="h-3.5 w-3.5" />
            Logout
          </button>
        </div>
      </header>

      <div className="grid grid-cols-3 border-b border-slate-200 bg-white text-xs font-medium lg:hidden">
        {(["orders", "chat", "cart"] as const).map((tab) => (
          <button
            key={tab}
            type="button"
            onClick={() => setMobileTab(tab)}
            className={`py-2.5 capitalize ${
              mobileTab === tab
                ? "border-b-2 border-brand-500 text-brand-600"
                : "text-slate-500"
            }`}
          >
            {tab === "cart" ? `Cart (${cart.items.length})` : tab === "orders" ? `Orders (${orders.length})` : "Genie Chat"}
          </button>
        ))}
      </div>

      <main className="grid min-h-0 flex-1 grid-cols-1 gap-4 p-4 lg:grid-cols-12">
        <div className={`min-h-0 lg:col-span-3 ${mobileTab === "orders" ? "block" : "hidden lg:block"}`}>
          <OrdersPane orders={orders} onOrdersChanged={refreshOrders} />
        </div>
        <div className={`min-h-0 lg:col-span-6 ${mobileTab === "chat" ? "block" : "hidden lg:block"}`}>
          <ChatPane
            sessionId={sessionId}
            onCartUpdate={refreshCart}
            onOrderUpdate={refreshOrders}
            onPreviewUpdate={setPendingPreview}
          />
        </div>
        <div className={`min-h-0 lg:col-span-3 ${mobileTab === "cart" ? "block" : "hidden lg:block"}`}>
          <CartPane
            cart={cart}
            pendingPreview={pendingPreview}
            onCartChanged={refreshCart}
          />
        </div>
      </main>

      <ProfileDrawer
        user={user}
        open={profileOpen}
        onClose={() => setProfileOpen(false)}
        onUpdated={(u) => setUser(u)}
      />
    </div>
  );
}
