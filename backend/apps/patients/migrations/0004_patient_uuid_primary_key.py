"""Cut Patient and all Patient foreign keys over to UUID.

This migration is intentionally PostgreSQL-specific and atomic. Run it only
under the approved write freeze and against a verified rehearsal database.
It stores the old integer IDs in a separate crosswalk; Patient has no
permanent legacy integer field. Migration 0007 in scheduling updates that
app's historical model state after this migration has changed its physical FK.
"""

import uuid

from django.contrib.postgres.functions import RandomUUID
from django.db import migrations, models
import django.db.models.deletion


RELATIONSHIPS = (
    ("patients_patient", "merged_into_id", True),
    ("patients_patientidentifier", "patient_id", False),
    ("patients_patientcontact", "patient_id", False),
    ("patients_patientaddress", "patient_id", False),
    ("patients_patientrelationship", "patient_id", False),
    ("patients_patientrelationship", "related_patient_id", True),
    ("patients_consent", "patient_id", False),
    ("patients_patientmerge", "survivor_id", False),
    ("patients_patientmerge", "merged_patient_id", False),
    ("scheduling_appointment", "patient_id", False),
)

REPLACED_CONSTRAINTS = (
    ("patients_patient", "patient_merged_iff_merged_into"),
    ("patients_patient", "patient_not_merged_into_self"),
    ("patients_patientcontact", "one_primary_contact_per_kind_and_owner"),
    ("patients_consent", "one_active_consent_per_kind"),
    ("patients_patientrelationship", "relationship_not_self"),
    ("patients_patientmerge", "merge_survivor_differs_from_merged"),
    ("patients_patientmerge", "one_active_merge_per_patient"),
    ("scheduling_appointment", "one_active_appointment_per_patient_doctor_day"),
)


def _q(schema_editor, name):
    return schema_editor.connection.ops.quote_name(name)


def _run(cursor, sql):
    cursor.execute(sql)


def _drop_patient_fks(cursor, q):
    cursor.execute(
        "SELECT conrelid::regclass::text, conname FROM pg_constraint "
        "WHERE contype = 'f' AND confrelid = 'patients_patient'::regclass"
    )
    for table, constraint in cursor.fetchall():
        cursor.execute(f"ALTER TABLE {table} DROP CONSTRAINT {q(constraint)}")


def _drop_replaced_constraints(cursor, q):
    for table, constraint in REPLACED_CONSTRAINTS:
        cursor.execute(
            f"ALTER TABLE {q(table)} DROP CONSTRAINT IF EXISTS {q(constraint)}"
        )
    # Conditional UniqueConstraints are PostgreSQL indexes, not table
    # constraints, so drop their indexes explicitly as well.
    for index in (
        "one_primary_contact_per_kind_and_owner",
        "one_active_consent_per_kind",
        "one_active_merge_per_patient",
        "one_active_appointment_per_patient_doctor_day",
    ):
        cursor.execute(f"DROP INDEX IF EXISTS {q(index)}")


def _add_fk(cursor, q, table, column, name):
    cursor.execute(
        f"ALTER TABLE {q(table)} ADD CONSTRAINT {q(name)} "
        f"FOREIGN KEY ({q(column)}) REFERENCES {q('patients_patient')} ({q('id')}) "
        "DEFERRABLE INITIALLY DEFERRED"
    )


def forward_cutover(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        raise RuntimeError("Patient UUID primary-key migration requires PostgreSQL.")
    q = lambda name: _q(schema_editor, name)

    legacy_sequence_state = None
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('patients_patient') IS NOT NULL")
        if not cursor.fetchone()[0]:
            raise RuntimeError("patients_patient does not exist; refusing UUID cutover.")

        # Abort before changing anything if any of the expected relationships
        # is missing. This catches drift instead of silently skipping a table.
        for table, column, _nullable in RELATIONSHIPS:
            cursor.execute(
                "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = %s AND column_name = %s)",
                [table, column],
            )
            if not cursor.fetchone()[0]:
                raise RuntimeError(f"Expected Patient relationship {table}.{column} is missing.")

        cursor.execute(
            "SELECT c.conrelid::regclass::text, a.attname FROM pg_constraint c "
            "JOIN unnest(c.conkey) AS key(attnum) ON true "
            "JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = key.attnum "
            "WHERE c.contype = 'f' AND c.confrelid = 'patients_patient'::regclass"
        )
        actual_relationships = {
            (table.rsplit(".", 1)[-1].strip('"'), column)
            for table, column in cursor.fetchall()
        }
        expected_relationships = {(table, column) for table, column, _ in RELATIONSHIPS}
        if actual_relationships != expected_relationships:
            raise RuntimeError(
                "Patient FK inventory differs from the reviewed migration set; "
                f"unexpected={sorted(actual_relationships - expected_relationships)}, "
                f"missing={sorted(expected_relationships - actual_relationships)}."
            )
        cursor.execute("SELECT count(*) FROM patients_patient")
        patient_count_before = cursor.fetchone()[0]

        # Preserve the old IDENTITY allocator's high-water mark. Table MAX(id)
        # alone is insufficient because rolled-back inserts consume sequence
        # values in PostgreSQL.
        cursor.execute("SELECT pg_get_serial_sequence('patients_patient', 'id')")
        old_sequence = cursor.fetchone()[0]
        if old_sequence:
            sequence_schema, sequence_name = old_sequence.split(".", 1)
            sequence_schema = sequence_schema.strip('"')
            sequence_name = sequence_name.strip('"')
            cursor.execute(
                f"SELECT last_value, is_called FROM {q(sequence_schema)}.{q(sequence_name)}"
            )
            legacy_sequence_state = cursor.fetchone()

        cursor.execute(
            "CREATE TABLE patients_patient_uuid_map_work "
            "(legacy_id bigint PRIMARY KEY, patient_uuid uuid NOT NULL UNIQUE)"
        )
        _run(cursor, "ALTER TABLE patients_patient ADD COLUMN id_uuid uuid")
        _run(cursor, "ALTER TABLE patients_patient ADD COLUMN legacy_id bigint")
        _run(cursor, "UPDATE patients_patient SET id_uuid = gen_random_uuid(), legacy_id = id")
        cursor.execute(
            "INSERT INTO patients_patient_uuid_map_work (legacy_id, patient_uuid) "
            "SELECT legacy_id, id_uuid FROM patients_patient"
        )
        _run(cursor, "CREATE UNIQUE INDEX patients_patient_id_uuid_tmp_uq ON patients_patient (id_uuid)")
        _run(cursor, "ALTER TABLE patients_patient ADD CONSTRAINT patients_patient_legacy_id_uq UNIQUE (legacy_id)")

        # Build each shadow FK from the authoritative existing FK value.
        for table, column, nullable in RELATIONSHIPS:
            shadow = f"{column}_uuid"
            cursor.execute(f"ALTER TABLE {q(table)} ADD COLUMN {q(shadow)} uuid")
            cursor.execute(
                f"UPDATE {q(table)} child SET {q(shadow)} = patient.id_uuid "
                f"FROM patients_patient patient WHERE child.{q(column)} = patient.id"
            )
            cursor.execute(
                f"SELECT count(*) FROM {q(table)} WHERE {q(column)} IS NOT NULL "
                f"AND {q(shadow)} IS NULL"
            )
            missing = cursor.fetchone()[0]
            if missing:
                raise RuntimeError(f"{table}.{column}: {missing} Patient references lack a UUID mapping.")
            if not nullable:
                cursor.execute(f"SELECT count(*) FROM {q(table)} WHERE {q(shadow)} IS NULL")
                if cursor.fetchone()[0]:
                    raise RuntimeError(f"{table}.{column}: unexpected NULL Patient references.")
            cursor.execute(
                f"SELECT count(*) FROM {q(table)} WHERE "
                f"({q(column)} IS NULL) IS DISTINCT FROM ({q(shadow)} IS NULL)"
            )
            if cursor.fetchone()[0]:
                raise RuntimeError(f"{table}.{column}: NULL parity changed during shadow backfill.")

        # Capture the crosswalk before replacing the legacy primary key.
        # Django's PostgreSQL foreign keys are deferred. The Patient and child
        # backfill UPDATEs can therefore leave RI trigger events queued until
        # transaction end; PostgreSQL rejects ALTER TABLE while those events
        # are pending. Force validation now, before beginning the DDL cutover.
        _run(cursor, "SET CONSTRAINTS ALL IMMEDIATE")
        _drop_patient_fks(cursor, q)
        _drop_replaced_constraints(cursor, q)
        cursor.execute(
            "SELECT conname FROM pg_constraint WHERE conrelid = 'patients_patient'::regclass "
            "AND contype = 'p'"
        )
        primary_key = cursor.fetchone()
        if not primary_key:
            raise RuntimeError("Patient table has no primary key; refusing cutover.")
        cursor.execute(f"ALTER TABLE patients_patient DROP CONSTRAINT {q(primary_key[0])}")
        _run(cursor, "ALTER TABLE patients_patient ALTER COLUMN id DROP IDENTITY IF EXISTS")
        _run(cursor, "ALTER TABLE patients_patient DROP COLUMN id")
        _run(cursor, "ALTER TABLE patients_patient RENAME COLUMN id_uuid TO id")
        _run(cursor, "ALTER TABLE patients_patient ALTER COLUMN id SET NOT NULL")
        _run(cursor, "ALTER TABLE patients_patient ALTER COLUMN id SET DEFAULT gen_random_uuid()")
        _run(cursor, "ALTER TABLE patients_patient RENAME COLUMN legacy_id TO legacy_id_cutover")
        _run(cursor, "ALTER TABLE patients_patient ADD CONSTRAINT patients_patient_pkey PRIMARY KEY USING INDEX patients_patient_id_uuid_tmp_uq")

        # Replace integer FK columns with their shadow UUID columns. The nullable
        # family-link and merge-target references retain NULL values.
        for index, (table, column, nullable) in enumerate(RELATIONSHIPS, start=1):
            shadow = f"{column}_uuid"
            cursor.execute(f"ALTER TABLE {q(table)} DROP COLUMN {q(column)}")
            cursor.execute(f"ALTER TABLE {q(table)} RENAME COLUMN {q(shadow)} TO {q(column)}")
            if not nullable:
                cursor.execute(f"ALTER TABLE {q(table)} ALTER COLUMN {q(column)} SET NOT NULL")
            _add_fk(cursor, q, table, column, f"patient_uuid_fk_{index}")
            cursor.execute(
                f"CREATE INDEX {q(f'patient_uuid_idx_{index}')} ON {q(table)} ({q(column)})"
            )

        cursor.execute(
            "CREATE TABLE patients_patient_legacy_id_map "
            "(legacy_id bigint PRIMARY KEY, patient_id uuid NOT NULL UNIQUE)"
        )
        _run(
            cursor,
            "INSERT INTO patients_patient_legacy_id_map (legacy_id, patient_id) "
            "SELECT legacy_id, patient_uuid FROM patients_patient_uuid_map_work",
        )
        cursor.execute("SELECT count(*) FROM patients_patient_legacy_id_map")
        if cursor.fetchone()[0] != patient_count_before:
            raise RuntimeError("Patient crosswalk count does not match the pre-cutover Patient count.")
        cursor.execute(
            "SELECT count(*) FROM patients_patient p LEFT JOIN patients_patient_legacy_id_map m "
            "ON m.patient_id = p.id WHERE m.patient_id IS NULL"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("One or more cutover Patient UUIDs are absent from the legacy crosswalk.")
        cursor.execute(
            "SELECT count(*) FROM patients_patient_legacy_id_map m LEFT JOIN patients_patient p "
            "ON p.id = m.patient_id WHERE p.id IS NULL"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("The legacy crosswalk contains a UUID with no Patient row.")
        _run(
            cursor,
            "ALTER TABLE patients_patient_legacy_id_map ADD CONSTRAINT patient_legacy_map_patient_fk "
            "FOREIGN KEY (patient_id) REFERENCES patients_patient (id) "
            "DEFERRABLE INITIALLY DEFERRED",
        )
        _run(
            cursor,
            "CREATE FUNCTION patients_prevent_legacy_map_mutation() RETURNS trigger AS $$ "
            "BEGIN RAISE EXCEPTION 'Patient legacy ID mappings are immutable'; END; "
            "$$ LANGUAGE plpgsql",
        )
        _run(
            cursor,
            "CREATE TRIGGER patients_patient_legacy_map_immutable BEFORE UPDATE OR DELETE "
            "ON patients_patient_legacy_id_map FOR EACH ROW "
            "EXECUTE FUNCTION patients_prevent_legacy_map_mutation()",
        )
        _run(cursor, "ALTER TABLE patients_patient DROP COLUMN legacy_id_cutover")
        _run(cursor, "DROP TABLE patients_patient_uuid_map_work")

        # Future UUID-era patients receive a reverse-mappable legacy ID. The
        # map and its independent allocator survive until rollback is no longer
        # required. Existing IDs are never regenerated.
        _run(cursor, "CREATE SEQUENCE patients_patient_legacy_id_seq")
        cursor.execute("SELECT max(legacy_id) FROM patients_patient_legacy_id_map")
        maximum = cursor.fetchone()[0]
        old_last, old_called = legacy_sequence_state or (None, False)
        if maximum is None and old_last is None:
            _run(cursor, "SELECT setval('patients_patient_legacy_id_seq', 1, false)")
        else:
            high_water = max(value for value in (maximum, old_last) if value is not None)
            called = bool(maximum is not None or old_called)
            cursor.execute(
                "SELECT setval('patients_patient_legacy_id_seq', %s, %s)",
                [high_water, called],
            )
        _run(
            cursor,
            "CREATE FUNCTION patients_map_new_uuid_patient() RETURNS trigger AS $$ "
            "BEGIN INSERT INTO patients_patient_legacy_id_map (legacy_id, patient_id) "
            "VALUES (nextval('patients_patient_legacy_id_seq'), NEW.id); RETURN NEW; END; "
            "$$ LANGUAGE plpgsql",
        )
        _run(
            cursor,
            "CREATE TRIGGER patients_patient_legacy_map_insert AFTER INSERT ON patients_patient "
            "FOR EACH ROW EXECUTE FUNCTION patients_map_new_uuid_patient()",
        )
        _run(
            cursor,
            "CREATE FUNCTION patients_prevent_uuid_pk_update() RETURNS trigger AS $$ "
            "BEGIN IF NEW.id IS DISTINCT FROM OLD.id THEN "
            "RAISE EXCEPTION 'Patient UUID primary key is immutable'; END IF; "
            "RETURN NEW; END; $$ LANGUAGE plpgsql",
        )
        _run(
            cursor,
            "CREATE TRIGGER patients_patient_uuid_immutable BEFORE UPDATE ON patients_patient "
            "FOR EACH ROW EXECUTE FUNCTION patients_prevent_uuid_pk_update()",
        )

        # Recreate Patient-related business constraints against the UUID columns.
        _run(cursor, "ALTER TABLE patients_patient ADD CONSTRAINT patient_merged_iff_merged_into CHECK ((status = 'merged' AND merged_into_id IS NOT NULL) OR (status <> 'merged' AND merged_into_id IS NULL))")
        _run(cursor, "ALTER TABLE patients_patient ADD CONSTRAINT patient_not_merged_into_self CHECK (merged_into_id IS NULL OR merged_into_id <> id)")
        _run(cursor, "CREATE UNIQUE INDEX one_primary_contact_per_kind_and_owner ON patients_patientcontact (patient_id, kind, belongs_to) WHERE is_primary")
        _run(cursor, "CREATE UNIQUE INDEX one_active_consent_per_kind ON patients_consent (patient_id, kind) WHERE withdrawn_at IS NULL")
        _run(cursor, "ALTER TABLE patients_patientrelationship ADD CONSTRAINT relationship_not_self CHECK (related_patient_id IS NULL OR related_patient_id <> patient_id)")
        _run(cursor, "ALTER TABLE patients_patientmerge ADD CONSTRAINT merge_survivor_differs_from_merged CHECK (survivor_id <> merged_patient_id)")
        _run(cursor, "CREATE UNIQUE INDEX one_active_merge_per_patient ON patients_patientmerge (merged_patient_id) WHERE unmerged_at IS NULL")
        _run(cursor, "CREATE UNIQUE INDEX one_active_appointment_per_patient_doctor_day ON scheduling_appointment (patient_id, practitioner_id, appointment_date) WHERE status IN ('held', 'booked', 'checked_in')")


def reverse_cutover(apps, schema_editor):
    connection = schema_editor.connection
    q = lambda name: _q(schema_editor, name)
    with connection.cursor() as cursor:
        # Read the UUID-era allocator before dropping it. It was initialized
        # above the pre-cutover identity high-water mark and advanced for each
        # UUID-era Patient, so it is the authoritative rollback allocator.
        cursor.execute("SELECT last_value, is_called FROM patients_patient_legacy_id_seq")
        legacy_sequence_last, legacy_sequence_called = cursor.fetchone()
        cursor.execute(
            "SELECT count(*) FROM patients_patient p LEFT JOIN patients_patient_legacy_id_map m "
            "ON m.patient_id = p.id WHERE m.patient_id IS NULL"
        )
        missing = cursor.fetchone()[0]
        if missing:
            raise RuntimeError(
                f"Cannot reverse Patient UUID cutover: {missing} Patient rows have no legacy mapping."
            )
        # Flush deferred referential-integrity events before the reverse DDL.
        _run(cursor, "SET CONSTRAINTS ALL IMMEDIATE")
        _run(cursor, "DROP TRIGGER IF EXISTS patients_patient_legacy_map_insert ON patients_patient")
        _run(cursor, "DROP TRIGGER IF EXISTS patients_patient_uuid_immutable ON patients_patient")
        _run(cursor, "DROP TRIGGER IF EXISTS patients_patient_legacy_map_immutable ON patients_patient_legacy_id_map")
        _run(cursor, "DROP FUNCTION IF EXISTS patients_map_new_uuid_patient()")
        _run(cursor, "DROP FUNCTION IF EXISTS patients_prevent_uuid_pk_update()")
        _run(cursor, "DROP FUNCTION IF EXISTS patients_prevent_legacy_map_mutation()")
        _run(cursor, "DROP SEQUENCE patients_patient_legacy_id_seq")
        _drop_patient_fks(cursor, q)
        _drop_replaced_constraints(cursor, q)

        for table, column, nullable in RELATIONSHIPS:
            legacy = f"{column}_legacy"
            cursor.execute(f"ALTER TABLE {q(table)} ADD COLUMN {q(legacy)} bigint")
            cursor.execute(
                f"UPDATE {q(table)} child SET {q(legacy)} = m.legacy_id "
                f"FROM patients_patient_legacy_id_map m WHERE child.{q(column)} = m.patient_id"
            )
            cursor.execute(
                f"SELECT count(*) FROM {q(table)} WHERE {q(column)} IS NOT NULL AND {q(legacy)} IS NULL"
            )
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Cannot reverse {table}.{column}: a UUID lacks a legacy mapping.")

        _run(cursor, "ALTER TABLE patients_patient ADD COLUMN legacy_id bigint")
        _run(cursor, "UPDATE patients_patient p SET legacy_id = m.legacy_id FROM patients_patient_legacy_id_map m WHERE m.patient_id = p.id")
        cursor.execute("SELECT conname FROM pg_constraint WHERE conrelid = 'patients_patient'::regclass AND contype = 'p'")
        primary_key = cursor.fetchone()[0]
        cursor.execute(f"ALTER TABLE patients_patient DROP CONSTRAINT {q(primary_key)}")
        _run(cursor, "ALTER TABLE patients_patient RENAME COLUMN id TO uuid_id")
        _run(cursor, "ALTER TABLE patients_patient RENAME COLUMN legacy_id TO id")
        _run(cursor, "ALTER TABLE patients_patient ALTER COLUMN id SET NOT NULL")
        _run(cursor, "ALTER TABLE patients_patient ALTER COLUMN id DROP DEFAULT")
        _run(cursor, "ALTER TABLE patients_patient ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY")
        _run(cursor, "ALTER TABLE patients_patient ADD CONSTRAINT patients_patient_pkey PRIMARY KEY (id)")
        _run(cursor, "CREATE UNIQUE INDEX patients_patient_uuid_id_uq ON patients_patient (uuid_id)")

        for index, (table, column, nullable) in enumerate(RELATIONSHIPS, start=1):
            legacy = f"{column}_legacy"
            cursor.execute(f"ALTER TABLE {q(table)} DROP COLUMN {q(column)}")
            cursor.execute(f"ALTER TABLE {q(table)} RENAME COLUMN {q(legacy)} TO {q(column)}")
            if not nullable:
                cursor.execute(f"ALTER TABLE {q(table)} ALTER COLUMN {q(column)} SET NOT NULL")
            cursor.execute(
                f"ALTER TABLE {q(table)} ADD CONSTRAINT {q(f'patient_legacy_fk_{index}')} "
                f"FOREIGN KEY ({q(column)}) REFERENCES patients_patient (id) "
                "DEFERRABLE INITIALLY DEFERRED"
            )
            cursor.execute(
                f"CREATE INDEX {q(f'patient_legacy_idx_{index}')} ON {q(table)} ({q(column)})"
            )

        _run(cursor, "DROP TABLE patients_patient_legacy_id_map")
        _run(cursor, "ALTER TABLE patients_patient DROP COLUMN uuid_id")
        _run(cursor, "ALTER TABLE patients_patient ADD CONSTRAINT patient_merged_iff_merged_into CHECK ((status = 'merged' AND merged_into_id IS NOT NULL) OR (status <> 'merged' AND merged_into_id IS NULL))")
        _run(cursor, "ALTER TABLE patients_patient ADD CONSTRAINT patient_not_merged_into_self CHECK (merged_into_id IS NULL OR merged_into_id <> id)")
        _run(cursor, "CREATE UNIQUE INDEX one_primary_contact_per_kind_and_owner ON patients_patientcontact (patient_id, kind, belongs_to) WHERE is_primary")
        _run(cursor, "CREATE UNIQUE INDEX one_active_consent_per_kind ON patients_consent (patient_id, kind) WHERE withdrawn_at IS NULL")
        _run(cursor, "ALTER TABLE patients_patientrelationship ADD CONSTRAINT relationship_not_self CHECK (related_patient_id IS NULL OR related_patient_id <> patient_id)")
        _run(cursor, "ALTER TABLE patients_patientmerge ADD CONSTRAINT merge_survivor_differs_from_merged CHECK (survivor_id <> merged_patient_id)")
        _run(cursor, "CREATE UNIQUE INDEX one_active_merge_per_patient ON patients_patientmerge (merged_patient_id) WHERE unmerged_at IS NULL")
        _run(cursor, "CREATE UNIQUE INDEX one_active_appointment_per_patient_doctor_day ON scheduling_appointment (patient_id, practitioner_id, appointment_date) WHERE status IN ('held', 'booked', 'checked_in')")

        # ALTER TABLE ... RESTART is transactional in PostgreSQL, unlike
        # setval(). Keep it last so a failure earlier in the reverse migration
        # cannot leave the restored identity sequence with non-transactional
        # state. The maximum also protects against any inconsistency between
        # the crosswalk and the retained UUID-era allocator.
        cursor.execute("SELECT COALESCE(max(id), 0) FROM patients_patient")
        maximum_legacy_id = cursor.fetchone()[0]
        sequence_next = legacy_sequence_last + (1 if legacy_sequence_called else 0)
        next_identity_value = max(maximum_legacy_id + 1, sequence_next, 1)
        cursor.execute(
            "ALTER TABLE patients_patient ALTER COLUMN id RESTART WITH "
            f"{int(next_identity_value)}"
        )


class Migration(migrations.Migration):
    atomic = True

    dependencies = [
        ("patients", "0003_contact_value_not_blank"),
        ("scheduling", "0006_hms_foreign_key_relationships"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RunPython(forward_cutover, reverse_cutover)],
            state_operations=[
                migrations.AlterField(
                    model_name="patient", name="id",
                    field=models.UUIDField(db_default=RandomUUID(), default=uuid.uuid4, editable=False, primary_key=True, serialize=False),
                ),
                migrations.CreateModel(
                    name="PatientLegacyIdMap",
                    fields=[
                        ("legacy_id", models.BigIntegerField(primary_key=True, serialize=False)),
                        ("patient", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="legacy_id_map", to="patients.patient")),
                    ],
                    options={"db_table": "patients_patient_legacy_id_map"},
                ),
            ],
        ),
    ]
