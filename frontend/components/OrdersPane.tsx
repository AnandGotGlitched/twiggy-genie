"use client";

import { Clock, Package, XCircle } from "lucide-react";
import { cancelOrder } from "@/lib/api";
import type { OrderState } from "@/lib/types";

interface OrdersPaneProps {
  orders: OrderState[];
  onOrdersChanged: () => void;
}

const TIMELINE_STAGES = [
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
] as const;

const CANCELLABLE = new Set(["PLACED", "ACCEPTED", "PREPARING"]);

export default function OrdersPane({ orders, onOrdersChanged }: OrdersPaneProps) {
  async function handleCancel(orderId: number) {
    try {
      await cancelOrder(orderId);
      onOrdersChanged();
    } catch {
      onOrdersChanged();
    }
  }

  return (
    <aside className="flex h-full flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2">
          <Package className="h-4 w-4 text-brand-500" />
          <h2 className="text-sm font-semibold text-slate-900">Live Orders</h2>
        </div>
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
          Auto-sync 5s
        </span>
      </div>

      <div className="flex-1 space-y-3 overflow-y-auto p-4">
        {orders.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
            No orders yet. Ask Genie to find food and place your first order!
          </div>
        ) : (
          orders.map((order) => {
            const isCancelled = order.status === "CANCELLED";
            const canCancel = CANCELLABLE.has(order.status);
            const stageIdx = TIMELINE_STAGES.indexOf(
              order.status as (typeof TIMELINE_STAGES)[number]
            );

            return (
              <div
                key={order.id}
                className="rounded-xl border border-slate-200 bg-slate-50/60 p-3.5"
              >
                <div className="mb-2 flex items-center justify-between">
                  <span className="text-xs font-bold text-slate-800">
                    Order #{order.id} · {order.restaurant_id}
                  </span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                      isCancelled
                        ? "bg-red-100 text-red-700"
                        : order.status === "DELIVERED"
                          ? "bg-emerald-100 text-emerald-700"
                          : "bg-amber-100 text-amber-800"
                    }`}
                  >
                    {order.status}
                  </span>
                </div>

                {!isCancelled && (
                  <div className="mb-3 flex items-center gap-1">
                    {TIMELINE_STAGES.map((stage, idx) => {
                      const active = stageIdx >= idx;
                      return (
                        <div key={stage} className="flex-1">
                          <div
                            title={stage}
                            className={`h-1.5 rounded-full transition-colors ${
                              active ? "bg-brand-500" : "bg-slate-200"
                            }`}
                          />
                        </div>
                      );
                    })}
                  </div>
                )}

                <ul className="mb-2 space-y-1 text-xs text-slate-600">
                  {order.items.map((item) => (
                    <li key={item.id} className="flex justify-between">
                      <span>
                        {item.quantity}x {item.dish_name}
                      </span>
                      <span>₹{item.quantity * item.unit_price}</span>
                    </li>
                  ))}
                </ul>

                <div className="flex items-center justify-between border-t border-slate-200/80 pt-2 text-xs">
                  <div className="flex items-center gap-2 text-slate-600">
                    <span className="font-semibold text-slate-900">₹{order.total_amount}</span>
                    {order.eta_minutes !== null && !isCancelled && (
                      <span className="flex items-center gap-1 text-[11px] text-slate-500">
                        <Clock className="h-3 w-3" /> {order.eta_minutes}m
                      </span>
                    )}
                  </div>

                  {canCancel && (
                    <button
                      type="button"
                      onClick={() => handleCancel(order.id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-white px-2 py-1 text-[11px] font-medium text-red-600 hover:bg-red-50"
                    >
                      <XCircle className="h-3 w-3" />
                      Cancel
                    </button>
                  )}
                </div>
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
}
