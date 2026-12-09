"""Define validated retail requests and public API response models."""

from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Identifier = Annotated[str, StringConstraints(min_length=1, max_length=128)]
AddressLine = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class Input(BaseModel):
    """Reject fields outside the declared retail request schema."""

    model_config = ConfigDict(extra="forbid")


class Address(Input):
    """Represent a postal address with required fields and an optionally blank second line."""

    address1: AddressLine
    address2: str = Field(max_length=200)
    city: AddressLine
    country: AddressLine
    state: AddressLine
    zip: AddressLine


class Cancel(Input):
    """Request cancellation with one of the supported reasons."""

    action: Literal["cancel"]
    reason: Literal["no longer needed", "ordered by mistake"]


class Shipping(Input):
    """Request a change to an order's shipping address."""

    action: Literal["shipping_address"]
    address: Address


class Payment(Input):
    """Request replacement of an order's payment method with an existing method ID."""

    action: Literal["payment"]
    payment_method_id: Identifier


class Return(Input):
    """Request a return of one to 100 item units with a refund method ID."""

    action: Literal["return"]
    item_ids: list[Identifier] = Field(min_length=1, max_length=100)
    payment_method_id: Identifier


class Replace(Return):
    """Request an exchange or item modification with original and replacement variant IDs."""

    action: Literal["exchange", "modify_items"]
    new_item_ids: list[Identifier] = Field(min_length=1, max_length=100)


OrderAction = Annotated[Cancel | Shipping | Payment | Return | Replace, Field(discriminator="action")]


class Confirmation(Input):
    """Confirm an order action with the original request and its preview token."""

    action: OrderAction
    confirmed: Literal["yes"]
    confirmation_token: str = Field(min_length=1, max_length=512)


class AddressConfirmation(Input):
    """Confirm a default address change with the previewed address and token."""

    address: Address
    confirmed: Literal["yes"]
    confirmation_token: str = Field(min_length=1, max_length=512)


class Customer(BaseModel):
    """Expose a customer's contact details, default address, and source revision."""

    id: str
    email: str
    name: dict[str, str]
    address: Address
    source_revision: str


class Order(BaseModel):
    """Expose the current order status, shipping address, and recorded action details."""

    id: str
    customer_id: str
    status: str
    address: Address
    action_details: dict[str, Any]
    source_revision: str


class Item(BaseModel):
    """Represent an ordered variant and its price at a specific order position."""

    order_id: str
    position: int
    product_id: str
    item_id: str
    name: str
    price: Decimal
    options: dict[str, str]


class Product(BaseModel):
    """Identify a product from the retail benchmark."""

    id: str
    name: str
    source_revision: str


class Variant(BaseModel):
    """Describe a retail product option, its price, and its availability."""

    id: str
    product_id: str
    available: bool
    price: Decimal
    options: dict[str, str]


class ProductDetail(Product):
    """Expose a retail product and the requested page of its variants."""

    variants: list[Variant]


class CatalogProduct(BaseModel):
    """Expose a parent ASIN, normalized Electronics fields, and raw source payload."""

    id: str
    title: str | None
    price: Decimal | None
    average_rating: Decimal | None
    rating_count: int | None
    payload: dict[str, Any]
    source_revision: str
    source_file: str


class Policy(BaseModel):
    """Expose a full policy document with its source provenance and checksum."""

    id: str
    title: str
    content: str
    source_url: str
    source_revision: str
    checksum: str


class Preview(BaseModel):
    """Expose the proposed action details and their signed confirmation token."""

    details: dict[str, Any]
    confirmation_token: str


class Health(BaseModel):
    """Represent a successful database connectivity check."""

    status: Literal["ok"]


class PaymentReference(BaseModel):
    """Expose a payment method's ID and kind."""

    id: str
    kind: str


class TransactionReference(BaseModel):
    """Expose the kind, amount, and method ID of a simulated transaction."""

    kind: str
    amount: Decimal
    payment_method_id: str

class Fulfillment(BaseModel):
    """Expose one fulfillment and its tracking and item references."""

    order_id: str
    position: int
    tracking_ids: list[str]
    item_ids: list[str]
