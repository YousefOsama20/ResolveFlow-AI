# Data dictionary

## Tau²-Bench Retail

The raw JSON contains three maps. Their keys are the original IDs. Ordered child arrays retain their zero-based positions even when the same variant appears more than once.

| Source entity | Fields and representations |
| --- | --- |
| User | String user ID and email, structured name and default address, an array of order IDs, and a map of payment methods |
| Payment method | String method ID and source kind. Gift cards carry a balance stored as a decimal string in JSONB. Credit cards carry source display metadata |
| Product | String product ID and name, map of variant items |
| Variant | String item ID, object of string options, boolean availability and decimal price |
| Order | String order and user IDs, status, snapshot of shipping address, arrays for items, fulfillments and payments |
| Order item | Product and variant IDs, name, options and decimal price captured at order time |
| Fulfillment | Arrays of tracking IDs and item IDs |
| Payment history | Transaction kind, payment method ID and decimal amount |
| Task | String ID, description, user scenario, initial state and evaluation criteria with reward basis and tool or assertion metadata |

Retail source totals are preserved. The 102 net-payment discrepancies correspond to cancelled orders whose item totals remain in the source after refunds.

## Bitext Retail

The official CSV has five string fields.

| Source | Processed |
| --- | --- |
| instruction | inquiry, copied verbatim |
| intent | classification label |
| category | broader topic label |
| response | original reference response, nullable when absent |
| tags | metadata.tags from the source |
 
The dataset card identifies English. The source carries no per-row language field. The quality report includes complete intent and category distributions, missing values, duplicate rows and split counts. Normalization groups case, Unicode and punctuation differences. Connected inquiries within two character edits share a split, including conflicting labels. This threshold does not detect every semantic paraphrase.

## Amazon Electronics

| Field | Representation |
| --- | --- |
| parent_asin | String identifier used as the independent catalog primary key |
| title, main_category, store | Source strings. Store is retained as supplied |
| description, features, categories | Lists of strings |
| price | Source string preserved in payload, with finite values additionally exposed as PostgreSQL Numeric. The string None represents a missing price |
| average_rating, rating_number | Numeric rating and integer count |
| images, videos | Nested Parquet structures with URL and associated metadata arrays |
| details, bought_together, subtitle, author | Source strings preserved without inference |

The full Parquet schema and field-level missing counts are in the dataset profile. Title and price provide no basis for inferring a currency.
