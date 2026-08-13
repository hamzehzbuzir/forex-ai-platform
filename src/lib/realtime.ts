"use client";

import {
  clearApiSession,
  readApiSession,
  refreshApiSession,
} from "@/lib/forex-api";

export const REALTIME_UPDATE_EVENT =
  "forex-ai-realtime-update";

export type RealtimeTopic =
  | "accounts"
  | "positions"
  | "trades"
  | "analytics"
  | "signals";

export type RealtimeUpdate = {
  topics: RealtimeTopic[];
};

type RealtimeHandlers = {
  onConnected: () => void;
  onDisconnected: () => void;
};

function dispatchUpdate(update: RealtimeUpdate) {
  window.dispatchEvent(
    new CustomEvent<RealtimeUpdate>(
      REALTIME_UPDATE_EVENT,
      { detail: update },
    ),
  );
}

function parseEventBlock(block: string) {
  const lines = block.split("\n");
  let eventName = "message";
  const dataLines: string[] = [];

  for (const line of lines) {
    if (line.startsWith(":")) continue;
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trimStart());
    }
  }

  if (!dataLines.length || eventName !== "update") {
    return;
  }

  // A single unparseable frame must not take the stream down with it: this
  // runs inside the read loop, so throwing here aborts the reader and forces
  // a full reconnect. Skip the bad frame and keep reading.
  let parsed: Partial<RealtimeUpdate>;
  try {
    parsed = JSON.parse(
      dataLines.join("\n"),
    ) as Partial<RealtimeUpdate>;
  } catch {
    return;
  }

  if (Array.isArray(parsed.topics)) {
    dispatchUpdate({
      topics: parsed.topics,
    });
  }
}

export async function connectRealtimeStream(
  signal: AbortSignal,
  handlers: RealtimeHandlers,
) {
  const session = readApiSession();
  if (!session) return;

  const openStream = (accessToken: string) =>
    fetch("/api/v1/realtime/stream", {
      headers: {
        Accept: "text/event-stream",
        Authorization: `Bearer ${accessToken}`,
      },
      cache: "no-store",
      credentials: "include",
      signal,
    });

  let response = await openStream(
    session.tokens.access_token,
  );

  if (response.status === 401) {
    try {
      const refreshed = await refreshApiSession();
      response = await openStream(
        refreshed.tokens.access_token,
      );
    } catch (error) {
      clearApiSession();
      throw error;
    }
  }

  if (!response.ok || !response.body) {
    throw new Error(
      `Realtime connection failed (${response.status}).`,
    );
  }

  handlers.onConnected();

  const reader = response.body
    .pipeThrough(new TextDecoderStream())
    .getReader();
  let buffer = "";

  try {
    while (!signal.aborted) {
      const { value, done } = await reader.read();
      if (done) break;

      buffer += value.replace(/\r\n/g, "\n");
      let boundary = buffer.indexOf("\n\n");

      while (boundary >= 0) {
        const block = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);

        if (block.trim()) {
          parseEventBlock(block);
        }

        boundary = buffer.indexOf("\n\n");
      }
    }
  } finally {
    handlers.onDisconnected();
    reader.releaseLock();
  }
}

export function subscribeToRealtime(
  topics: RealtimeTopic[],
  callback: () => void,
) {
  const topicSet = new Set(topics);

  const listener = (event: Event) => {
    const update = (
      event as CustomEvent<RealtimeUpdate>
    ).detail;

    if (
      update?.topics?.some((topic) =>
        topicSet.has(topic),
      )
    ) {
      callback();
    }
  };

  window.addEventListener(
    REALTIME_UPDATE_EVENT,
    listener,
  );

  return () => {
    window.removeEventListener(
      REALTIME_UPDATE_EVENT,
      listener,
    );
  };
}
