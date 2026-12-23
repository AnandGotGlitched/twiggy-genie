"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight, Mic, MicOff, Send, Sparkles, Wrench } from "lucide-react";
import { API_URL, fetchChatHistory, getStoredToken } from "@/lib/api";
import type { ChatMessage, PendingPreview, ToolTrace } from "@/lib/types";

interface ChatPaneProps {
  sessionId: string;
  onCartUpdate: () => void;
  onOrderUpdate: () => void;
  onPreviewUpdate: (preview: PendingPreview | null) => void;
}

interface SpeechRecognitionEventLike {
  results: ArrayLike<ArrayLike<{ transcript: string }>>;
}

interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  onresult: ((ev: SpeechRecognitionEventLike) => void) | null;
  onend: (() => void) | null;
  onerror: (() => void) | null;
  start: () => void;
  stop: () => void;
}

export default function ChatPane({
  sessionId,
  onCartUpdate,
  onOrderUpdate,
  onPreviewUpdate,
}: ChatPaneProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [listening, setListening] = useState(false);
  const [expandedTraces, setExpandedTraces] = useState<Record<string, boolean>>({});
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);

  useEffect(() => {
    let active = true;
    fetchChatHistory(sessionId)
      .then((res) => {
        if (!active) return;
        const restored: ChatMessage[] = res.messages.map((m, idx) => ({
          id: `hist-${idx}`,
          role: m.role,
          content: m.content,
          timestamp: m.timestamp,
          traces: m.tool_events?.map((te, tIdx) => ({
            id: `hist-${idx}-t-${tIdx}`,
            name: te.name,
            args: te.args,
            result: te.outcome.ok ? te.outcome.data : undefined,
            error: te.outcome.ok ? undefined : te.outcome.error,
          })),
        }));
        setMessages(restored);
      })
      .catch(() => {
        // Fresh session
      });
    return () => {
      active = false;
    };
  }, [sessionId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streaming]);

  function toggleVoiceInput() {
    if (listening && recognitionRef.current) {
      recognitionRef.current.stop();
      setListening(false);
      return;
    }

    const win = window as unknown as {
      SpeechRecognition?: new () => SpeechRecognitionLike;
      webkitSpeechRecognition?: new () => SpeechRecognitionLike;
    };
    const SpeechRec = win.SpeechRecognition || win.webkitSpeechRecognition;
    if (!SpeechRec) {
      return;
    }

    const rec = new SpeechRec();
    rec.lang = "en-IN";
    rec.interimResults = false;
    rec.onresult = (event) => {
      const transcript = event.results?.[0]?.[0]?.transcript || "";
      if (transcript) {
        setInput((prev) => (prev ? `${prev} ${transcript}` : transcript));
      }
    };
    rec.onend = () => setListening(false);
    rec.onerror = () => setListening(false);
    recognitionRef.current = rec;
    setListening(true);
    rec.start();
  }

  async function sendMessage(textToSend?: string) {
    const text = (textToSend ?? input).trim();
    if (!text || streaming) return;

    setInput("");
    setStreaming(true);

    const userMsgId = `u-${Date.now()}`;
    const assistantMsgId = `a-${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", content: text },
      { id: assistantMsgId, role: "assistant", content: "", traces: [] },
    ]);

    try {
      const token = getStoredToken();
      const res = await fetch(`${API_URL}/api/chat/stream`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ message: text, session_id: sessionId }),
      });

      if (!res.ok || !res.body) {
        throw new Error(`Chat request failed (${res.status})`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const blocks = buffer.split("\n\n");
        buffer = blocks.pop() || "";

        for (const block of blocks) {
          if (!block.trim()) continue;
          let eventName = "message";
          let rawData = "{}";
          for (const line of block.split("\n")) {
            if (line.startsWith("event: ")) eventName = line.slice(7).trim();
            else if (line.startsWith("data: ")) rawData = line.slice(6).trim();
          }

          let payload: Record<string, unknown> = {};
          try {
            payload = JSON.parse(rawData);
          } catch {
            continue;
          }

          if (eventName === "token" && typeof payload.text === "string") {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId ? { ...m, content: m.content + payload.text } : m
              )
            );
          } else if (eventName === "tool_call") {
            const trace: ToolTrace = {
              id: `tc-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
              name: String(payload.name || "tool"),
              args: (payload.args as Record<string, unknown>) || {},
            };
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId ? { ...m, traces: [...(m.traces || []), trace] } : m
              )
            );
          } else if (eventName === "tool_result") {
            const tName = String(payload.name || "");
            setMessages((prev) =>
              prev.map((m) => {
                if (m.id !== assistantMsgId) return m;
                const traces = [...(m.traces || [])];
                for (let i = traces.length - 1; i >= 0; i--) {
                  if (traces[i].name === tName && traces[i].result === undefined && !traces[i].error) {
                    traces[i] = {
                      ...traces[i],
                      result: payload.result,
                      error: typeof payload.error === "string" ? payload.error : undefined,
                    };
                    break;
                  }
                }
                return { ...m, traces };
              })
            );

            if (tName === "preview_order" && payload.result) {
              const r = payload.result as Record<string, unknown>;
              onPreviewUpdate({
                confirmation_id: String(r.confirmation_id || ""),
                total_amount: Number(r.total_amount || 0),
                eta_minutes: Number(r.eta_minutes || 0),
                requires_high_value_confirm: Boolean(r.requires_high_value_confirm),
              });
            } else if (tName === "place_order" && payload.result) {
              onPreviewUpdate(null);
            }
          } else if (eventName === "cart_update") {
            onCartUpdate();
          } else if (eventName === "order_update") {
            onOrderUpdate();
          } else if (eventName === "error" && typeof payload.message === "string") {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantMsgId
                  ? { ...m, content: m.content || `Error: ${payload.message}` }
                  : m
              )
            );
          }
        }
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Stream error";
      setMessages((prev) =>
        prev.map((m) => (m.id === assistantMsgId ? { ...m, content: `Error: ${msg}` } : m))
      );
    } finally {
      setStreaming(false);
    }
  }

  return (
    <section className="flex h-full flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-brand-500" />
          <h2 className="text-sm font-semibold text-slate-900">Genie Assistant</h2>
        </div>
        <span className="text-[11px] text-slate-500">English &amp; Hinglish · Guardrails On</span>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-4">
        {messages.length === 0 && (
          <div className="mx-auto mt-10 max-w-md rounded-2xl border border-orange-100 bg-orange-50/60 p-5 text-center">
            <p className="text-sm font-semibold text-slate-800">
              What are you craving today?
            </p>
            <p className="mt-1 text-xs text-slate-600">
              Try &ldquo;Find spicy veg biryani under ₹350&rdquo; or &ldquo;Bhai kuch light jain lunch suggest karo&rdquo;.
            </p>
          </div>
        )}

        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`flex flex-col ${msg.role === "user" ? "items-end" : "items-start"}`}
          >
            {msg.traces && msg.traces.length > 0 && (
              <div className="mb-1.5 flex max-w-[90%] flex-wrap gap-1.5">
                {msg.traces.map((trace) => {
                  const open = !!expandedTraces[trace.id];
                  return (
                    <div
                      key={trace.id}
                      className="rounded-lg border border-slate-200 bg-slate-50 text-[11px]"
                    >
                      <button
                        type="button"
                        onClick={() =>
                          setExpandedTraces((prev) => ({ ...prev, [trace.id]: !prev[trace.id] }))
                        }
                        className="flex items-center gap-1 px-2 py-1 font-medium text-slate-700 hover:text-slate-900"
                      >
                        <Wrench className="h-3 w-3 text-brand-500" />
                        <span>{trace.name}</span>
                        {trace.error ? (
                          <span className="text-red-600">· blocked</span>
                        ) : trace.result !== undefined ? (
                          <span className="text-emerald-600">· ok</span>
                        ) : (
                          <span className="text-slate-400">· running</span>
                        )}
                        {open ? (
                          <ChevronDown className="h-3 w-3" />
                        ) : (
                          <ChevronRight className="h-3 w-3" />
                        )}
                      </button>
                      {open && (
                        <div className="max-w-sm border-t border-slate-200 bg-white p-2 font-mono text-[10px] text-slate-600">
                          <div className="truncate">args: {JSON.stringify(trace.args)}</div>
                          {trace.error && (
                            <div className="mt-1 text-red-600">error: {trace.error}</div>
                          )}
                          {trace.result !== undefined && (
                            <div className="mt-1 max-h-24 overflow-auto break-all text-slate-700">
                              result: {JSON.stringify(trace.result)}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            <div
              className={`max-w-[85%] whitespace-pre-wrap rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${
                msg.role === "user"
                  ? "bg-brand-500 text-white"
                  : "border border-slate-200 bg-slate-50 text-slate-800"
              }`}
            >
              {msg.content || (streaming && msg.role === "assistant" ? "Thinking..." : "")}
            </div>
          </div>
        ))}
        <div ref={bottomRef} />
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          sendMessage();
        }}
        className="flex items-center gap-2 border-t border-slate-100 p-3"
      >
        <button
          type="button"
          onClick={toggleVoiceInput}
          title="Voice input (Web Speech API)"
          className={`rounded-xl border p-2.5 transition ${
            listening
              ? "border-red-300 bg-red-50 text-red-600"
              : "border-slate-200 text-slate-600 hover:bg-slate-50"
          }`}
        >
          {listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
        </button>

        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask Genie to find dishes, edit cart, or place order..."
          className="flex-1 rounded-xl border border-slate-200 px-3.5 py-2.5 text-sm focus:border-brand-500 focus:outline-none"
        />

        <button
          type="submit"
          disabled={streaming || !input.trim()}
          className="inline-flex items-center gap-1.5 rounded-xl bg-brand-500 px-4 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-brand-600 disabled:opacity-50"
        >
          <Send className="h-4 w-4" />
        </button>
      </form>
    </section>
  );
}
