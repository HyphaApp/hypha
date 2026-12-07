import json

from django import forms
from django.utils.formats import get_format
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext_lazy
from wagtail import blocks

from hypha.addressfield.fields import ADDRESS_FIELDS_ORDER, AddressField
from hypha.apply.funds.pii_blocks import (
    PIICategoryQuestionBlock,
    PIICharFieldBlock,
    PIICheckboxesFieldBlock,
    PIICheckboxFieldBlock,
    PIIDateFieldBlock,
    PIIDateTimeFieldBlock,
    PIIDropdownFieldBlock,
    PIIFileFieldBlock,
    PIIImageFieldBlock,
    PIIMarkdownTextFieldBlock,
    PIIMultiFileFieldBlock,
    PIIMultiInputCharFieldBlock,
    PIINumberFieldBlock,
    PIIRadioButtonsFieldBlock,
    PIIRichTextFieldBlock,
    PIITextFieldBlock,
    PIITimeFieldBlock,
)
from hypha.apply.stream_forms.blocks import FormFieldsBlock
from hypha.apply.users.models import User
from hypha.apply.utils.blocks import (
    CustomFormFieldsBlock,
    MustIncludeFieldBlock,
    SingleIncludeBlock,
)
from hypha.apply.utils.templatetags.apply_tags import format_number_as_currency


class LocalizedFloatField(forms.FloatField):
    """
    FloatField that accepts locale-formatted numbers without relying on the
    active locale. Assumes at most two decimal places (no cents sub-divisions),
    which makes the separator role unambiguous:

    - Both . and , present: whichever comes last is the decimal separator.
    - Single separator with exactly 3 digits after it: thousands separator.
    - Single separator with 1 or 2 digits after it: decimal separator.
    - Multiple identical separators: all are thousands separators.
    """

    def to_python(self, value):
        if value not in self.empty_values:
            # Remove all spaces.
            value = str(value).strip().replace(" ", "")
            has_dot = "." in value
            has_comma = "," in value

            if has_dot and has_comma:
                # Both present — whichever appears last is the decimal.
                if value.rfind(".") > value.rfind(","):
                    value = value.replace(",", "")  # e.g. "1,000.50" (comma-thousands)
                else:
                    value = value.replace(".", "").replace(
                        ",", "."
                    )  # e.g. "1.000,50" (dot-thousands)
            elif has_comma:
                parts = value.split(",")
                if len(parts) > 2 or len(parts[1]) == 3:
                    value = value.replace(
                        ",", ""
                    )  # e.g. "10,000" or "1,000,000" (comma-thousands)
                else:
                    value = value.replace(
                        ",", "."
                    )  # e.g. "10000,00" or "1,5" (comma-decimal)
            elif has_dot:
                parts = value.split(".")
                if len(parts) > 2 or len(parts[1]) == 3:
                    value = value.replace(
                        ".", ""
                    )  # e.g. "10.000" or "1.000.000" (dot-thousands)
                # else: already a valid decimal, e.g. "10.5" or "10.00" (dot-decimal)

        result = super().to_python(value)
        if result is not None and result == int(result):
            return int(result)
        return result

    def prepare_value(self, value):
        # Format a stored numeric value using the active locale's decimal
        # separator so the widget displays e.g. "10000,5" in comma-decimal
        # locales rather than the Python default "10000.5". String values
        # (mid-form re-display after a validation error) are returned unchanged.
        if isinstance(value, float):
            decimal_sep = get_format("DECIMAL_SEPARATOR")
            return str(value).replace(".", decimal_sep)
        return value


class ApplicationSingleIncludeFieldBlock(SingleIncludeBlock):
    pass


class ApplicationMustIncludeFieldBlock(MustIncludeFieldBlock):
    pass


class TitleBlock(ApplicationMustIncludeFieldBlock):
    name = "title"
    field_label = blocks.CharBlock(
        label=_("Label"), default=_("What is the title of your application?")
    )
    help_text = blocks.RichTextBlock(
        required=False,
        label=_("Help text"),
        default=_("This project name can be changed if a full proposal is requested."),
    )
    max_length = blocks.IntegerBlock(required=False, label=_("Max length"))
    auto_value = blocks.BooleanBlock(
        required=False,
        default=False,
        label=_("Hide and set auto value"),
        help_text=_(
            "Hide this field from the applicant and set the title automatically, "
            "by default to the applicant's name. The format is set with the "
            "SUBMISSION_AUTO_TITLE_TEMPLATE setting."
        ),
    )

    class Meta:
        label = _("Application title")
        icon = "tag"

    def get_field_kwargs(self, struct_value):
        kwargs = super().get_field_kwargs(struct_value)
        kwargs["max_length"] = struct_value["max_length"]
        return kwargs

    def is_hidden(self, struct_value):
        return bool(struct_value.get("auto_value"))


class ValueBlock(ApplicationSingleIncludeFieldBlock):
    name = "value"
    # TextInput + inputmode="decimal" lets us handle locale-specific separators
    # server-side. <input type="number"> formats/validates using the *browser*
    # locale which differs from Django's active locale and behaves inconsistently
    # across browsers, causing e.g. German "10.000" to be stored as 10.
    widget = forms.TextInput(attrs={"inputmode": "decimal"})
    field_class = LocalizedFloatField

    class Meta:
        label = _("Requested amount")
        icon = "decimal"

    def get_field_kwargs(self, struct_value):
        kwargs = super().get_field_kwargs(struct_value)
        kwargs["min_value"] = 0
        return kwargs

    def prepare_data(self, value, data, serialize):
        if not data:
            return data
        return format_number_as_currency(str(data))


class OrganizationNameBlock(ApplicationSingleIncludeFieldBlock):
    name = "organization_name"
    widget = forms.TextInput()

    class Meta:
        label = _("Organization name")


class EmailBlock(ApplicationMustIncludeFieldBlock):
    name = "email"
    field_label = blocks.CharBlock(
        label=_("Label"), default=_("What email address should we use to contact you?")
    )
    help_text = blocks.RichTextBlock(
        required=False,
        label=_("Help text"),
        default=_(
            "We will use this email address to communicate with you about your proposal."
        ),
    )

    widget = forms.EmailInput
    field_class = forms.EmailField

    class Meta:
        icon = "mail"


class AddressFieldBlock(ApplicationSingleIncludeFieldBlock):
    name = "address"

    field_class = AddressField

    class Meta:
        label = _("Address")
        icon = "home"

    def format_data(self, data):
        # Based on the fields listed in addressfields/widgets.py
        return ", ".join(data[field] for field in ADDRESS_FIELDS_ORDER if data[field])

    def prepare_data(self, value, data, serialize):
        if not data:
            return data
        data = json.loads(data)
        data = {field: data[field] for field in ADDRESS_FIELDS_ORDER}

        if serialize:
            return data

        return ", ".join(value for value in data.values() if value)


class FullNameBlock(ApplicationMustIncludeFieldBlock):
    name = "full_name"
    field_label = blocks.CharBlock(label=_("Label"), default=_("What is your name?"))
    help_text = blocks.RichTextBlock(
        required=False,
        label=_("Help text"),
        default=_(
            "We will use this name when we communicate with you about your proposal."
        ),
    )

    def get_field_kwargs(self, struct_value):
        kwargs = super().get_field_kwargs(struct_value)
        # Pull the max length from the full_name db field
        kwargs["max_length"] = User._meta.get_field("full_name").max_length
        return kwargs

    class Meta:
        label = _("Full name")
        icon = "user"


class DurationBlock(ApplicationSingleIncludeFieldBlock):
    name = "duration"

    DAYS = "days"
    WEEKS = "weeks"
    MONTHS = "months"
    DURATION_TYPE_CHOICES = (
        (DAYS, _("Days")),
        (WEEKS, _("Weeks")),
        (MONTHS, _("Months")),
    )
    DURATION_DAY_OPTIONS = {
        i: format_lazy(ngettext_lazy("{} day", "{} days", i), i) for i in range(1, 8)
    }
    DURATION_WEEK_OPTIONS = {
        i: format_lazy(ngettext_lazy("{} week", "{} weeks", i), i) for i in range(1, 13)
    }
    DURATION_MONTH_OPTIONS = {
        i: format_lazy(ngettext_lazy("{} month", "{} months", i), i)
        for i in [*range(1, 13), 18, 24, 36]
    }
    field_class = forms.ChoiceField
    duration_type = blocks.ChoiceBlock(
        help_text=_(
            "Duration type is used to display duration choices in Days, Weeks or Months in application forms. "
            "Be careful, changing the duration type in the active round can result in data inconsistency."
        ),
        choices=DURATION_TYPE_CHOICES,
        default=MONTHS,
    )

    def get_field_kwargs(self, struct_value, *args, **kwargs):
        field_kwargs = super().get_field_kwargs(struct_value, *args, **kwargs)
        if struct_value["duration_type"] == self.DAYS:
            field_kwargs["choices"] = self.DURATION_DAY_OPTIONS.items()
        elif struct_value["duration_type"] == self.WEEKS:
            field_kwargs["choices"] = self.DURATION_WEEK_OPTIONS.items()
        else:
            field_kwargs["choices"] = self.DURATION_MONTH_OPTIONS.items()
        return field_kwargs

    def prepare_data(self, value, data, serialize):
        if not data:
            return data
        if value["duration_type"] == self.DAYS:
            return self.DURATION_DAY_OPTIONS[int(data)]
        if value["duration_type"] == self.WEEKS:
            return self.DURATION_WEEK_OPTIONS[int(data)]
        return self.DURATION_MONTH_OPTIONS[int(data)]

    class Meta:
        icon = "date"


class ApplicationCustomFormFieldsBlock(CustomFormFieldsBlock, FormFieldsBlock):
    """The form fields available when building an application form.

    The fields that hold an answer are overridden with the variant that can be
    marked as personal information, see `hypha.apply.funds.pii_blocks`. Two
    kinds of field are left out. The built-in fields (title, email, ...) are
    rendered on their own rather than as part of the answers, so marking one
    would have no effect. The group toggle keeps the plain block because the
    questions it reveals give away the choice made on it either way; the answers
    worth marking are the ones inside the group.
    """

    char = PIICharFieldBlock(group=_("Fields"))
    multi_inputs_char = PIIMultiInputCharFieldBlock(group=_("Fields"))
    text = PIITextFieldBlock(group=_("Fields"))
    number = PIINumberFieldBlock(group=_("Fields"))
    checkbox = PIICheckboxFieldBlock(group=_("Fields"))
    radios = PIIRadioButtonsFieldBlock(group=_("Fields"))
    dropdown = PIIDropdownFieldBlock(group=_("Fields"))
    checkboxes = PIICheckboxesFieldBlock(group=_("Fields"))
    date = PIIDateFieldBlock(group=_("Fields"))
    time = PIITimeFieldBlock(group=_("Fields"))
    datetime = PIIDateTimeFieldBlock(group=_("Fields"))
    image = PIIImageFieldBlock(group=_("Fields"))
    file = PIIFileFieldBlock(group=_("Fields"))
    multi_file = PIIMultiFileFieldBlock(group=_("Fields"))
    rich_text = PIIRichTextFieldBlock(group=_("Fields"))
    markdown_text = PIIMarkdownTextFieldBlock(group=_("Fields"))
    category = PIICategoryQuestionBlock(group=_("Custom"))
    required_blocks = ApplicationMustIncludeFieldBlock.__subclasses__()
    single_blocks = ApplicationSingleIncludeFieldBlock.__subclasses__()


REQUIRED_BLOCK_NAMES = [
    block.name for block in ApplicationMustIncludeFieldBlock.__subclasses__()
]

SINGLE_BLOCK_NAMES = [
    block.name for block in ApplicationSingleIncludeFieldBlock.__subclasses__()
]

NAMED_BLOCKS = REQUIRED_BLOCK_NAMES + SINGLE_BLOCK_NAMES
