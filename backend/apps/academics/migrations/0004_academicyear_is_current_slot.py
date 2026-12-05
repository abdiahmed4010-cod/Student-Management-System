# Generated for MySQL 8.4 / SQLite-compatible Academic Year integrity.
# Existing academic-year values are audited, not rewritten, by this migration.

from django.db import migrations, models


def preflight_academic_years(apps, schema_editor):
    AcademicYear = apps.get_model("academics", "AcademicYear")
    rows = list(
        AcademicYear.objects.using(schema_editor.connection.alias)
        .order_by("start_date", "pk")
        .values("pk", "name", "start_date", "end_date", "status", "is_current")
    )
    current = [row for row in rows if row["is_current"]]
    if len(current) > 1:
        raise RuntimeError(
            "Academic Year integrity migration stopped: multiple current rows exist. "
            "Resolve them explicitly before retrying; no records were changed."
        )
    if rows and not current:
        raise RuntimeError(
            "Academic Year integrity migration stopped: records exist but no current "
            "operating year is designated. Resolve explicitly before retrying."
        )
    if any(row["is_current"] and row["status"] != "ACTIVE" for row in rows):
        raise RuntimeError(
            "Academic Year integrity migration stopped: the current year is not ACTIVE."
        )
    for index, row in enumerate(rows):
        if row["start_date"] >= row["end_date"]:
            raise RuntimeError(
                f"Academic Year integrity migration stopped: invalid date range for {row['name']}."
            )
        for other in rows[index + 1 :]:
            if row["start_date"] <= other["end_date"] and row["end_date"] >= other["start_date"]:
                raise RuntimeError(
                    "Academic Year integrity migration stopped: overlapping date ranges "
                    f"exist for {row['name']} and {other['name']}. Resolve explicitly."
                )


class Migration(migrations.Migration):
    dependencies = [("academics", "0003_academicyear")]

    operations = [
        migrations.RunPython(preflight_academic_years, migrations.RunPython.noop),
        migrations.AddField(
            model_name="academicyear",
            name="is_current_slot",
            field=models.GeneratedField(
                expression=models.Case(
                    models.When(is_current=True, then=models.Value(True)),
                    default=models.Value(None),
                ),
                output_field=models.BooleanField(null=True),
                db_persist=True,
                unique=True,
                help_text="Generated nullable unique slot: TRUE for the current year, NULL otherwise.",
            ),
        ),
        migrations.AddConstraint(
            model_name="academicyear",
            constraint=models.CheckConstraint(
                condition=models.Q(is_current=False) | models.Q(status="ACTIVE"),
                name="chk_current_academic_year_active",
            ),
        ),
    ]
