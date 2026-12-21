"""Book estimation — ALL data lives in ONE table: `estimation_records`.

Every row has a `record_type` that says what it is:
    estimation    one estimate per project (revisions bump `revision`)
    item          a line item of an estimate          (estimation_id → its estimate row)
    history       a history entry of an estimate      (estimation_id → its estimate row)
    note          a billing note                      (estimation_id → its estimate row)
    invoice       an invoice of an estimate           (estimation_id → its estimate row)
    invoice_item  a line of an invoice                (invoice_id    → its invoice row)
    setting       an editable setting (key + value JSON)

The Python classes below (Estimation, EstimationItem, ...) are views over that one table
(SQLAlchemy single-table inheritance), so the API code stays simple.

Flow (status):
    draft → submitted → approved → sent_to_pm → accepted          (Estimation Operator: needs Manager approval)
    draft → sent_to_pm → accepted                                 (Estimation Manager / Admin: no self-approval)
    sent_to_pm → returned  (PM sent it back, or accepted but asked for extra items to price) → draft flow again
"""
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, Column, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.orm import relationship

from app.database import Base


class EstimationRecord(Base):
    __tablename__ = "estimation_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    record_type = Column(String(20), nullable=False, index=True)
    # links
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    estimation_id = Column(Integer, ForeignKey("estimation_records.id", ondelete="CASCADE"), nullable=True, index=True)
    invoice_id = Column(Integer, ForeignKey("estimation_records.id", ondelete="CASCADE"), nullable=True, index=True)
    # estimation
    estimation_no = Column(String(60), nullable=True, index=True)
    revision = Column(Integer, nullable=True)
    currency = Column(String(10), nullable=True)
    display_date = Column(String(10), nullable=True)
    status = Column(String(20), nullable=True, index=True)
    via_operator = Column(Boolean, nullable=True)
    total = Column(Numeric(14, 2), nullable=True)
    created_by = Column(String(150), nullable=True)
    approved_by = Column(String(150), nullable=True)
    sent_by = Column(String(150), nullable=True)
    sent_at = Column(DateTime(timezone=True), nullable=True)
    pm_username = Column(String(150), nullable=True)
    pm_response = Column(String(20), nullable=True)
    pm_comment = Column(Text, nullable=True)
    pm_responded_at = Column(DateTime(timezone=True), nullable=True)
    # line items (estimate items and invoice items)
    sort_order = Column(Integer, nullable=True)
    line_item_no = Column(String(50), nullable=True)
    category = Column(String(60), nullable=True)
    item = Column(String(255), nullable=True)
    type = Column(String(20), nullable=True)
    price = Column(Numeric(12, 2), nullable=True)
    unit = Column(String(40), nullable=True)
    quantity = Column(Numeric(12, 2), nullable=True)
    note = Column(Text, nullable=True)
    added_by_pm = Column(Boolean, nullable=True)
    actual_quantity = Column(Numeric(12, 2), nullable=True)
    est_total = Column(Numeric(14, 2), nullable=True)
    # history
    at = Column(DateTime(timezone=True), nullable=True)
    username = Column(String(150), nullable=True)
    action = Column(String(40), nullable=True)
    detail = Column(Text, nullable=True)
    # billing note
    chargeable = Column(Boolean, nullable=True)
    # invoice
    invoice_no = Column(String(40), nullable=True)
    invoice_date = Column(String(10), nullable=True)
    kind = Column(String(1), nullable=True)            # F = fully invoiced, P = partial
    terms = Column(Text, nullable=True)
    # setting
    key = Column(String(50), nullable=True)
    value = Column(JSON, nullable=True)
    updated_by = Column(String(150), nullable=True)
    # common
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    __mapper_args__ = {"polymorphic_on": record_type}


class _Defaults:
    """Defaults per row type (a shared column can't hold one default for every type)."""
    DEFAULTS: dict = {}

    def __init__(self, **kw):
        for k, v in self.DEFAULTS.items():
            kw.setdefault(k, v() if callable(v) else v)
        super().__init__(**kw)


class Estimation(_Defaults, EstimationRecord):
    __mapper_args__ = {"polymorphic_identity": "estimation"}
    DEFAULTS = {"revision": 0, "currency": "USD", "status": "draft", "via_operator": False, "total": 0}

    items = relationship("EstimationItem", primaryjoin="Estimation.id == EstimationItem.estimation_id",
                         foreign_keys="EstimationItem.estimation_id", back_populates="estimation",
                         cascade="all, delete-orphan", order_by="EstimationItem.sort_order")
    history = relationship("EstimationHistory", primaryjoin="Estimation.id == EstimationHistory.estimation_id",
                           foreign_keys="EstimationHistory.estimation_id", back_populates="estimation",
                           cascade="all, delete-orphan", order_by="EstimationHistory.id.desc()")
    notes = relationship("EstimationBillingNote", primaryjoin="Estimation.id == EstimationBillingNote.estimation_id",
                         foreign_keys="EstimationBillingNote.estimation_id", back_populates="estimation",
                         cascade="all, delete-orphan", order_by="EstimationBillingNote.id")
    invoices = relationship("EstimationInvoice", primaryjoin="Estimation.id == EstimationInvoice.estimation_id",
                            foreign_keys="EstimationInvoice.estimation_id", back_populates="estimation",
                            cascade="all, delete-orphan", order_by="EstimationInvoice.id")


class EstimationItem(_Defaults, EstimationRecord):
    __mapper_args__ = {"polymorphic_identity": "item"}
    DEFAULTS = {"sort_order": 0, "item": "", "price": 0, "quantity": 0, "added_by_pm": False}
    estimation = relationship("Estimation", primaryjoin="Estimation.id == EstimationItem.estimation_id",
                              foreign_keys="EstimationItem.estimation_id", remote_side="Estimation.id",
                              back_populates="items")


class EstimationHistory(_Defaults, EstimationRecord):
    __mapper_args__ = {"polymorphic_identity": "history"}
    DEFAULTS = {"at": lambda: datetime.now(timezone.utc)}
    estimation = relationship("Estimation", primaryjoin="Estimation.id == EstimationHistory.estimation_id",
                              foreign_keys="EstimationHistory.estimation_id", remote_side="Estimation.id",
                              back_populates="history")


class EstimationBillingNote(_Defaults, EstimationRecord):
    """Chargeable / non-chargeable work noted while the book is produced (e.g. "Alter hours - 5")."""
    __mapper_args__ = {"polymorphic_identity": "note"}
    DEFAULTS = {"chargeable": True}
    estimation = relationship("Estimation", primaryjoin="Estimation.id == EstimationBillingNote.estimation_id",
                              foreign_keys="EstimationBillingNote.estimation_id", remote_side="Estimation.id",
                              back_populates="notes")


class EstimationInvoice(_Defaults, EstimationRecord):
    """One invoice for an estimate; several = partial invoicing. invoice_no: S4CTI<yy>-<seq><F|P>."""
    __mapper_args__ = {"polymorphic_identity": "invoice"}
    DEFAULTS = {"total": 0, "kind": "F"}
    estimation = relationship("Estimation", primaryjoin="Estimation.id == EstimationInvoice.estimation_id",
                              foreign_keys="EstimationInvoice.estimation_id", remote_side="Estimation.id",
                              back_populates="invoices")
    items = relationship("EstimationInvoiceItem", primaryjoin="EstimationInvoice.id == EstimationInvoiceItem.invoice_id",
                         foreign_keys="EstimationInvoiceItem.invoice_id", back_populates="invoice",
                         cascade="all, delete-orphan", order_by="EstimationInvoiceItem.sort_order")


class EstimationInvoiceItem(_Defaults, EstimationRecord):
    __mapper_args__ = {"polymorphic_identity": "invoice_item"}
    DEFAULTS = {"sort_order": 0, "item": "", "price": 0, "quantity": 0}
    invoice = relationship("EstimationInvoice", primaryjoin="EstimationInvoice.id == EstimationInvoiceItem.invoice_id",
                           foreign_keys="EstimationInvoiceItem.invoice_id", remote_side="EstimationInvoice.id",
                           back_populates="items")


class EstimationSetting(EstimationRecord):
    """Editable settings (no values live in code): categories, types, currencies, company details."""
    __mapper_args__ = {"polymorphic_identity": "setting"}
