# ResolveFlow AI web workspace

Start the frontend locally with Node.js 20.9 or newer.

```powershell
cd frontend
npm ci
npm run dev
```

Open [the local workspace](http://localhost:3000). It opens on the sign-in screen. Choose **Create an account** to register a customer or **Explore demo** for illustrative data. Demo tickets, approvals, chat, and analytics are separate from the API.

## Connect FastAPI

Copy `.env.example` to `.env.local` and set `RESOLVEFLOW_API_URL` to the running FastAPI origin. Apply the Phase 6 Alembic migration to the development database before loading live conversations. Select **Staff sign in** to access the organization workspace with an existing membership. Customer registration does not grant staff access. The proxy stores the access token in an HTTP-only cookie and forwards the selected organization to FastAPI. Refreshing the page restores the same signed-in view while the access token remains valid.

Live screens include the inbox and recent agent transcript, staff handoff and resume, tickets, retrieval, customer and catalog browsing, and the staff Agent Playground. Agent turns use the workflows exposed by FastAPI. The public customer experience, employee approvals, and analytics remain demonstrable with sample data. The live API currently returns completed agent responses as JSON.

## Verify locally

```powershell
npm run lint
npm run typecheck
npm run build
npm test
```

The Playwright suite uses Chrome and a local FastAPI-shaped fixture for the sign-in proxy test. Set `PLAYWRIGHT_CHROMIUM_CHANNEL=msedge` to use Edge.
