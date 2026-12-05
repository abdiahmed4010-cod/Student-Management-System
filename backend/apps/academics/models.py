"""
Academics & faculty models for STUDENTLY (Stage 3.4).

Authoritative Specification:
- documentation/phase-2/DJANGO_MODEL_SPECIFICATIONS.md (Section 2.2)
- documentation/phase-2/DATA_DICTIONARY.md (Sections 2.3–2.7)
- documentation/phase-2/PHASE_2_FINAL_SCHEMA_CONSISTENCY_MATRIX.md
"""

import re
import uuid

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models import Case, ProtectedError, Value, When
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from django.utils import timezone


class TeacherCodeSequence(models.Model):
    year = models.PositiveSmallIntegerField(primary_key=True)
    next_number = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "studently_teacher_code_sequences"


class Teacher(models.Model):
    STATUS_CHOICES = [
        ("Active", "Active"),
        ("Deactivated", "Deactivated"),
    ]
    TEACHER_CODE_RE = re.compile(r"^TCH-(\d{4})-(\d{3,})$")

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    teacher_code = models.CharField(
        max_length=20,
        unique=True,
        db_index=True,
        blank=True,
        editable=False,
    )
    full_name = models.CharField(max_length=150)
    email = models.EmailField(unique=True, max_length=254)
    phone = models.CharField(max_length=30)
    account_status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="Active",
    )
    specialization = models.CharField(max_length=150, null=True, blank=True)
    joined_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "studently_teachers"
        ordering = ["full_name"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(account_status__in=["Active", "Deactivated"]),
                name="chk_teacher_account_status",
            ),
        ]

    def clean(self):
        super().clean()
        if self.teacher_code and not self.TEACHER_CODE_RE.match(self.teacher_code):
            raise ValidationError({"teacher_code": "Teacher code must use TCH-YYYY-NNN format."})

    @classmethod
    def generate_next_teacher_code(cls, year=None):
        year = year or timezone.localdate().year
        prefix = f"TCH-{year}-"
        with transaction.atomic():
            TeacherCodeSequence.objects.get_or_create(year=year, defaults={"next_number": 1})
            sequence = TeacherCodeSequence.objects.select_for_update().get(pk=year)
            existing = cls.objects.filter(teacher_code__startswith=prefix).values_list(
                "teacher_code", flat=True
            )
            highest = max(
                (
                    int(value[len(prefix):])
                    for value in existing
                    if value and value[len(prefix):].isdigit()
                ),
                default=0,
            )
            number = max(sequence.next_number, highest + 1)
            sequence.next_number = number + 1
            sequence.save(update_fields=["next_number"])
            return f"{prefix}{number:03d}"

    def save(self, *args, **kwargs):
        if not self.teacher_code:
            if isinstance(self.joined_date, str):
                reg_year = int(self.joined_date.split("-")[0])
            elif self.joined_date:
                reg_year = self.joined_date.year
            else:
                reg_year = timezone.localdate().year
            with transaction.atomic():
                self.teacher_code = self.generate_next_teacher_code(year=reg_year)
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)

    def __str__(self):
        label = self.teacher_code or str(self.id)
        return f"{label} - {self.full_name} ({self.email})"


class Classroom(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100)
    section = models.CharField(max_length=20, default="A")
    room = models.CharField(max_length=50, null=True, blank=True)
    capacity = models.PositiveIntegerField(default=30, validators=[MinValueValidator(1)])
    academic_year = models.CharField(max_length=20, default="2026-2027", db_index=True)
    teacher = models.ForeignKey(
        Teacher,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="homeroom_classes",
        db_column="teacher_id",
        help_text=(
            "Assigned homeroom teacher (administrative/pastoral lead). "
            "Does not restrict multi-teacher co-teaching."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "studently_classes"
        ordering = ["name", "section"]
        constraints = [
            models.UniqueConstraint(
                fields=["name", "section", "academic_year"],
                name="unique_class_section_year",
            ),
            models.CheckConstraint(
                condition=models.Q(capacity__gt=0),
                name="chk_class_capacity",
            ),
        ]

    def __str__(self):
        return f"{self.name} - Section {self.section} ({self.academic_year})"


class Subject(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    classroom = models.ForeignKey(
        Classroom,
        on_delete=models.RESTRICT,
        related_name="subjects",
        db_column="class_id",
    )
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=30, null=True, blank=True)
    max_marks = models.PositiveIntegerField(default=100, validators=[MinValueValidator(1)])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "studently_subjects"
        ordering = ["classroom", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["classroom", "code"],
                name="unique_class_subject_code",
            ),
            models.CheckConstraint(
                condition=models.Q(max_marks__gt=0),
                name="chk_subject_max_marks",
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.code or 'No Code'}) - {self.classroom.name}"


class TeacherClassAssignment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    teacher = models.ForeignKey(
        Teacher,
        on_delete=models.CASCADE,
        related_name="class_assignments",
        db_column="teacher_id",
    )
    classroom = models.ForeignKey(
        Classroom,
        on_delete=models.CASCADE,
        related_name="teacher_assignments",
        db_column="class_id",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "studently_teacher_class_assignments"
        constraints = [
            models.UniqueConstraint(
                fields=["teacher", "classroom"],
                name="unique_teacher_class_assignment",
            ),
        ]

    def __str__(self):
        return f"{self.teacher.full_name} -> {self.classroom.name}"


class TeacherSubjectAssignment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    teacher = models.ForeignKey(
        Teacher,
        on_delete=models.CASCADE,
        related_name="subject_assignments",
        db_column="teacher_id",
    )
    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE,
        related_name="teacher_assignments",
        db_column="subject_id",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "studently_teacher_subject_assignments"
        constraints = [
            models.UniqueConstraint(
                fields=["teacher", "subject"],
                name="unique_teacher_subject_assignment",
            ),
        ]

    def __str__(self):
        return f"{self.teacher.full_name} -> {self.subject.name}"


class AcademicYearQuerySet(models.QuerySet):
    def delete(self):
        with transaction.atomic(using=self.db):
            _lock_academic_year_mutex(self.db)
            instances = list(self.select_for_update())
            for instance in instances:
                instance.validate_can_delete()
            return super().delete()

    def update(self, **kwargs):
        sensitive = {"name", "is_current", "start_date", "end_date"}.intersection(kwargs)
        if not sensitive:
            return super().update(**kwargs)
        if any(hasattr(value, "resolve_expression") for key, value in kwargs.items() if key in sensitive):
            raise ValidationError("Academic year identity, dates, and current state cannot be changed with ORM expressions; save validated instances instead.")
        with transaction.atomic(using=self.db):
            _lock_academic_year_mutex(self.db)
            instances = list(self.select_for_update())
            if "is_current" in sensitive and kwargs["is_current"] and len(instances) != 1:
                raise ValidationError("Set exactly one academic year as current through a single-row update.")
            for instance in instances:
                for field, value in kwargs.items():
                    setattr(instance, field, value)
                instance.save(update_fields=list(kwargs))
            return len(instances)

    def bulk_create(self, objs, **kwargs):
        objects = list(objs)
        if not objects:
            return super().bulk_create(objects, **kwargs)
        with transaction.atomic(using=self.db):
            _lock_academic_year_mutex(self.db)
            if sum(bool(instance.is_current) for instance in objects) > 1:
                raise ValidationError("A bulk create cannot designate more than one current academic year.")
            for index, instance in enumerate(objects):
                instance.clean()
                for prior in objects[:index]:
                    if instance.start_date <= prior.end_date and instance.end_date >= prior.start_date:
                        raise ValidationError("Academic year date ranges overlap within this bulk create.")
            # Model.save() performs the serialized current-year transition and
            # guarantees model validation; bulk_create would bypass both.
            if kwargs.get("ignore_conflicts") or kwargs.get("update_conflicts"):
                raise ValidationError("Conflict-ignoring bulk creates are not supported for academic years.")
            for instance in objects:
                instance.save(force_insert=True)
            return objects

    def bulk_update(self, objs, fields, batch_size=None):
        if {"name", "is_current", "start_date", "end_date"}.intersection(fields):
            instances = list(objs)
            with transaction.atomic(using=self.db):
                _lock_academic_year_mutex(self.db)
                for instance in instances:
                    instance.save(update_fields=fields)
            return len(instances)
        return super().bulk_update(objs, fields, batch_size=batch_size)


def _lock_academic_year_mutex(using):
    """Serialize year writes through the singleton operating-settings row."""
    from apps.core.models import SystemSetting

    SystemSetting.objects.using(using).get_or_create(pk=1)
    return SystemSetting.objects.using(using).select_for_update().get(pk=1)


class AcademicYear(models.Model):
    STATUS_CHOICES = [
        ("PLANNED", "Planned"),
        ("ACTIVE", "Active"),
        ("COMPLETED", "Completed"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=20, unique=True, db_index=True)
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="PLANNED",
        db_index=True,
    )
    is_current = models.BooleanField(default=False, db_index=True)
    is_current_slot = models.GeneratedField(
        expression=Case(
            When(is_current=True, then=Value(True)),
            default=Value(None),
        ),
        output_field=models.BooleanField(null=True),
        db_persist=True,
        unique=True,
        help_text="Generated nullable unique slot: TRUE for the current year, NULL otherwise.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = AcademicYearQuerySet.as_manager()

    class Meta:
        db_table = "studently_academic_years"
        ordering = ["-start_date", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(start_date__lt=models.F("end_date")),
                name="chk_academic_year_dates",
            ),
            models.CheckConstraint(
                condition=models.Q(is_current=False) | models.Q(status="ACTIVE"),
                name="chk_current_academic_year_active",
            ),
        ]

    def __str__(self):
        suffix = " (Current)" if self.is_current else f" ({self.status})"
        return f"{self.name}{suffix}"

    def clean(self):
        super().clean()
        if not self._state.adding and self.pk:
            old_name = (
                AcademicYear.objects.filter(pk=self.pk)
                .values_list("name", flat=True)
                .first()
            )
            if old_name and old_name != self.name and any(self.dependency_counts().values()):
                raise ValidationError(
                    {"name": "An academic year referenced by historical or operational records cannot be renamed."}
                )
        if self.start_date and self.end_date:
            if self.start_date >= self.end_date:
                raise ValidationError({"end_date": "End date must be strictly after start date."})
            overlap = AcademicYear.objects.filter(
                models.Q(start_date__lte=self.end_date) & models.Q(end_date__gte=self.start_date)
            ).exclude(pk=self.pk)
            if overlap.exists():
                overlap_name = overlap.first().name
                raise ValidationError(f"Academic year dates overlap with existing academic year '{overlap_name}'.")

        if self.is_current and self.status != "ACTIVE":
            self.status = "ACTIVE"

    def dependency_counts(self):
        from apps.academics.models import Classroom
        from apps.examinations.models import Examination
        from apps.finances.models import MonthlyFeeStructure
        from apps.students.models import PromotionHistory
        from apps.core.models import SystemSetting

        return {
            "classrooms": Classroom.objects.filter(academic_year=self.name).count(),
            "examinations": Examination.objects.filter(academic_year=self.name).count(),
            "monthly_fee_structures": MonthlyFeeStructure.objects.filter(academic_year=self.name).count(),
            "promotion_history": PromotionHistory.objects.filter(academic_year=self.name).count(),
            "system_settings": SystemSetting.objects.filter(academic_year=self.name).count(),
        }

    def validate_can_delete(self):
        dependencies = self.dependency_counts()
        if self.is_current or any(dependencies.values()):
            raise ProtectedError(
                f"Cannot delete Academic Year '{self.name}'; current={self.is_current}, dependencies={dependencies}",
                [self],
            )

    def delete(self, *args, **kwargs):
        using = kwargs.get("using") or self._state.db or "default"
        with transaction.atomic(using=using):
            _lock_academic_year_mutex(using)
            self.refresh_from_db(using=using)
            self.validate_can_delete()
            return super().delete(*args, **kwargs)

    def save(self, *args, **kwargs):
        using = kwargs.get("using") or self._state.db or "default"
        update_fields = kwargs.get("update_fields")
        requested_state_change = update_fields is None or "is_current" in update_fields
        adding = self._state.adding

        with transaction.atomic(using=using):
            setting = _lock_academic_year_mutex(using)
            persisted_current = False
            if not adding:
                persisted_current = (
                    AcademicYear.objects.using(using)
                    .filter(pk=self.pk)
                    .values_list("is_current", flat=True)
                    .first()
                    or False
                )
            desired_current = self.is_current if requested_state_change or adding else persisted_current

            if persisted_current and requested_state_change and not desired_current:
                raise ValidationError(
                    {"is_current": "The operating academic year cannot be closed without a replacement year."}
                )

            self.is_current = bool(desired_current)
            if self.is_current:
                self.status = "ACTIVE"

            self.full_clean(exclude=["is_current_slot"])
            # A locking read gives overlap checks current data after waiting on
            # the singleton mutex, including under MySQL REPEATABLE READ.
            overlap = AcademicYear.objects.using(using).select_for_update().filter(
                start_date__lte=self.end_date,
                end_date__gte=self.start_date,
            ).exclude(pk=self.pk)
            if overlap.exists():
                other = overlap.first()
                raise ValidationError(
                    f"Academic year date range overlaps with existing academic year '{other.name}'."
                )

            if self.is_current:
                prior_current = AcademicYear.objects.using(using).select_for_update().filter(
                    is_current=True
                ).exclude(pk=self.pk)
                if prior_current.exists():
                    # Clear the unique slot first; the transaction keeps the
                    # transition atomic to observers.
                    models.QuerySet.update(
                        prior_current, is_current=False, status="COMPLETED"
                    )
                if update_fields is not None:
                    kwargs["update_fields"] = list(set(update_fields) | {"is_current", "status"})
            elif update_fields is not None and "is_current" not in update_fields:
                kwargs["update_fields"] = list(update_fields)

            result = super().save(*args, **kwargs)
            if self.is_current:
                setting.academic_year = self.name
                setting.save(update_fields=["academic_year"])
                self.refresh_from_db(using=using, fields=["is_current_slot"])
            return result


def set_current_academic_year(year_id, *, using="default"):
    """Atomically designate an open academic year as the sole current operating year."""
    with transaction.atomic(using=using):
        setting = _lock_academic_year_mutex(using)
        target = AcademicYear.objects.using(using).select_for_update().get(pk=year_id)
        if target.status == "COMPLETED":
            raise ValidationError(
                {"status": "A closed (COMPLETED) academic year cannot be set as the current operating session."}
            )
        if target.is_current and target.status == "ACTIVE":
            if setting.academic_year != target.name:
                setting.academic_year = target.name
                setting.save(using=using, update_fields=["academic_year"])
            return target
        target.is_current = True
        target.status = "ACTIVE"
        target.save(using=using)
        target.refresh_from_db(using=using)
        return target


def close_academic_year(current_year_id, replacement_year_id, *, using="default"):
    """Close a year only as an atomic transition to a valid replacement."""
    with transaction.atomic(using=using):
        setting = _lock_academic_year_mutex(using)
        closing = AcademicYear.objects.using(using).select_for_update().get(pk=current_year_id)
        if closing.status == "COMPLETED" and not closing.is_current:
            # Safe, idempotent behavior for repeated close requests
            return closing
        if not closing.is_current:
            closing.status = "COMPLETED"
            closing.save(update_fields=["status"])
            return closing
        if not replacement_year_id:
            raise ValidationError({"replacement_year_id": "A replacement operating year is required."})
        if str(replacement_year_id) == str(closing.pk):
            raise ValidationError({"replacement_year_id": "Replacement year must differ from the year being closed."})
        replacement = AcademicYear.objects.using(using).select_for_update().get(pk=replacement_year_id)
        if replacement.status == "COMPLETED":
            raise ValidationError(
                {"replacement_year_id": "A closed academic year cannot be designated as the replacement operating year."}
            )
        # Clear the nullable unique slot before assigning it to the replacement.
        models.QuerySet.update(
            AcademicYear.objects.using(using).filter(pk=closing.pk),
            is_current=False,
            status="COMPLETED",
        )
        closing.is_current = False
        closing.status = "COMPLETED"
        replacement.is_current = True
        replacement.status = "ACTIVE"
        replacement.save(using=using)
        setting.academic_year = replacement.name
        setting.save(using=using, update_fields=["academic_year"])
        closing.refresh_from_db(using=using)
        return closing


@receiver(pre_delete, sender=AcademicYear)
def protect_academic_year_pre_delete(sender, instance, **kwargs):
    instance.validate_can_delete()

