import { createServer } from "node:http";

createServer(async (request, response) => {
  const path = new URL(request.url, "http://localhost").pathname;
  const send = (status, body) => {
    response.writeHead(status, { "Content-Type": "application/json" });
    response.end(JSON.stringify(body));
  };
  if (path === "/health") return send(200, { ok: true });
  if (path === "/api/v1/auth/register" && request.method === "POST") {
    return send(201, { id: "fixture-customer", email: "buyer@example.com" });
  }
  if (path === "/api/v1/auth/login" && request.method === "POST") {
    let body = "";
    for await (const chunk of request) body += chunk;
    const customer = JSON.parse(body).email === "buyer@example.com";
    return send(200, { access_token: customer ? "fixture-customer-access" : "fixture-access", refresh_token: "fixture-refresh" });
  }
  if (request.headers.authorization === "Bearer fixture-customer-access") {
    if (path === "/api/v1/organizations") return send(200, []);
    if (path === "/api/v1/catalog/search") {
      const query = new URL(request.url, "http://localhost").searchParams.get("q");
      return send(200, query === "laptop" ? [{ id: "laptop-fixture", title: "Fixture laptop" }] : []);
    }
    if (path === "/api/v1/auth/logout") {
      response.writeHead(204);
      return response.end();
    }
  }
  if (request.headers.authorization !== "Bearer fixture-access") {
    return send(401, { error: { message: "Missing fixture authentication" } });
  }
  if (path === "/api/v1/organizations") return send(200, [{ id: "test-org", name: "QA organization", role: "viewer" }]);
  if (request.headers["x-organization-id"] !== "test-org") {
    return send(404, { error: { message: "Wrong organization" } });
  }
  if (path === "/api/v1/conversations") return send(200, [{
    id: "live-1", subject: "Live fixture conversation", status: "ACTIVE", created_at: "2026-12-10T12:00:00Z",
  }]);
  return send(404, { error: { message: "Missing fixture route" } });
}).listen(Number(process.argv[2]), "127.0.0.1");
