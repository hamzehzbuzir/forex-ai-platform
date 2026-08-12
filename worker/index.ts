import {
  DEFAULT_DEVICE_SIZES,
  DEFAULT_IMAGE_SIZES,
  handleImageOptimization,
} from "vinext/server/image-optimization";
import handler from "vinext/server/app-router-entry";

interface AssetFetcher {
  fetch(request: Request): Promise<Response>;
}

interface Env {
  ASSETS: AssetFetcher;
  BACKEND_ORIGIN?: string;
  APP_PROXY_SECRET?: string;
  IMAGES: {
    input(stream: ReadableStream): {
      transform(options: Record<string, unknown>): {
        output(options: {
          format: string;
          quality: number;
        }): Promise<{ response(): Response }>;
      };
    };
  };
}

interface ExecutionContext {
  waitUntil(promise: Promise<unknown>): void;
  passThroughOnException(): void;
}

function proxyApi(
  request: Request,
  backendOrigin: string,
  appProxySecret: string,
): Promise<Response> {
  const incoming = new URL(request.url);
  const target = new URL(incoming.pathname + incoming.search, backendOrigin);
  const proxiedRequest = new Request(target, request);
  proxiedRequest.headers.set(
    "X-ForexAI-Proxy-Secret",
    appProxySecret,
  );
  if (incoming.pathname === "/api/v1/realtime/stream") {
    proxiedRequest.headers.set("Accept-Encoding", "identity");
  }
  return fetch(proxiedRequest);
}

function withSecurityHeaders(response: Response): Response {
  const secured = new Response(response.body, response);
  secured.headers.set("X-Content-Type-Options", "nosniff");
  secured.headers.set("X-Frame-Options", "DENY");
  secured.headers.set("Referrer-Policy", "strict-origin-when-cross-origin");
  secured.headers.set(
    "Permissions-Policy",
    "camera=(), microphone=(), geolocation=()",
  );
  return secured;
}

const worker = {
  async fetch(
    request: Request,
    env: Env,
    ctx: ExecutionContext,
  ): Promise<Response> {
    const url = new URL(request.url);

    if (url.pathname.startsWith("/api/")) {
      if (!env.BACKEND_ORIGIN || !env.APP_PROXY_SECRET) {
        return Response.json(
          { detail: "The ForexAI backend is not configured." },
          { status: 503 },
        );
      }
      return proxyApi(
        request,
        env.BACKEND_ORIGIN,
        env.APP_PROXY_SECRET,
      );
    }

    if (url.pathname === "/sw.js") {
      const response = await env.ASSETS.fetch(request);
      const secured = withSecurityHeaders(response);
      secured.headers.set("Content-Type", "application/javascript; charset=utf-8");
      secured.headers.set("Cache-Control", "no-cache, no-store, must-revalidate");
      secured.headers.set(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'",
      );
      return secured;
    }

    if (url.pathname === "/_vinext/image") {
      const allowedWidths = [...DEFAULT_DEVICE_SIZES, ...DEFAULT_IMAGE_SIZES];
      return handleImageOptimization(
        request,
        {
          fetchAsset: (path) =>
            env.ASSETS.fetch(new Request(new URL(path, request.url))),
          transformImage: async (body, { width, format, quality }) => {
            const result = await env.IMAGES.input(body)
              .transform(width > 0 ? { width } : {})
              .output({ format, quality });
            return result.response();
          },
        },
        allowedWidths,
      );
    }

    return withSecurityHeaders(await handler.fetch(request, env, ctx));
  },
};

export default worker;
