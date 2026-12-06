"""workspace.db: add 'prefix' first-N-characters comparator to matching_rules CHECK constraint.

Revision ID: w0010
Revises: w0009
Create Date: 2026-12-06
"""

from collections.abc import Sequence

from alembic import op

revision: str = "w0010"
down_revision: str | None = "w0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COMPARATORS_NEW = (
    "'exact','normalized_exact','ratio','token_sort','token_set','partial',"
    "'numeric_tolerance','date_equal','identifier','length','prefix'"
)
COMPARATORS_OLD = (
    "'exact','normalized_exact','ratio','token_sort','token_set','partial',"
    "'numeric_tolerance','date_equal','identifier','length'"
)


def _rebuild(comparators: str) -> None:
    op.execute(
        f"""CREATE TABLE matching_rules_new (
            id VARCHAR NOT NULL,
            profile_id VARCHAR NOT NULL,
            source_col INTEGER NOT NULL,
            target_col INTEGER NOT NULL,
            role VARCHAR NOT NULL,
            comparator VARCHAR NOT NULL,
            weight FLOAT NOT NULL,
            required INTEGER NOT NULL,
            field_threshold FLOAT,
            normalization_json VARCHAR NOT NULL,
            missing_policy VARCHAR,
            conflict_policy VARCHAR NOT NULL,
            params_json VARCHAR NOT NULL,
            order_index INTEGER NOT NULL,
            CONSTRAINT pk_matching_rules PRIMARY KEY (id),
            CONSTRAINT uq_matching_rules_profile_id_source_col UNIQUE (profile_id, source_col),
            CONSTRAINT ck_matching_rules_role CHECK (role IN ('primary','secondary','excluded')),
            CONSTRAINT ck_matching_rules_comparator CHECK (comparator IN ({comparators})),
            CONSTRAINT ck_matching_rules_weight CHECK (weight >= 0),
            CONSTRAINT ck_matching_rules_required_bool CHECK (required IN (0,1)),
            CONSTRAINT ck_matching_rules_field_threshold CHECK (field_threshold IS NULL
                OR field_threshold BETWEEN 0 AND 100),
            CONSTRAINT ck_matching_rules_missing_policy CHECK (missing_policy IS NULL
                OR missing_policy IN ('skip','penalize')),
            CONSTRAINT ck_matching_rules_conflict_policy CHECK (conflict_policy IN ('none','conflict_if_different')),
            CONSTRAINT ck_matching_rules_cols CHECK (source_col BETWEEN 1 AND 16384 AND target_col BETWEEN 1 AND 16384),
            CONSTRAINT ck_matching_rules_normalization_json_valid CHECK (json_valid(normalization_json)),
            CONSTRAINT ck_matching_rules_params_json_valid CHECK (json_valid(params_json)),
            CONSTRAINT fk_matching_rules_profile_id_matching_profiles FOREIGN KEY (profile_id)
                REFERENCES matching_profiles (id) ON DELETE CASCADE
        )"""
    )
    op.execute("INSERT INTO matching_rules_new SELECT * FROM matching_rules")
    op.execute("DROP TABLE matching_rules")
    op.execute("ALTER TABLE matching_rules_new RENAME TO matching_rules")


def upgrade() -> None:
    _rebuild(COMPARATORS_NEW)


def downgrade() -> None:
    op.execute("DELETE FROM matching_rules WHERE comparator = 'prefix'")
    _rebuild(COMPARATORS_OLD)
