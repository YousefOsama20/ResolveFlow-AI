# Phase 1 architecture

```mermaid
flowchart LR
    R[Retail benchmark fixtures] --> E[Validation and transactional ETL]
    A[Electronics metadata] --> E
    E --> D[(PostgreSQL)]
    B[Bitext CSV] --> N[Grouped stratified NLP splits]
    R --> H[Private official benchmark harness]
    D --> P[SQLAlchemy repositories]
    P --> S[Retail policy service]
    S --> F[FastAPI]
```

Dataset acquisition uses revision-specific URLs, a checksum lock and local manifests. Validation writes JSON profiles plus normalized outputs. ETL stages retail parent records before children, uses bounded batches, and serializes imports with a PostgreSQL transaction lock. Conflict handling leaves operational changes intact on repeated loads. The default catalog import is additive if a larger prefix was previously loaded.

The business service verifies signed customer claims and ownership. The API previews eligible writes and requires an exact payload, signed confirmation and an idempotency key. Customer row locks serialize actions that share a payment balance or an idempotency scope. Changes, simulated financial ledger entries and action audit records commit together.

The official policy Markdown is stored verbatim. Twelve chunks carry exact source slices and their heading paths through the parent document. The evaluation adapter loads immutable tasks and creates a separate upstream in-memory database for each scenario. The Docker API build excludes datasets, task criteria and credentials. Give future inference or training workers a dedicated identity and mount only their approved data. An agent running under the workspace owner's Windows account could read local evaluator files.

The API implements policy constraints directly. The official evaluator uses its own unchanged tools and reward criteria. The API requires strict pending status for shipping and payment edits, and cancels with refunds based on outstanding simulated charges after earlier payment changes.
