"use client";

import { AlertTriangle, CheckCircle2, Clock, Minus, Plus, ShoppingBag, Trash2 } from "lucide-react";
import { clearCart, removeCartItem, updateCartItem } from "@/lib/api";
import type { CartState, PendingPreview } from "@/lib/types";

interface CartPaneProps {
  cart: CartState;
  pendingPreview: PendingPreview | null;
  onCartChanged: () => void;
}

export default function CartPane({ cart, pendingPreview, onCartChanged }: CartPaneProps) {
  const isHighValue = cart.total_amount > 2000;

  async function handleQty(itemId: number, nextQty: number) {
    try {
      await updateCartItem(itemId, nextQty);
    } finally {
      onCartChanged();
    }
  }

  async function handleRemove(itemId: number) {
    try {
      await removeCartItem(itemId);
    } finally {
      onCartChanged();
    }
  }

  async function handleClear() {
    try {
      await clearCart();
    } finally {
      onCartChanged();
    }
  }

  return (
    <aside className="flex h-full flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2">
          <ShoppingBag className="h-4 w-4 text-brand-500" />
          <h2 className="text-sm font-semibold text-slate-900">Live Cart</h2>
        </div>
        {cart.items.length > 0 && (
          <button
            type="button"
            onClick={handleClear}
            className="text-xs font-medium text-slate-500 hover:text-red-600"
          >
            Clear
          </button>
        )}
      </div>

      <div className="flex-1 space-y-3 overflow-y-auto p-4">
        {pendingPreview && cart.items.length > 0 && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
            <div className="flex items-center gap-1.5 font-semibold">
              <CheckCircle2 className="h-4 w-4 text-amber-600" />
              Awaiting Order Confirmation
            </div>
            <p className="mt-1 text-[11px] text-amber-800">
              Say &ldquo;yes&rdquo; in chat to confirm order (ID:{" "}
              <span className="font-mono">{pendingPreview.confirmation_id.slice(0, 8)}…</span>).
            </p>
          </div>
        )}

        {isHighValue && (
          <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-800">
            <div className="flex items-center gap-1.5 font-semibold">
              <AlertTriangle className="h-4 w-4 text-red-600" />
              High-Value Order (&gt; ₹2,000)
            </div>
            <p className="mt-1 text-[11px]">
              Requires explicit second confirmation before placement.
            </p>
          </div>
        )}

        {cart.items.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
            Your cart is empty. Ask Genie to add dishes!
          </div>
        ) : (
          <>
            <div className="rounded-xl bg-slate-50 px-3 py-2">
              <div className="text-xs font-semibold text-slate-900">
                {cart.restaurant_name || cart.restaurant_id}
              </div>
              {cart.eta_minutes !== null && (
                <div className="mt-0.5 flex items-center gap-1 text-[11px] text-slate-500">
                  <Clock className="h-3 w-3" /> Est. {cart.eta_minutes} mins
                </div>
              )}
            </div>

            <div className="space-y-2.5">
              {cart.items.map((item) => (
                <div
                  key={item.id}
                  className="rounded-xl border border-slate-200 p-3"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="text-xs font-semibold text-slate-900">
                        {item.dish_name}
                      </div>
                      <div className="mt-1 flex flex-wrap gap-1">
                        {item.veg_type && (
                          <span
                            className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                              item.veg_type === "veg"
                                ? "bg-emerald-50 text-emerald-700"
                                : item.veg_type === "egg"
                                  ? "bg-amber-50 text-amber-700"
                                  : "bg-red-50 text-red-700"
                            }`}
                          >
                            {item.veg_type}
                          </span>
                        )}
                        {item.jain_friendly && (
                          <span className="rounded bg-teal-50 px-1.5 py-0.5 text-[10px] font-medium text-teal-700">
                            jain
                          </span>
                        )}
                        {(item.allergens || []).map((a) => (
                          <span
                            key={a}
                            className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600"
                          >
                            {a}
                          </span>
                        ))}
                      </div>
                    </div>

                    <button
                      type="button"
                      onClick={() => handleRemove(item.id)}
                      className="text-slate-400 hover:text-red-600"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>

                  <div className="mt-2.5 flex items-center justify-between">
                    <div className="inline-flex items-center rounded-lg border border-slate-200">
                      <button
                        type="button"
                        onClick={() => handleQty(item.id, item.quantity - 1)}
                        className="px-2 py-1 text-slate-600 hover:bg-slate-50"
                      >
                        <Minus className="h-3 w-3" />
                      </button>
                      <span className="px-2.5 text-xs font-semibold">{item.quantity}</span>
                      <button
                        type="button"
                        onClick={() => handleQty(item.id, item.quantity + 1)}
                        className="px-2 py-1 text-slate-600 hover:bg-slate-50"
                      >
                        <Plus className="h-3 w-3" />
                      </button>
                    </div>
                    <span className="text-xs font-bold text-slate-900">₹{item.line_total}</span>
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
      </div>

      <div className="border-t border-slate-100 bg-slate-50/70 px-4 py-3">
        <div className="flex items-center justify-between text-sm">
          <span className="font-medium text-slate-600">Subtotal</span>
          <span
            className={`font-bold ${isHighValue ? "text-red-600" : "text-slate-900"}`}
          >
            ₹{cart.total_amount}
          </span>
        </div>
      </div>
    </aside>
  );
}
