from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

Currency = Field(pattern=r"^[A-Z]{3}$")
Role = Literal["owner", "admin", "member"]


class RegisterIn(BaseModel):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=10, max_length=256)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=256)
    code: str | None = Field(default=None, max_length=20)   # authenticator or recovery code (P-17)


class MeOut(BaseModel):
    id: UUID
    email: str
    display_name: str
    home_currency: str
    is_server_admin: bool = False


class MeUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    home_currency: str | None = Currency


class HouseholdIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class HouseholdOut(BaseModel):
    id: UUID
    name: str
    role: Role


class MemberOut(BaseModel):
    user_id: UUID
    display_name: str
    email: str
    role: Role
    joined_at: datetime


class HouseholdDetail(HouseholdOut):
    members: list[MemberOut]


class InviteIn(BaseModel):
    email: EmailStr | None = None
    role: Literal["admin", "member"] = "member"


class InviteOut(BaseModel):
    id: UUID
    email: str | None
    role: Role
    created_at: datetime
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None


class InviteCreated(InviteOut):
    code: str  # shown exactly once


class AcceptInviteIn(BaseModel):
    code: str = Field(min_length=10, max_length=100)


AccountType = Literal["bank", "card", "cash", "savings", "loan", "mortgage", "investment"]
LIABILITY_TYPES = ("card", "loan", "mortgage")     # money owed: shown as what you owe, negative in net worth


class CardFields(BaseModel):
    """Credit card details (v0.4.0). Leave out to keep; null clears."""
    credit_limit: Decimal | None = Field(default=None, ge=0, lt=Decimal("1e12"), decimal_places=2)
    statement_day: int | None = Field(default=None, ge=1, le=31)   # the day each statement closes
    due_day: int | None = Field(default=None, ge=1, le=31)         # the day the payment is due
    pays_in_full: bool | None = None                               # pay the whole statement each month
    interest_rate: Decimal | None = Field(default=None, ge=0, lt=1000, decimal_places=3)   # APR %, for information


class AccountIn(CardFields):
    name: str = Field(min_length=1, max_length=100)
    type: AccountType
    currency: str = Currency
    institution: str | None = Field(default=None, max_length=100)

    @field_validator("currency", mode="before")
    @classmethod
    def upper(cls, v: str) -> str:
        return v.upper() if isinstance(v, str) else v


class AccountUpdate(CardFields):
    """Leave a field out to keep it. icon null clears it; institution null/"" clears it; name can't be blank."""
    name: str | None = Field(default=None, min_length=1, max_length=100)
    institution: str | None = Field(default=None, max_length=100)
    icon: str | None = Field(default=None, max_length=16)
    type: AccountType | None = None   # can change after creating (v0.3.0)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = " ".join(v.split())
        if not v:
            raise ValueError("Give the account a name")
        return v

    @field_validator("institution", "icon")
    @classmethod
    def _blank(cls, v: str | None) -> str | None:
        return (v.strip() or None) if isinstance(v, str) else v


class CardSummary(BaseModel):
    owed: Decimal                      # what you owe now (positive)
    available: Decimal | None          # credit left: limit - owed
    used: Decimal | None               # 0..1 of the limit
    last_statement: date | None        # when the last statement closed
    next_statement: date | None
    statement_owed: Decimal | None     # what you owed when it closed
    paid_since: Decimal                # payments into the card since it closed
    spent_since: Decimal               # purchases since it closed
    due_on: date | None                # next payment due date
    due_amount: Decimal | None         # left to pay on that statement (pay in full), None if not known
    overdue: bool = False


class AccountOut(BaseModel):
    id: UUID
    name: str
    type: str
    currency: str
    institution: str | None
    owner_user_id: UUID
    owner_name: str
    is_mine: bool
    balance: Decimal | None = None
    opening_balance: Decimal = Decimal(0)
    opening_date: date | None = None
    ai_household_id: UUID | None = None
    ai_off: bool = False
    icon: str | None = None          # an emoji the owner picked (v0.2.0)
    logo_at: datetime | None = None  # set when the owner uploaded a logo: GET /api/accounts/{id}/logo?v=<logo_at>
    brand: str | None = None         # bank/card brand from the bank name or account name (app.brands)
    brand_color: str | None = None
    liability: bool = False          # card, loan or mortgage: balance is what you owe
    credit_limit: Decimal | None = None
    statement_day: int | None = None
    due_day: int | None = None
    pays_in_full: bool | None = None
    interest_rate: Decimal | None = None
    card: "CardSummary | None" = None   # filled in for credit cards the caller can see

    @model_validator(mode="after")
    def _brand(self):
        self.liability = self.type in LIABILITY_TYPES
        if self.brand is None:
            from app.brands import BRANDS, brand_for
            self.brand = brand_for(self.institution, self.name)
            self.brand_color = BRANDS[self.brand][2] if self.brand else None
        return self


class ShareIn(BaseModel):
    attribution: Literal["include", "hide"]


class HouseholdAccountOut(AccountOut):
    attribution: Literal["include", "hide"]
    until: date | None = None        # a former member's history, visible up to this day (G-9)


class TransactionOut(BaseModel):
    id: UUID
    account_id: UUID
    posted_on: date
    amount: Decimal
    currency: str
    description: str
    merchant: str | None
    counterparty: str | None
    category: str | None
    running_balance: Decimal | None
    category_source: str | None = None
    category_confidence: Decimal | None = None
    needs_review: bool = False
    editable: bool = False
    merchant_key: str | None = None
    source: str = "import"
    original_amount: Decimal | None = None
    original_currency: str | None = None
    transfer_group: UUID | None = None
    refund_of: UUID | None = None
    split: bool = False
    receipt_id: UUID | None = None   # the scanned receipt linked to this payment, if any
    note: str | None = None          # the owner's own note (E26-01)
    tags: list[str] = []             # e.g. "Holiday 2026" (E26-02)
    payee_logo: bool = False         # you uploaded a logo for this payee (GET /api/payees/{merchant_key}/logo)
    cleared: bool = False            # ticked off against a statement (E26-08)
    reconciled: bool = False         # locked by a reconciliation: amount and date can't change
    brand: str | None = None         # well-known shop (app.brands): built-in badge colour, optional real logo
    brand_color: str | None = None

    @model_validator(mode="after")
    def _brand(self):
        if self.brand is None:
            from app.brands import BRANDS, brand_for
            self.brand = brand_for(self.merchant, self.merchant_key)
            self.brand_color = BRANDS[self.brand][2] if self.brand else None
        return self


class ManualTxIn(BaseModel):
    posted_on: date
    description: str = Field(min_length=1, max_length=200)
    amount: Decimal = Field(gt=Decimal("-1e14"), lt=Decimal("1e14"), decimal_places=2)   # negative = money out
    category: str | None = Field(default=None, max_length=50)
    original_amount: Decimal | None = Field(default=None, gt=Decimal("-1e14"), lt=Decimal("1e14"), decimal_places=2)
    original_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")


class MoveToWalletIn(BaseModel):
    wallet_id: UUID


class TransactionUpdate(BaseModel):
    category: str = Field(min_length=1, max_length=50)
    merchant: str | None = Field(default=None, max_length=60)
    remember: bool = True
    reason: str | None = Field(default=None, max_length=300)   # "why", for the change history (E10)


class TransactionDetails(BaseModel):
    """Note and tags (E26-01/02). Leave a field out to keep it; note null or "" clears it."""
    note: str | None = Field(default=None, max_length=1000)
    tags: list[str] | None = Field(default=None, max_length=10)


class TransactionUpdated(BaseModel):
    transaction: TransactionOut
    also_updated: int


class ImportResult(BaseModel):
    batch_id: UUID
    format: str
    rows_total: int
    rows_new: int
    rows_duplicate: int
    warnings: list[str]
