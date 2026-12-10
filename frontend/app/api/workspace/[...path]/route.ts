import { NextRequest, NextResponse } from "next/server";

const accessCookie = "resolveflow_access";
const routes: Record<string, RegExp[]> = {
  GET: [
    /^organizations$/,
    /^conversations(?:\/[\w-]+(?:\/(?:summary|messages|agent-turns))?)?$/,
    /^tickets$/,
    /^(?:customers|catalog\/search|policies)$/,
  ],
  POST: [
    /^session$/, /^register$/, /^signout$/, /^conversations$/, /^tickets$/, /^agents\/execute$/,
    /^conversations\/[\w-]+\/(?:handoff|resume|messages)$/,
    /^knowledge\/(?:policies|catalog)\/search$/,
  ],
  PATCH: [/^tickets\/[\w-]+$/],
};

async function handle(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const path = (await context.params).path.join("/");
  const method = request.method;
  if (!routes[method]?.some((pattern) => pattern.test(path))) {
    return NextResponse.json({ error: { message: "Unknown workspace route" } }, { status: 404 });
  }

  // Next may use localhost internally even when the browser requested the loopback IP.
  const host = request.headers.get("host") ?? request.nextUrl.host;
  const origin = `${request.nextUrl.protocol}//${host}`;
  if (method !== "GET" && request.headers.get("origin") !== origin) {
    return NextResponse.json({ error: { message: "Invalid request origin" } }, { status: 403 });
  }

  const signingIn = path === "session";
  const registering = path === "register";
  const signingOut = path === "signout";
  const token = request.cookies.get(accessCookie)?.value;
  if (signingOut && !token) return new NextResponse(null, { status: 204 });
  if (!signingIn && !registering && !token) {
    return NextResponse.json({ error: { message: "Sign in to the workspace" } }, { status: 401 });
  }

  const upstreamPath = signingIn ? "auth/login" : registering ? "auth/register" : signingOut ? "auth/logout" : path;
  const base = process.env.RESOLVEFLOW_API_URL ?? "http://127.0.0.1:8000";
  const headers = new Headers({ Accept: "application/json" });
  if (token && !signingIn && !registering) headers.set("Authorization", `Bearer ${token}`);
  const organization = request.headers.get("x-organization-id");
  if (organization) headers.set("X-Organization-ID", organization);

  try {
    const body = method === "GET" || signingOut ? undefined : await request.text();
    if (body) headers.set("Content-Type", "application/json");
    const upstream = await fetch(`${base.replace(/\/$/, "")}/api/v1/${upstreamPath}${request.nextUrl.search}`, {
      method, headers, body, cache: "no-store", redirect: "error", signal: AbortSignal.timeout(90_000),
    });
    if (signingOut && (upstream.ok || upstream.status === 401)) {
      const response = new NextResponse(null, { status: 204 });
      response.cookies.delete(accessCookie);
      return response;
    }
    const payload = upstream.status === 204 ? null : await upstream.json();
    if (signingIn && upstream.ok && typeof payload?.access_token === "string") {
      const response = NextResponse.json({ authenticated: true });
      response.cookies.set(accessCookie, payload.access_token, {
        httpOnly: true, sameSite: "strict", secure: request.nextUrl.protocol === "https:",
        maxAge: 15 * 60, path: "/",
      });
      return response;
    }
    if (signingIn && upstream.ok) {
      return NextResponse.json({ error: { message: "FastAPI returned an invalid session" } }, { status: 502 });
    }
    if (upstream.status === 204) return new NextResponse(null, { status: 204 });
    return NextResponse.json(payload, { status: upstream.status, headers: { "Cache-Control": "no-store" } });
  } catch {
    return NextResponse.json({ error: { message: "Unable to reach the FastAPI workspace" } }, { status: 502 });
  }
}

export const GET = handle;
export const POST = handle;
export const PATCH = handle;
