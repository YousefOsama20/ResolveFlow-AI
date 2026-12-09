# Database schema

The first diagram shows the original retail tables. The Phase 2 migration adds the platform relationships below.

```mermaid
erDiagram
    CUSTOMER ||--o{ RETAIL_ORDER : owns
    CUSTOMER ||--o{ PAYMENT_METHOD : owns
    CUSTOMER ||--o{ BUSINESS_ACTION : authorizes
    PRODUCT ||--o{ VARIANT : offers
    VARIANT ||--o{ ORDER_ITEM : identifies
    RETAIL_ORDER ||--o{ ORDER_ITEM : contains
    RETAIL_ORDER ||--o{ PAYMENT_TRANSACTION : records
    RETAIL_ORDER ||--o{ FULFILLMENT : contains
    PAYMENT_METHOD ||--o{ PAYMENT_TRANSACTION : references
    POLICY_DOCUMENT ||--o{ POLICY_CHUNK : contains
    CUSTOMER {
        string id PK
        string email
        jsonb name
        jsonb address
        jsonb source_order_ids
        string source_revision
    }
    PAYMENT_METHOD {
        string customer_id PK,FK
        string id PK,UK
        string kind
        jsonb details
    }
    PRODUCT {
        string id PK
        string name
        string source_revision
    }
    VARIANT {
        string id PK
        string product_id FK
        numeric price
        boolean available
        jsonb options
    }
    RETAIL_ORDER {
        string id PK
        string customer_id FK
        string status
        jsonb address
        jsonb action_details
        string source_revision
    }
    ORDER_ITEM {
        string order_id PK,FK
        int position PK
        string product_id FK
        string item_id FK
        string name
        numeric price
        jsonb options
    }
    PAYMENT_TRANSACTION {
        string order_id PK,FK
        int position PK
        string kind
        numeric amount
        string payment_method_id FK
    }
    FULFILLMENT {
        string order_id PK,FK
        int position PK
        jsonb tracking_ids
        jsonb item_ids
    }
    EXTERNAL_CATALOG_PRODUCT {
        string id PK
        string title
        numeric price
        numeric average_rating
        int rating_count
        jsonb payload
        string source_revision
        string source_file
    }
    BUSINESS_ACTION {
        string customer_id PK,FK
        string idempotency_key PK
        string action
        string target
        string request_digest
        jsonb result
        datetime created_at
    }
    POLICY_DOCUMENT {
        string id PK
        string title
        text content
        string source_url
        string source_revision
        string checksum
    }
    POLICY_CHUNK {
        string document_id PK,FK
        int position PK
        text content
        jsonb section
        string checksum
    }
```

Order items reference the unique product and variant pair. Child positions preserve source ordering. Order status, payment kind and nonnegative retail prices and transaction amounts are checked in PostgreSQL. Customer email and order customer ID have lookup indexes. Source lists and fulfillment arrays remain JSONB so replay can recover original metadata. The loader checks the original customer's payment method references alongside the database foreign key.

The pgvector extension is installed by Alembic. The Phase 1 migration does not define vector columns.

## Platform relationships

```mermaid
erDiagram
    ORGANIZATION ||--o{ ORGANIZATION_MEMBER : has
    PLATFORM_USER ||--o{ ORGANIZATION_MEMBER : joins
    PLATFORM_USER ||--o{ REFRESH_SESSION : opens
    ORGANIZATION ||--o{ CUSTOMER : owns
    CUSTOMER ||--o| CUSTOMER_ADDRESS : stores
    CUSTOMER ||--o| CUSTOMER_IDENTITY : verifies
    PLATFORM_USER ||--o{ CUSTOMER_IDENTITY : links
    CUSTOMER ||--o{ APPROVAL_REQUEST : confirms
    RETAIL_ORDER ||--o| RETURN_REQUEST : records
    RETAIL_ORDER ||--o| EXCHANGE_REQUEST : records
    ORGANIZATION ||--o{ CONVERSATION : owns
    CUSTOMER o|--o{ CONVERSATION : concerns
    CONVERSATION ||--o{ MESSAGE : contains
    CONVERSATION ||--o{ CONVERSATION_SUMMARY : summarizes
    ORGANIZATION ||--o{ SUPPORT_TICKET : owns
    CONVERSATION o|--o{ SUPPORT_TICKET : informs
    SUPPORT_TICKET ||--o{ HUMAN_HANDOFF : tracks
    ORGANIZATION ||--o{ KNOWLEDGE_DOCUMENT : owns
    KNOWLEDGE_DOCUMENT ||--o{ KNOWLEDGE_CHUNK : contains
    KNOWLEDGE_DOCUMENT ||--o{ BUSINESS_POLICY : versions
    AGENT_CONFIGURATION ||--o{ AGENT_EXECUTION : configures
    AGENT_EXECUTION ||--o{ TOOL_CALL : records
    ORGANIZATION ||--o{ AUDIT_LOG : records
    DATA_SOURCE ||--o{ IMPORT_RUN : tracks
    DATA_SOURCE ||--o{ INTEGRATION_CONFIGURATION : configures
```

The migration assigns existing customers to the benchmark organization and copies their default address into `customer_address`. A confirmed default-address change updates both representations. Composite foreign keys enforce same-organization links for conversations, messages, customer identities, and tickets. Retail order ownership resolves through the customer. A generated search vector and a GIN index cover public external catalog search.
