"""Book estimation: ONE table `estimation_records` holds everything (row kind in `record_type`):
estimation, item, history, note (billing note), invoice, invoice_item, setting.

Also seeds the default settings (Pathfinder values); after this they are edited on the Settings screen.
Safe to run twice: the table is created when missing; a setting is only seeded when it has no row yet.

Revision ID: 0106_estimation_records
Revises: 0104_stage_groups_project_types
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "0106_estimation_records"
down_revision = "0104_stage_groups_project_types"
branch_labels = None
depends_on = None

SEED = {
    "categories": [
        {"name": "Composition", "item": "Composition", "price": 3.5, "unit": "page", "per_page": True},
        {"name": "Data Services", "item": "Web optimized PDF", "price": 0.15, "unit": "book page", "per_page": True},
        {"name": "Design", "item": "Cover Design", "price": 300, "unit": "each", "per_page": False},
        {"name": "Development", "item": "Development editing", "price": 6, "unit": "page", "per_page": True},
        {"name": "Editorial Services", "item": "Copyediting", "price": 4, "unit": "page", "per_page": True},
        {"name": "Illustration", "item": "Art redraw", "price": 12, "unit": "figure", "per_page": False},
        {"name": "Media Services", "item": "PowerPoint slides", "price": 8, "unit": "slide", "per_page": False},
        {"name": "Miscellaneous", "item": "Alter hours", "price": 10, "unit": "hour", "per_page": False},
    ],
    "types": ["Domestic", "Off Shore"],
    "currencies": ["GBP", "USD", "Euro", "SGD", "MYR", "INR", "HKD", "AUD", "CAD"],
    "company_estimation": {
        "name": "S4Carlisle Publishing Services",
        "address": ["3791 Jalan Bukit Merah #06-01", "E-Centre @ Redhill", "Singapore 159471"],
        "logo_url": "/logo.png",
    },
    # One block per project Billing Location; filled-in fields override company_estimation / company_invoice.
    "billing_locations": {n: {"name": "", "address": [], "logo_url": "", "sign_for": "", "signatory": "",
                              "signatory_title": "", "pay_by_title": "", "pay_by": []}
                          for n in ("S4Carlisle Publishing Services-Chennai", "S4Carlisle Publishing Services-Singapore",
                                    "S4Carlisle Transmedia Services Inc", "S4Carlisle Publishing Services Pte Ltd-Singapore 2")},
    "company_invoice": {
        "name": "S4Carlisle Transmedia Services Inc",
        "sign_for": "for S4CARLISLE TRANSMEDIA SERVICES INC",
        "signatory": "Nandakumar Ramachandran",
        "signatory_title": "Chief Operating Officer",
        "pay_by_title": "Pay by ACH",
        "pay_by": [
            ["A/C Number", "446033003421"],
            ["Bank Name", "Bank of America"],
            ["Beneficiary Name", "S4Carlisle Transmedia Services Inc"],
            ["Bank address", "10400 Old Georgetown Road, Bethesda MD 20814"],
            ["Routing Number (ACH)", "052001633"],
        ],
        "logo_url": "/logo.png",
        "signature_url": "",
    },
    "email": {"enabled": True, "test_to": "", "app_url": "http://10.1.6.72:8085"},
}



def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if "estimation_records" not in tables:
        op.create_table(
            "estimation_records",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("record_type", sa.String(20), nullable=False),
            sa.Column("project_id", sa.Integer, sa.ForeignKey("projects.id", ondelete="CASCADE")),
            sa.Column("estimation_id", sa.Integer, sa.ForeignKey("estimation_records.id", ondelete="CASCADE")),
            sa.Column("invoice_id", sa.Integer, sa.ForeignKey("estimation_records.id", ondelete="CASCADE")),
            sa.Column("estimation_no", sa.String(60)),
            sa.Column("revision", sa.Integer),
            sa.Column("currency", sa.String(10)),
            sa.Column("display_date", sa.String(10)),
            sa.Column("status", sa.String(20)),
            sa.Column("via_operator", sa.Boolean),
            sa.Column("total", sa.Numeric(14, 2)),
            sa.Column("created_by", sa.String(150)),
            sa.Column("approved_by", sa.String(150)),
            sa.Column("sent_by", sa.String(150)),
            sa.Column("sent_at", sa.DateTime(timezone=True)),
            sa.Column("pm_username", sa.String(150)),
            sa.Column("pm_response", sa.String(20)),
            sa.Column("pm_comment", sa.Text),
            sa.Column("pm_responded_at", sa.DateTime(timezone=True)),
            sa.Column("sort_order", sa.Integer),
            sa.Column("line_item_no", sa.String(50)),
            sa.Column("category", sa.String(60)),
            sa.Column("item", sa.String(255)),
            sa.Column("type", sa.String(20)),
            sa.Column("price", sa.Numeric(12, 2)),
            sa.Column("unit", sa.String(40)),
            sa.Column("quantity", sa.Numeric(12, 2)),
            sa.Column("note", sa.Text),
            sa.Column("added_by_pm", sa.Boolean),
            sa.Column("actual_quantity", sa.Numeric(12, 2)),
            sa.Column("est_total", sa.Numeric(14, 2)),
            sa.Column("at", sa.DateTime(timezone=True)),
            sa.Column("username", sa.String(150)),
            sa.Column("action", sa.String(40)),
            sa.Column("detail", sa.Text),
            sa.Column("chargeable", sa.Boolean),
            sa.Column("invoice_no", sa.String(40)),
            sa.Column("invoice_date", sa.String(10)),
            sa.Column("kind", sa.String(1)),
            sa.Column("terms", sa.Text),
            sa.Column("key", sa.String(50)),
            sa.Column("value", sa.JSON),
            sa.Column("updated_by", sa.String(150)),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
        for c in ("record_type", "project_id", "estimation_id", "invoice_id", "estimation_no", "status"):
            op.create_index(f"ix_estimation_records_{c}", "estimation_records", [c])
        # the rules the 7 tables had, kept per row type
        op.execute("CREATE UNIQUE INDEX uq_estrec_project ON estimation_records (project_id) WHERE record_type = 'estimation'")
        op.execute("CREATE UNIQUE INDEX uq_estrec_invoice_no ON estimation_records (invoice_no) WHERE record_type = 'invoice'")
        op.execute("CREATE UNIQUE INDEX uq_estrec_setting_key ON estimation_records (key) WHERE record_type = 'setting'")

    have = {k for (k,) in bind.execute(sa.text("SELECT key FROM estimation_records WHERE record_type = 'setting'"))}
    for k, v in SEED.items():
        if k not in have:
            bind.execute(sa.text("INSERT INTO estimation_records (record_type, key, value, updated_by) "
                                 "VALUES ('setting', :k, CAST(:v AS JSON), 'migration')"), {"k": k, "v": json.dumps(v)})


def downgrade():
    if "estimation_records" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_table("estimation_records")
