"use client";

import { useEffect, useState, type FormEvent } from "react";
import {
  Check,
  ChevronDown,
  Headphones,
  LifeBuoy,
  MessageSquareText,
  Send,
} from "lucide-react";

import ProfilePageHeader from "@/components/profile/ProfilePageHeader";
import { useAuth } from "@/lib/auth-context";

type SupportRequest = {
  id: string;
  category: string;
  subject: string;
  message: string;
  status: "OPEN";
  createdAt: string;
};

const faqs = [
  {
    question: "Does ForexAI hold my trading funds?",
    answer:
      "No. ForexAI is not a broker. Your funds remain in your connected broker account.",
  },
  {
    question: "Is a 70% AI confidence score a guaranteed win?",
    answer:
      "No. It is an analysis threshold and never a guaranteed probability of profit.",
  },
  {
    question: "Where is my MT5 password stored?",
    answer:
      "It is submitted only for a connection request and is not stored by the ForexAI account API.",
  },
  {
    question: "How many MT5 accounts can I connect?",
    answer:
      "Starter supports 1, Pro supports 2, and Ultimate supports up to 5 accounts.",
  },
];

export default function SupportPageClient() {
  const { user } = useAuth();
  const [requests, setRequests] = useState<SupportRequest[]>([]);
  const [category, setCategory] = useState("Technical");
  const [subject, setSubject] = useState("");
  const [messageText, setMessageText] = useState("");
  const [successMessage, setSuccessMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");

  const storageKey = user ? `forex-ai-support-requests:${user.id}` : "";

  useEffect(() => {
    if (!storageKey) return;
    const stored = window.localStorage.getItem(storageKey);
    if (!stored) return;

    try {
      setRequests(JSON.parse(stored) as SupportRequest[]);
    } catch {
      window.localStorage.removeItem(storageKey);
    }
  }, [storageKey]);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!storageKey) return;

    setSuccessMessage("");
    setErrorMessage("");

    if (subject.trim().length < 4) {
      setErrorMessage("Please enter a clear support subject.");
      return;
    }

    if (messageText.trim().length < 15) {
      setErrorMessage("Please provide at least 15 characters of detail.");
      return;
    }

    const request: SupportRequest = {
      id: crypto.randomUUID(),
      category,
      subject: subject.trim(),
      message: messageText.trim(),
      status: "OPEN",
      createdAt: new Date().toISOString(),
    };

    const next = [request, ...requests];
    setRequests(next);
    window.localStorage.setItem(storageKey, JSON.stringify(next));
    setSubject("");
    setMessageText("");
    setSuccessMessage("Support request saved locally.");
    window.setTimeout(() => setSuccessMessage(""), 2500);
  }

  if (!user) return null;

  return (
    <div className="pb-10">
      <ProfilePageHeader
        title="Support Center"
        subtitle="Find answers or prepare a support request for your account."
      />

      <section className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5">
        <div className="flex items-center gap-2">
          <LifeBuoy size={19} className="text-[#4f8cff]" />
          <h2 className="font-bold">Frequently Asked Questions</h2>
        </div>
        <div className="mt-4 space-y-3">
          {faqs.map((item) => (
            <details key={item.question} className="group rounded-2xl bg-[#091323] p-4">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-3 text-sm font-semibold">
                <span>{item.question}</span>
                <ChevronDown
                  size={16}
                  className="shrink-0 text-[#8294af] transition group-open:rotate-180"
                />
              </summary>
              <p className="mt-3 text-[11px] leading-5 text-[#8294af]">
                {item.answer}
              </p>
            </details>
          ))}
        </div>
      </section>

      <form
        onSubmit={handleSubmit}
        className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5"
      >
        <div className="flex items-center gap-2">
          <Headphones size={19} className="text-[#00d9b5]" />
          <h2 className="font-bold">Contact Support</h2>
        </div>

        <div className="mt-5 space-y-4">
          <label className="block">
            <span className="text-xs font-semibold text-[#b7c3d4]">Category</span>
            <select
              value={category}
              onChange={(event) => setCategory(event.target.value)}
              className="mt-2 h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] px-4 text-sm text-white outline-none focus:border-[#00d9b5]/60"
            >
              <option>Technical</option>
              <option>Subscription</option>
              <option>MT5 Connection</option>
              <option>Trading and Risk</option>
              <option>Account and Security</option>
            </select>
          </label>

          <label className="block">
            <span className="text-xs font-semibold text-[#b7c3d4]">Subject</span>
            <div className="relative mt-2">
              <MessageSquareText
                size={17}
                className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-[#8294af]"
              />
              <input
                value={subject}
                onChange={(event) => setSubject(event.target.value)}
                placeholder="Briefly describe the issue"
                className="h-12 w-full rounded-xl border border-[#1d2c45] bg-[#091323] pl-11 pr-4 text-sm text-white outline-none placeholder:text-[#55657d] focus:border-[#00d9b5]/60"
              />
            </div>
          </label>

          <label className="block">
            <span className="text-xs font-semibold text-[#b7c3d4]">Message</span>
            <textarea
              value={messageText}
              onChange={(event) => setMessageText(event.target.value)}
              placeholder="Explain what happened and what you expected."
              rows={6}
              className="mt-2 w-full resize-none rounded-xl border border-[#1d2c45] bg-[#091323] p-4 text-sm text-white outline-none placeholder:text-[#55657d] focus:border-[#00d9b5]/60"
            />
          </label>
        </div>

        {errorMessage && (
          <div className="mt-4 rounded-xl border border-[#ff5263]/25 bg-[#ff5263]/10 p-3 text-xs text-[#ff9aa5]">
            {errorMessage}
          </div>
        )}

        <button
          type="submit"
          className="mt-5 flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-[#00d9b5] text-sm font-bold text-[#04120f]"
        >
          {successMessage ? (
            <>
              <Check size={18} /> {successMessage}
            </>
          ) : (
            <>
              <Send size={18} /> Save Support Request
            </>
          )}
        </button>
      </form>

      {requests.length > 0 && (
        <section className="mt-5 rounded-[24px] border border-[#1d2c45] bg-[#0c1628] p-5">
          <h2 className="font-bold">Recent Requests</h2>
          <div className="mt-4 space-y-3">
            {requests.slice(0, 3).map((request) => (
              <div key={request.id} className="rounded-2xl bg-[#091323] p-4">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-semibold">{request.subject}</p>
                    <p className="mt-1 text-[10px] text-[#8294af]">
                      {request.category} · {new Date(request.createdAt).toLocaleString()}
                    </p>
                  </div>
                  <span className="rounded-full bg-[#ffad32]/10 px-2 py-1 text-[9px] font-bold text-[#ffad32]">
                    {request.status}
                  </span>
                </div>
              </div>
            ))}
          </div>
          <p className="mt-3 text-[10px] leading-5 text-[#8294af]">
            Requests are saved locally until the support ticket backend is added.
          </p>
        </section>
      )}
    </div>
  );
}
