"""Purchase orders and goods receipts (from the ERP: CSV import or API later; uploads now)."""

from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Amount, Base, EpochMillis


class PurchaseOrderRow(Base):
    __tablename__ = "purchase_orders"

    no: Mapped[str] = mapped_column(String(32), primary_key=True)  # PO-7741
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), index=True)
    requester: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[float] = mapped_column(EpochMillis)

    lines: Mapped[list["PurchaseOrderLineRow"]] = relationship(
        back_populates="purchase_order",
        cascade="all, delete-orphan",
        order_by="PurchaseOrderLineRow.line_no",
    )


class PurchaseOrderLineRow(Base):
    __tablename__ = "purchase_order_lines"
    __table_args__ = (UniqueConstraint("po_no", "line_no"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_no: Mapped[str] = mapped_column(ForeignKey("purchase_orders.no", ondelete="CASCADE"))
    line_no: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(500))
    qty: Mapped[float] = mapped_column(Amount)
    unit_price: Mapped[float] = mapped_column(Amount)

    purchase_order: Mapped[PurchaseOrderRow] = relationship(back_populates="lines")


class GoodsReceiptRow(Base):
    """What was received against one PO. Keyed by PO number: a second delivery adds to it (its number becomes
    "GRN-a + GRN-b"). No foreign key to purchase_orders on purpose: a goods receipt may arrive before its PO
    and wait for it."""

    __tablename__ = "goods_receipts"

    po_no: Mapped[str] = mapped_column(String(32), primary_key=True)
    no: Mapped[str] = mapped_column(String(200))
    received_at: Mapped[float] = mapped_column(EpochMillis)
    posted_by: Mapped[str] = mapped_column(String(300))

    lines: Mapped[list["GoodsReceiptLineRow"]] = relationship(
        back_populates="goods_receipt",
        cascade="all, delete-orphan",
        order_by="GoodsReceiptLineRow.line_no",
    )


class GoodsReceiptLineRow(Base):
    __tablename__ = "goods_receipt_lines"
    __table_args__ = (UniqueConstraint("po_no", "line_no"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_no: Mapped[str] = mapped_column(ForeignKey("goods_receipts.po_no", ondelete="CASCADE"))
    line_no: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(500))
    qty_received: Mapped[float] = mapped_column(Amount)

    goods_receipt: Mapped[GoodsReceiptRow] = relationship(back_populates="lines")
